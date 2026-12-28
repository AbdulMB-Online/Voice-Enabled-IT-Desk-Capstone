"""Finishes the calls a crash cut short. They are handed off, never started or pushed again."""

import logging
from contextlib import suppress

from deskagent.contracts import (
    Agent,
    CallCheckpoint,
    CallId,
    CallStatus,
    CaseType,
    CloseTurn,
    HandoffReason,
    JournalEntry,
    JournalState,
    Outcome,
    QueueId,
    SubmissionEntry,
    WriteKind,
)
from deskagent.domain.call.report import NeedResult, call_record, identity_from, submission_entry
from deskagent.guardrails.gateway import GuardGateway
from deskagent.observability.tracer import Tracer
from deskagent.orchestration.handoff_review import HandoffReview
from deskagent.orchestration.handoffs import Handoffs
from deskagent.orchestration.step_log import StepLog
from deskagent.ports import (
    AgentPorts,
    CallNotActive,
    Checkpoints,
    PortError,
    RecordsReader,
    RecordsWriter,
    WriteJournal,
)

GOODBYE = "I am sorry, something went wrong on our side. Please use the support app. Goodbye."

_REASON = HandoffReason.DEPENDENCY_DOWN  # why the desk stopped is all it knows after a crash

_logger = logging.getLogger(__name__)


class InterruptedCalls:
    def __init__(
        self,
        *,
        gateway: GuardGateway,
        checkpoints: Checkpoints,
        journal: WriteJournal,
        records: RecordsWriter,
        kept_before: RecordsReader,
        review: HandoffReview,
        tracer: Tracer,
        follow_up: QueueId,
        security: QueueId,
        recovery: QueueId,
    ) -> None:
        self._gateway = gateway
        self._checkpoints = checkpoints
        self._journal = journal
        self._records = records
        self._kept_before = kept_before
        self._review = review
        self._tracer = tracer
        self._follow_up = follow_up
        self._security = security
        self._recovery = recovery

    async def finish(self, status: CallStatus, held: CallCheckpoint | None) -> SubmissionEntry:
        """Raises a PortError when the call could not be finished. It can then be tried again."""
        call_id = status.call_id
        ports = self._gateway.open(call_id).ports_for(Agent.ORCHESTRATOR)
        entry = held.entry if held is not None else None
        if entry is None:
            await self._checkpoints.begin(call_id)
            entry = await self._hand_off(ports, status)
            await self._checkpoints.settle(call_id, entry)
        if not status.ended:
            with suppress(CallNotActive):  # it may have ended by itself in the meantime
                await ports.line.say(CloseTurn(say=GOODBYE))
        await self._checkpoints.close(call_id)
        return entry

    async def _hand_off(self, ports: AgentPorts, status: CallStatus) -> SubmissionEntry:
        handoffs_before = await self._handoffs_before(status.call_id)
        await self._review_what_was_sent(handoffs_before)
        owner = self._handed_to(handoffs_before)
        if owner is None and not status.ended:
            after = await self._last_step(status.call_id)
            log = StepLog(status.call_id, self._records, self._tracer, after=after)
            handoffs = Handoffs(status.call_id, ports.writes, log, self._review)
            sent = await handoffs.direct(self._follow_up, _REASON, CaseType.SERVICE_REQUEST)
            owner = sent.queue if sent.confirmed else None
        elif owner is None and not handoffs_before:  # nobody can be handed a call that is over
            await self._review.not_confirmed(
                status.call_id,
                self._follow_up,
                _REASON,
                CaseType.SERVICE_REQUEST,
                not_received=True,
            )
        security = owner == self._security
        result = NeedResult(
            outcome=Outcome.SECURITY_ESCALATION if security else Outcome.SECURE_HANDOFF,
            case_type=self._case_type(owner),
            next_owner=owner or "",
        )
        await self._save_history(status, result)
        return submission_entry(status.call_id, identity_from(status), result)

    # A database still has what the call did before the crash. Without one there is nothing. Losing
    # history is no reason to leave a caller without a handoff.

    async def _last_step(self, call_id: CallId) -> int:
        try:
            steps = await self._kept_before.steps_for(call_id)
        except PortError:
            _logger.warning("could not read the earlier steps", extra={"call_id": call_id})
            return 0
        return steps[-1].seq if steps else 0

    async def _save_history(self, status: CallStatus, result: NeedResult) -> None:
        """A record saved just before the crash is kept: it can name a ticket this one cannot."""
        try:
            if await self._kept_before.call(status.call_id) is None:
                record = call_record(status.call_id, status.started_at, [result])
                await self._records.save_call(record)
        except PortError:
            _logger.warning("could not save the call record", extra={"call_id": status.call_id})

    async def _handoffs_before(self, call_id: CallId) -> tuple[JournalEntry, ...]:
        entries = await self._journal.entries(call_id)
        return tuple(entry for entry in entries if entry.kind is WriteKind.HANDOFF)

    async def _review_what_was_sent(self, handoffs: tuple[JournalEntry, ...]) -> None:
        """The crash may have come before the result of a handoff was noted for a person.

        An entry that says it was not recorded may be about an earlier try, if the journal failed
        for the last one. So only a confirmed one is taken at its word."""
        for entry in handoffs:
            queue = QueueId(entry.target)
            if entry.state is JournalState.COMMITTED:
                await self._review.confirmed(entry.call_id, queue)
            else:
                await self._review.not_confirmed(
                    entry.call_id, queue, _REASON, self._case_type(queue)
                )

    def _handed_to(self, handoffs: tuple[JournalEntry, ...]) -> str | None:
        """The queue that confirmed a handoff before the crash, security first. If a handoff may
        have been made but was not confirmed, the gateway finds it in the journal and refuses
        another."""
        confirmed = [entry.target for entry in handoffs if entry.state is JournalState.COMMITTED]
        if self._security in confirmed:
            return self._security
        return confirmed[0] if confirmed else None

    def _case_type(self, queue: str | None) -> CaseType:
        to_security = queue in (self._security, self._recovery)
        return CaseType.SECURITY if to_security else CaseType.SERVICE_REQUEST
