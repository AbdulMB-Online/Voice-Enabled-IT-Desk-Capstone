"""One call from start to close. Whatever goes wrong in between, it ends the same way:
handoff, result kept, goodbye, closed.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import datetime

from deskagent.contracts import (
    HANDOFF_OUTCOMES,
    Agent,
    CallEnding,
    CallId,
    CallInfo,
    CallOpening,
    CloseTurn,
    GroupId,
    HandoffReason,
    IdentityResult,
    LookupStep,
    NeedEnding,
    NoInputEvent,
    Outcome,
    QueueId,
    RecordKind,
    StepKind,
    SubmissionEntry,
    TicketRef,
    Verification,
)
from deskagent.domain.call.citations import CitationWording, citations
from deskagent.domain.call.report import (
    NeedResult,
    call_record,
    fixed_note,
    identity_from,
    reported,
    submission_entry,
)
from deskagent.domain.call.summary import log_lines, named_tickets, template_details
from deskagent.graph.overlay import CallOverlay, Overlays
from deskagent.guardrails.gateway import GuardedCall, GuardGateway
from deskagent.guardrails.model_input import safe_to_quote
from deskagent.observability.tracer import Tracer
from deskagent.orchestration.call_work import CallCannotGoOn, CallWork, OpenCall, reason_for
from deskagent.orchestration.evidence import read_sources
from deskagent.orchestration.handoff_review import HandoffReview
from deskagent.orchestration.handoffs import Handoffs
from deskagent.orchestration.limits import CallBudget, CallLimitReached, LimitedLine
from deskagent.orchestration.signals import CallSignals
from deskagent.orchestration.step_log import StepLog
from deskagent.orchestration.summaries import SummaryDrafter
from deskagent.orchestration.team import AgentTeam, CallAgents, CallSetup
from deskagent.policy.book import PolicyBook
from deskagent.ports import (
    AgentPorts,
    Checkpoints,
    PortError,
    RecordsWriter,
    Timer,
    TurnOutcomeUnknown,
)
from deskagent.resilience.outage import OutageWait
from deskagent.settings import CallSettings

# Ticket compares records before and after a write, so it always reads afresh.
_SHARES_WHAT_IT_READS = frozenset({Agent.TRIAGE, Agent.CRITIC})

GOODBYE = "Thank you for calling the service desk. Goodbye."

_logger = logging.getLogger(__name__)


class Orchestrator:
    def __init__(
        self,
        *,
        gateway: GuardGateway,
        team: AgentTeam,
        overlays: Overlays,
        checkpoints: Checkpoints,
        records: RecordsWriter,
        review: HandoffReview,
        tracer: Tracer,
        book_for: Callable[[datetime], PolicyBook],
        settings: CallSettings,
        outage: OutageWait,
        wording: CitationWording,
        timer: Timer,
        summaries: SummaryDrafter | None = None,  # None keeps the template
        signals: CallSignals | None = None,  # None compares no faults across calls
    ) -> None:
        self._gateway = gateway
        self._wording = wording
        self._timer = timer
        self._summaries = summaries
        self._signals = signals
        self._outage = outage
        self._team = team
        self._overlays = overlays
        self._checkpoints = checkpoints
        self._records = records
        self._review = review
        self._tracer = tracer
        self._book_for = book_for
        self._settings = settings

    async def work(self, info: CallInfo) -> SubmissionEntry:
        """Raises a PortError only when the call was never started, or its result was not kept."""
        await self._checkpoints.begin(info.call_id)
        log = StepLog(info.call_id, self._records, self._tracer)

        async def looked_up(reader: Agent, record: RecordKind, record_id: str | None) -> None:
            step = LookupStep(kind=StepKind.LOOKUP, record=record, record_id=record_id)
            await log.add(reader, step)

        overlay = self._overlays.open(info.call_id, looked_up)
        try:
            return await self._work(info, log, overlay)
        finally:
            self._overlays.discard(info.call_id)

    async def _work(self, info: CallInfo, log: StepLog, overlay: CallOverlay) -> SubmissionEntry:
        guarded = self._gateway.open(info.call_id)
        ports = guarded.ports_for(Agent.ORCHESTRATOR)
        budget = CallBudget(self._settings)
        book = self._book_for(info.started_at)
        call = OpenCall(
            call_id=info.call_id,
            ports=ports,
            line=LimitedLine(ports.line, budget),
            budget=budget,
            overlay=overlay,
            log=log,
            handoffs=Handoffs(info.call_id, ports.writes, log, self._review),
            follow_up=QueueId(book.handoff_queue),
            security=QueueId(book.security_queue),
            tries_per_detail=self._settings.tries_per_detail,
            offer_deadline=self._settings.offer_deadline,
        )
        agents = await self._answer(call, guarded, book)
        results = [result for _, result in call.results]
        sources = await read_sources(
            info.call_id, overlay.over(ports), results, self._timer, self._settings.quote_seconds
        )
        quoted = citations(results, book, self._wording, sources, safe_to_quote)
        details = template_details(call.results, call.facts, call.steps_for)
        entry = submission_entry(info.call_id, call.identity, reported(results), quoted, details)
        await self._save_history(info, call)
        await self._checkpoints.settle(info.call_id, entry)
        await self._finish(call, agents)
        if call.line.ended:
            await self._checkpoints.close(info.call_id)
            entry = await self._redraft(call, entry)
            if self._signals is not None:  # once closed, so nothing it finds can reach the call
                await self._signals.note(info, call.facts, call.results)
        return entry

    async def _redraft(self, call: OpenCall, entry: SubmissionEntry) -> SubmissionEntry:
        """After the call is closed, so no caller waits for it. The template is already kept, and
        stays unless a draft passes and is kept in its place.

        Only a call with one need is drafted: the lines do not say which need each belongs to, so
        a draft could mix them up and every check would still pass."""
        several = call.facts is not None and len(call.facts.needs) > 1
        if self._summaries is None or several:
            return entry
        try:
            tickets = named_tickets(call.results)
            lines = log_lines(call.facts, call.log.steps, tickets=tickets)
            note = await self._summaries.draft(call.call_id, lines)
            if note is None:
                return entry
            note = f"{self._kept(call, entry)} {note}"
            await self._checkpoints.redraft(call.call_id, note)
        except Exception as error:  # noqa: BLE001 - the call already has its result
            _log_failure("the summary", call.call_id, error)
            return entry
        return entry.model_copy(update={"note": note})

    async def _answer(
        self, call: OpenCall, guarded: GuardedCall, book: PolicyBook
    ) -> CallAgents | None:
        """Leaves at least one result on the call. The agents, if they could be made."""
        try:
            # A start that never left is tried again, once the service answers. One that may have
            # arrived is not.
            opening = await self._outage.until_sent(call.line.start, call.ports.status.status)
        except TurnOutcomeUnknown:
            # Left for recovery when it is not known to have started, so it is not lost.
            status = await call.ports.status.status()
            if not status.started:
                raise
            identity = identity_from(status)
            if identity is not None:
                await call.identified(identity)
            await call.give_up(HandoffReason.DEPENDENCY_DOWN)
            return None
        agents: CallAgents | None = None
        reason: HandoffReason | None = None
        try:
            if opening.signed_in is not None:
                await call.identified(
                    IdentityResult(
                        verification=Verification.VERIFIED_SESSION,
                        employee_id=opening.signed_in,
                        attempts=0,
                    )
                )
            agents = self._team.for_call(self._setup(call, guarded, book))
            await self._resolve(call, agents, opening)
        except CallCannotGoOn as stopped:
            reason = stopped.reason
        except CallLimitReached as limit:
            _logger.warning("call limit reached: %s", limit, extra={"call_id": call.call_id})
            reason = HandoffReason.CANNOT_DECIDE
        except PortError as error:
            reason = reason_for(error)
        except Exception as error:  # noqa: BLE001 - a bug in one call must not stop the queue
            _log_failure("the call", call.call_id, error)
            reason = HandoffReason.CANNOT_DECIDE
        if call.concern:
            reason = HandoffReason.SUSPECTED_COMPROMISE
        elif reason is None and not call.results:  # nothing the caller said became a need
            gone = call.line.ended
            reason = HandoffReason.NO_RESPONSE if gone else HandoffReason.CANNOT_DECIDE
        if reason is not None:
            await call.give_up(reason)
        return agents

    async def _resolve(self, call: OpenCall, agents: CallAgents, opening: CallOpening) -> None:
        if opening.events and all(isinstance(event, NoInputEvent) for event in opening.events):
            raise CallCannotGoOn(HandoffReason.NO_RESPONSE)  # a live caller who never spoke
        call.budget.step()
        facts = await agents.conversation.open(opening)
        await CallWork(call, agents, facts).run()

    def _setup(self, call: OpenCall, guarded: GuardedCall, book: PolicyBook) -> CallSetup:
        def ports_for(agent: Agent) -> AgentPorts:
            ports = guarded.ports_for(agent)
            if agent is Agent.CONVERSATION:
                return replace(ports, line=LimitedLine(ports.line, call.budget))
            return call.overlay.over(ports) if agent in _SHARES_WHAT_IT_READS else ports

        return CallSetup(
            call_id=call.call_id,
            ports_for=ports_for,
            book=book,
            tries_per_detail=self._settings.tries_per_detail,
        )

    async def _save_history(self, info: CallInfo, call: OpenCall) -> None:
        results = [result for _, result in call.results]
        record = call_record(info.call_id, info.started_at, results)
        try:
            await self._records.save_call(record)
        except PortError:
            _logger.warning("could not save the call record", extra={"call_id": info.call_id})

    def _kept(self, call: OpenCall, entry: SubmissionEntry) -> str:
        """What the template guarantees an analyst, which no draft may replace."""
        result = reported([result for _, result in call.results])
        ended = template_details(call.results, call.facts, call.steps_for, drafted=True)
        return fixed_note(result, entry.verification) + ended

    # The goodbye

    async def _finish(self, call: OpenCall, agents: CallAgents | None) -> None:
        """The result is already kept, so nothing that fails here can change it."""
        call.budget.leave_room_to_finish()
        if agents is not None and call.facts is not None and not call.line.ended:
            ending = CallEnding(needs=tuple(_ending(call, *result) for result in call.results))
            await _attempt(agents.conversation.finish(ending, call.facts), call.call_id)
        if not call.line.ended:
            call.budget.leave_room_to_close()
            await _attempt(call.line.say(CloseTurn(say=GOODBYE)), call.call_id)


def _ending(call: OpenCall, need_number: int | None, result: NeedResult) -> NeedEnding:
    owner = result.next_owner
    to_a_queue = result.outcome in HANDOFF_OUTCOMES or result.outcome is Outcome.ROUTE_SPECIALIST
    return NeedEnding(
        need_number=need_number,
        outcome=result.outcome,
        reference=TicketRef(result.reference) if result.reference else None,
        next_owner=(QueueId(owner) if to_a_queue else GroupId(owner)) if owner else None,
        ticket_status=result.ticket_status,
        handed_off=bool(result.handed_to) and call.handoffs.confirmed(QueueId(result.handed_to)),
        ticket_refused=result.ticket_refused,
    )


async def _attempt(goodbye: Awaitable[object], call_id: CallId) -> None:
    try:
        await goodbye
    except Exception as error:  # noqa: BLE001 - the call must still be closed
        _log_failure("the goodbye", call_id, error)


def _log_failure(what: str, call_id: CallId, error: Exception) -> None:
    """Only the kind of error, because its message could hold what the caller said."""
    _logger.error("%s failed: %s", what, type(error).__name__, extra={"call_id": call_id})
