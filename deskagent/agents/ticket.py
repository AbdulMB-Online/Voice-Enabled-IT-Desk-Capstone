"""The only agent that writes (VOI-21).

It works in two steps, so it cannot approve its own write: `propose` builds the write, the
orchestrator collects the caller's yes and the Critic's approval, then `send` sends it. After
a lost answer the record is looked up among those that were not there before the send. It is
sent again only when the service itself gave up waiting and no such record exists.
"""

from dataclasses import dataclass

from deskagent.contracts import (
    BlockReason,
    CallContext,
    CallFacts,
    HandedOff,
    HandOff,
    HandoffAction,
    HandoffReason,
    IncidentAction,
    IncidentFilter,
    NoteAction,
    Proceed,
    QueueId,
    Rebuild,
    Receipt,
    RedactedText,
    ReportAction,
    ResolutionStep,
    SendResult,
    TicketAction,
    TicketRef,
    WriteAction,
    WriteProposal,
    Written,
)
from deskagent.domain.lost_report import one_lost_workspace
from deskagent.domain.ticket.lookup import (
    ABSENT,
    UNKNOWN,
    Answer,
    Found,
    look_for_incident,
    look_for_note,
    look_for_report,
    look_for_ticket,
)
from deskagent.domain.ticket.text import Background, plain_text, record_text
from deskagent.guardrails.writes import write_key
from deskagent.policy.book import PolicyBook
from deskagent.ports import (
    ActionNotPermitted,
    Blocked,
    CallNotActive,
    CircuitOpen,
    GuardedWrites,
    IncidentReader,
    InvalidRequest,
    NotAuthorized,
    NotFound,
    PortError,
    ServiceUnreachable,
    TicketReader,
    TransportFailure,
    WriteOutcomeUnknown,
)

_SENDS = 2  # for one record in the whole call: the second only if the first is proved not recorded
_REBUILDABLE = frozenset({BlockReason.UNKNOWN_NUMBER, BlockReason.SUSPECTED_SECRET})
_NEVER_ALLOWED = frozenset(
    {
        BlockReason.AGENT_NOT_ALLOWED,
        BlockReason.NOT_VERIFIED,
        BlockReason.NOT_AUTHORIZED,
        BlockReason.AUTHORITY_UNKNOWN,
    }
)
# An earlier send of it may have been recorded, or the desk's own database is down.
_NOT_NOW = frozenset({BlockReason.ALREADY_SENT, BlockReason.CANNOT_KEEP_RECORDS})
_REFUSALS = (ActionNotPermitted, CallNotActive, InvalidRequest, NotAuthorized, NotFound)


class StaleDecision(ValueError):
    """The decision was made from other facts than the ones given."""


@dataclass(frozen=True)
class TicketPorts:
    tickets: TicketReader
    incidents: IncidentReader
    writes: GuardedWrites


@dataclass
class _Sends:
    """What was sent for one record. Kept for the call, since late speech can stop a second send
    and the caller then agrees again."""

    made: int = 0
    # The records there before a send that timed out. Only set after one, because that write may
    # still turn up, and must not then pass for an older record.
    before: frozenset[str] | None = None


class Ticket:
    """One per call, like its ports."""

    def __init__(self, ports: TicketPorts) -> None:
        self._ports = ports
        self._handed_off: dict[QueueId, Receipt] = {}
        self._written: dict[str, Written] = {}  # by action fingerprint
        self._sends: dict[str, _Sends] = {}  # by record, so a corrected write shares its sends

    def propose(
        self,
        decision: Proceed,
        facts: CallFacts,
        *,
        plainly: bool = False,
        steps: tuple[ResolutionStep, ...] = (),
    ) -> WriteProposal | None:
        """None when the decision writes nothing. A note keeps its fuller words when they hold
        the deadline, which is kept nowhere else (DESK-ACCESS-2026 section 5)."""
        if decision.facts_revision != facts.revision:
            raise StaleDecision
        if decision.write is None:
            return None
        write, deadline = decision.write, _deadline(facts, decision.need_number)
        only_here = isinstance(write, NoteAction) and deadline is not None
        plain = plainly and not only_here
        return WriteProposal(
            call_id=facts.call_id,
            need_number=decision.need_number,
            facts_revision=facts.revision,
            action=write,
            text=RedactedText(
                plain_text(write, _stated(facts, write, decision.need_number))
                if plain
                else record_text(write, deadline, _background(decision, facts, steps))
            ),
        )

    async def hand_off(self, decision: HandOff, summary: RedactedText | None = None) -> HandedOff:
        return await self._hand_off(decision.queue, decision.reason, summary)

    async def send(
        self, context: CallContext, facts: CallFacts, proposal: WriteProposal, book: PolicyBook
    ) -> SendResult:
        """Blocked propagates when an approval is missing or stale: nothing was sent.

        An action already written is answered with what was written, and nothing is sent.
        """
        done = self._written.get(proposal.action.fingerprint)
        if done is not None:
            return done
        result = await self._send(context, facts, proposal, book)
        if isinstance(result, Written):
            self._written[proposal.action.fingerprint] = result
        return result

    async def _send(
        self, context: CallContext, facts: CallFacts, proposal: WriteProposal, book: PolicyBook
    ) -> SendResult:
        followup = QueueId(book.handoff_queue)
        sends = self._sends.setdefault(write_key(proposal.action), _Sends())
        before = sends.before
        if before is None:
            before = await self._matching(context, proposal)
        elif await self._look(context, proposal, before) is not ABSENT:
            return await self._hand_off(followup, HandoffReason.DEPENDENCY_DOWN)
        while sends.made < _SENDS:
            try:
                receipt = await self._ports.writes.write(proposal)
                return _written(proposal.action, receipt)
            except WriteOutcomeUnknown as lost:
                sends.made, sends.before = sends.made + 1, before
                try:
                    answer = await self._look(context, proposal, before)
                    if isinstance(answer, Found):
                        receipt = await self._ports.writes.found(proposal, answer.reference)
                        return _written(proposal.action, receipt)
                    # After a dropped connection the service may still be recording it, so
                    # finding nothing proves nothing.
                    gave_up = not isinstance(lost, TransportFailure)
                    if answer is ABSENT and gave_up and sends.made < _SENDS:
                        await self._ports.writes.not_found(proposal)
                        continue
                except PortError:
                    pass
                break
            except CircuitOpen:
                break  # the breaker held it back, and would again: nothing is sent twice
            except ServiceUnreachable:
                sends.made += 1  # it never left, so it cannot be recorded
            except Blocked as blocked:
                if blocked.reason in _REBUILDABLE:
                    return await self._rebuild(facts, proposal, followup)
                if blocked.reason in _NEVER_ALLOWED:
                    return await self._hand_off(followup, HandoffReason.CANNOT_DECIDE)
                if blocked.reason in _NOT_NOW:
                    break
                raise
            except _REFUSALS:
                return await self._hand_off(followup, HandoffReason.CANNOT_DECIDE)
            except PortError:  # a dependency failed in a way that proves nothing
                break
        return await self._hand_off(followup, HandoffReason.DEPENDENCY_DOWN)

    async def _rebuild(
        self, facts: CallFacts, proposal: WriteProposal, followup: QueueId
    ) -> SendResult:
        """Plainer words help only when the words are what was blocked."""
        deadline = _stated(facts, proposal.action, proposal.need_number)
        plain = RedactedText(plain_text(proposal.action, deadline))
        if proposal.text == plain or not _told_by_the_caller(facts, proposal):
            return await self._hand_off(followup, HandoffReason.CANNOT_DECIDE)
        return Rebuild(proposal=proposal.model_copy(update={"text": plain}))

    async def _hand_off(
        self, queue: QueueId, reason: HandoffReason, summary: RedactedText | None = None
    ) -> HandedOff:
        """One handoff per queue per call, so a later one is answered with the first."""
        receipt, never_left = self._handed_off.get(queue), False
        for _ in range(_SENDS):
            if receipt is not None:
                break
            try:
                receipt = await self._ports.writes.hand_off(queue, reason, summary=summary)
                never_left = False
            except ServiceUnreachable:
                never_left = True
            except PortError:
                never_left = False
                break
        if receipt is not None:
            self._handed_off[queue] = receipt
        return HandedOff(queue=queue, reason=reason, receipt=receipt, never_left=never_left)

    async def _matching(
        self, context: CallContext, proposal: WriteProposal
    ) -> frozenset[str] | None:
        """The records already there before the send. None when they cannot be read."""
        action = proposal.action
        tickets, incidents = self._ports.tickets, self._ports.incidents
        try:
            if isinstance(action, NoteAction):
                ticket = await tickets.ticket(context, action.ticket_ref)
                return frozenset(note.note_id for note in ticket.notes)
            if isinstance(action, TicketAction):
                listed = await tickets.tickets_for(context, action.requester_id)
                return frozenset(found.ticket_ref for found in listed)
            if isinstance(action, IncidentAction):
                summaries = await incidents.incidents(context, IncidentFilter.ALL)
                return frozenset(summary.incident_ref for summary in summaries)
            if isinstance(action, ReportAction):
                incident = await incidents.incident(context, action.incident_ref)
                return frozenset(report.report_id for report in incident.reports)
        except PortError:
            return None
        return None  # a handoff is never looked up

    async def _look(
        self, context: CallContext, proposal: WriteProposal, before: frozenset[str] | None
    ) -> Answer:
        """A read that fails or is blocked proves nothing."""
        if before is None:
            return UNKNOWN
        action, text = proposal.action, proposal.text
        tickets, incidents = self._ports.tickets, self._ports.incidents
        try:
            if isinstance(action, NoteAction):
                ticket = await tickets.ticket(context, action.ticket_ref)
                return look_for_note(ticket.notes, text, before)
            if isinstance(action, TicketAction):
                listed = await tickets.tickets_for(context, action.requester_id)
                return look_for_ticket(listed, action, text, before)
            if isinstance(action, IncidentAction):
                summaries = await incidents.incidents(context, IncidentFilter.ALL)
                new = [
                    await incidents.incident(context, summary.incident_ref)
                    for summary in summaries
                    if summary.incident_ref not in before
                ]
                return look_for_incident(new, action, text, before)
            if isinstance(action, ReportAction):
                incident = await incidents.incident(context, action.incident_ref)
                return look_for_report(incident.reports, action, text, before)
        except PortError:
            return UNKNOWN
        return UNKNOWN  # a handoff is never looked up


def _written(action: WriteAction, receipt: Receipt) -> Written:
    if isinstance(action, HandoffAction):
        raise ValueError("a handoff is made with hand_off")
    if isinstance(action, NoteAction):
        return Written(receipt=receipt, reference=action.ticket_ref)
    if isinstance(action, ReportAction):
        return Written(receipt=receipt, reference=action.incident_ref)
    return Written(receipt=receipt, reference=TicketRef(receipt.reference))


def _told_by_the_caller(facts: CallFacts, proposal: WriteProposal) -> bool:
    """The gateway also blocks a count or a deadline the caller never confirmed."""
    action = proposal.action
    need = next((n for n in facts.needs if n.number == proposal.need_number), None)
    if one_lost_workspace(need, action):
        return True
    if isinstance(action, IncidentAction | ReportAction):
        scope = need.scope if need else None
        return scope is not None and scope.confirmed and scope.value == action.affected_count
    if isinstance(action, TicketAction) and action.deadline is not None:
        deadline = need.deadline if need else None
        return deadline is not None and deadline.confirmed and deadline.value == action.deadline
    return True


def _stated(facts: CallFacts, action: WriteAction, need_number: int) -> str | None:
    """The deadline the record holds: a ticket carries its own, anything else takes the need's."""
    if isinstance(action, TicketAction):
        return action.deadline
    return _deadline(facts, need_number)


def _deadline(facts: CallFacts, need_number: int) -> str | None:
    need = next((n for n in facts.needs if n.number == need_number), None)
    if need is None or need.deadline is None or not need.deadline.confirmed:
        return None
    return need.deadline.value


def _background(
    decision: Proceed, facts: CallFacts, steps: tuple[ResolutionStep, ...]
) -> Background:
    need = next((n for n in facts.needs if n.number == decision.need_number), None)
    return Background(
        need=need, steps=steps, ticket_status=decision.ticket_status, others=facts.needs
    )
