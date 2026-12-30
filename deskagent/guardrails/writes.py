"""Every write goes through here: checked, approved, journalled, then sent once."""

import logging
from collections.abc import Awaitable, Callable, Mapping
from types import MappingProxyType
from typing import TypeVar

from deskagent.contracts import (
    Agent,
    BlockReason,
    CallContext,
    ConfirmableWrite,
    Detail,
    HandoffAction,
    HandoffReason,
    IncidentAction,
    IncidentRef,
    JournalState,
    Need,
    NoteAction,
    QueueId,
    Receipt,
    RedactedText,
    ReportAction,
    TicketAction,
    WriteAction,
    WriteKind,
    WriteProposal,
)
from deskagent.domain.lost_report import POLICY_COUNT_TEXT, one_lost_workspace
from deskagent.domain.permissions import Operation
from deskagent.guardrails.call_guard import CallGuard, values_in
from deskagent.guardrails.handoff_texts import HANDOFF_TEXTS
from deskagent.ports import (
    ActionNotPermitted,
    AuthorityNotChecked,
    Blocked,
    CallNotActive,
    CircuitOpen,
    IncidentListener,
    InvalidRequest,
    NotAuthorized,
    NotFound,
    OpenedIncident,
    PortError,
    ServiceUnreachable,
    StoreConflict,
    StoreUnavailable,
    WriteJournal,
)

ValueT = TypeVar("ValueT")

_OPERATIONS: Mapping[str, Operation] = MappingProxyType(
    {
        "note": Operation.ADD_NOTE,
        "ticket": Operation.CREATE_TICKET,
        "incident": Operation.OPEN_INCIDENT,
        "report": Operation.ADD_REPORT,
    }
)
# The service said no, or never got it. After any other error the write may have happened.
_NOT_MADE = (
    ActionNotPermitted,
    CallNotActive,
    InvalidRequest,
    NotAuthorized,
    NotFound,
    ServiceUnreachable,
)
_TEXTS_ALLOWED = 2  # the first, and one rebuild

_logger = logging.getLogger(__name__)


def write_key(action: WriteAction) -> str:
    """One write of a kind per record per call. The fields are left out on purpose: a report
    with a corrected count is still the same report."""
    kind = f"{action.kind}:{action.type}" if isinstance(action, TicketAction) else action.kind
    return f"{kind}:{action.target.casefold()}"


class CallWrites:
    """One per call, shared by the agents that write or hand off."""

    def __init__(
        self, guard: CallGuard, journal: WriteJournal, incidents: IncidentListener | None = None
    ) -> None:
        self._guard = guard
        self._journal = journal
        self._incidents = incidents
        self._states: dict[str, JournalState] = {}
        self._texts_blocked: dict[str, list[BlockReason]] = {}
        self._resend_due: set[str] = set()  # sent and not recorded, so the next send is a resend

    async def write(self, agent: Agent, proposal: WriteProposal, template: str | None) -> Receipt:
        action = _confirmable(proposal)
        guard, key = self._guard, write_key(action)
        async with guard.allow(agent, _OPERATIONS[action.kind]):
            await self._wait_before_a_resend(key)
            context = guard.context(agent)
            await self._require_authority(context, action)
            # Nothing waits from here until the write is reserved, so it can be reserved once.
            self._refuse_a_second(key)
            self._check_text(key, proposal, action, template)
            guard.approvals.reserve(proposal)
            self._states[key] = JournalState.PENDING
            await self._journal_write(context, key, proposal, action, template)
            try:
                return await self._send(key, action, self._sender(context, action, proposal.text))
            except ServiceUnreachable:
                guard.approvals.release(proposal)
                raise

    async def found(self, agent: Agent, proposal: WriteProposal, reference: str) -> Receipt:
        action = _confirmable(proposal)
        async with self._guard.allow(agent, _OPERATIONS[action.kind]):
            await self._commit_found(write_key(action), action, reference)
            return Receipt(
                call_id=self._guard.call_id,
                kind=WriteKind(action.kind),
                reference=reference,
                action_fingerprint=action.fingerprint,
            )

    async def not_found(self, agent: Agent, proposal: WriteProposal) -> None:
        action = _confirmable(proposal)
        async with self._guard.allow(agent, _OPERATIONS[action.kind]):
            key = write_key(action)
            await self._settle_unknown(key, JournalState.NOT_RECORDED)
            self._guard.approvals.release(proposal)
            self._resend_due.add(key)

    async def hand_off(
        self,
        agent: Agent,
        queue: QueueId,
        reason: HandoffReason,
        summary: RedactedText | None,
        template: str | None,
    ) -> Receipt:
        action = HandoffAction(queue=queue)
        guard, key = self._guard, write_key(action)
        async with guard.allow(agent, Operation.HAND_OFF):
            await self._wait_before_a_resend(key)
            context = guard.context(agent)
            wording = guard.template(template)
            guard.outgoing.refuse_secrets([queue])
            self._refuse_a_second(key)
            self._states[key] = JournalState.PENDING
            text = HANDOFF_TEXTS[reason]
            if await self._journal_handoff(key, queue) and summary is not None:
                try:
                    guard.outgoing.check([queue, summary], template=wording)
                    text = summary
                except Blocked as blocked:
                    await guard.trace_block(agent, Operation.HAND_OFF, blocked)
            service = guard.service.handoffs
            return await self._send(key, action, lambda: service.hand_off(context, action, text))

    def not_received(self, queue: QueueId) -> bool:
        """Not asked of the journal: if it failed, it still tells of the try before."""
        return self._states.get(write_key(HandoffAction(queue=queue))) is JournalState.NOT_RECORDED

    # Before sending

    async def _wait_before_a_resend(self, key: str) -> None:
        """Only waits. Every check comes after it, so none is passed on what was true before."""
        if key in self._resend_due:
            await self._guard.resend.wait()
            self._resend_due.discard(key)  # only now, so a wait cut short is still owed

    async def _require_authority(self, context: CallContext, action: ConfirmableWrite) -> None:
        """The check reads records. If it gets no answer, no write was tried, so none is resent."""
        try:
            await self._guard.require_write(context, action)
        except ServiceUnreachable:
            raise AuthorityNotChecked from None

    def _refuse_a_second(self, key: str) -> None:
        if self._states.get(key, JournalState.NOT_RECORDED) is not JournalState.NOT_RECORDED:
            raise Blocked(BlockReason.ALREADY_SENT)

    def _check_text(
        self, key: str, proposal: WriteProposal, action: ConfirmableWrite, template: str | None
    ) -> None:
        earlier = self._texts_blocked.setdefault(key, [])
        if len(earlier) >= _TEXTS_ALLOWED:
            raise Blocked(earlier[-1])
        parts = (*values_in(action.model_dump(mode="json", exclude={"kind"})), proposal.text)
        try:
            if one_lost_workspace(self._need(proposal.need_number), action):
                parts = self._without_the_policy_count(parts, action, proposal.text)
            self._guard.outgoing.check(parts, template=self._guard.template(template))
        except Blocked as blocked:
            earlier.append(blocked.reason)
            raise
        self._check_told_by_the_caller(proposal.need_number, action)

    def _without_the_policy_count(
        self, parts: tuple[str, ...], action: ConfirmableWrite, text: str
    ) -> tuple[str, ...]:
        """No record or caller gave the policy's count, so it is set aside where it belongs, in
        its field and its one sentence, after everything has been searched for secrets."""
        self._guard.outgoing.refuse_secrets(parts)
        fields = action.model_dump(mode="json", exclude={"kind", "affected_count"})
        return (*values_in(fields), text.replace(POLICY_COUNT_TEXT, "", 1))

    def _need(self, number: int) -> Need | None:
        facts = self._guard.facts
        needs = facts.needs if facts is not None else ()
        return next((need for need in needs if need.number == number), None)

    def _check_told_by_the_caller(self, need_number: int, action: ConfirmableWrite) -> None:
        """A count or a deadline has one source, so a record that holds the same number is none."""
        need = self._need(need_number)
        if isinstance(action, IncidentAction | ReportAction):
            told = need is not None and (
                _confirmed(need.scope, action.affected_count) or one_lost_workspace(need, action)
            )
        elif isinstance(action, TicketAction) and action.deadline is not None:
            told = need is not None and _confirmed(need.deadline, action.deadline)
        else:
            return
        if not told:
            raise Blocked(BlockReason.UNKNOWN_NUMBER)

    async def _journal_write(
        self,
        context: CallContext,
        key: str,
        proposal: WriteProposal,
        action: ConfirmableWrite,
        template: str | None,
    ) -> None:
        call_id = self._guard.call_id
        try:
            await self._journal.begin(call_id, key, WriteKind(action.kind), action.target)
        except StoreConflict:
            self._states[key] = JournalState.UNKNOWN
            raise Blocked(BlockReason.ALREADY_SENT) from None
        except BaseException:
            del self._states[key]
            self._guard.approvals.release(proposal)
            raise
        try:
            # The facts, or what we suspect, may have changed while the journal was written, and
            # the caller may have spoken since their yes.
            if self._guard.service.caller.has_spoken(context):
                self._guard.approvals.caller_spoke()
            self._guard.approvals.still_reserved(proposal)
            self._guard.require_history()
            self._check_text(key, proposal, action, template)
        except Blocked:
            self._states[key] = JournalState.NOT_RECORDED
            self._guard.approvals.release(proposal)
            await self._note_in_journal(key, JournalState.NOT_RECORDED)
            raise

    async def _journal_handoff(self, key: str, queue: QueueId) -> bool:
        """Whether the journal took it. A handoff goes ahead without, with its fixed text."""
        try:
            await self._journal.begin(self._guard.call_id, key, WriteKind.HANDOFF, queue)
        except StoreUnavailable:
            return False
        except StoreConflict:
            self._states[key] = JournalState.UNKNOWN
            raise Blocked(BlockReason.ALREADY_SENT) from None
        except BaseException:
            del self._states[key]
            raise
        return True

    # Sending, and after

    def _sender(
        self, context: CallContext, action: ConfirmableWrite, text: RedactedText
    ) -> Callable[[], Awaitable[Receipt]]:
        tickets, incidents = self._guard.service.ticket_writes, self._guard.service.incident_writes
        if isinstance(action, NoteAction):
            return lambda: tickets.add_note(context, action, text)
        if isinstance(action, TicketAction):
            return lambda: tickets.create_ticket(context, action, text)
        if isinstance(action, IncidentAction):
            return lambda: incidents.open_incident(context, action, text)
        return lambda: incidents.add_report(context, action, text)

    async def _send(
        self, key: str, action: WriteAction, send: Callable[[], Awaitable[Receipt]]
    ) -> Receipt:
        try:
            receipt = await send()
        except _NOT_MADE as error:
            self._states[key] = JournalState.NOT_RECORDED
            if isinstance(error, ServiceUnreachable) and not isinstance(error, CircuitOpen):
                self._resend_due.add(key)  # it was tried and never left: not so when held back
            await self._note_in_journal(key, JournalState.NOT_RECORDED)
            raise
        except PortError:
            self._states[key] = JournalState.UNKNOWN
            await self._note_in_journal(key, JournalState.UNKNOWN)
            raise
        except BaseException:
            # Cancelled, or a bug. The journal still says pending, which also stops a resend.
            self._states[key] = JournalState.UNKNOWN
            raise
        self._states[key] = JournalState.COMMITTED
        self._guard.outgoing.learn_records(receipt.reference)
        await self._tell_of_incident(action, receipt.reference)
        await self._note_in_journal(key, JournalState.COMMITTED, receipt.reference)
        return receipt

    async def _commit_found(self, key: str, action: ConfirmableWrite, reference: str) -> None:
        """The record is there, so a journal that is down does not hide it."""
        if self._states.get(key) is not JournalState.UNKNOWN:
            raise StoreConflict
        self._states[key] = JournalState.COMMITTED
        self._guard.outgoing.learn_records(reference)
        await self._tell_of_incident(action, reference)
        await self._note_in_journal(key, JournalState.COMMITTED, reference)

    async def _tell_of_incident(self, action: WriteAction, reference: str) -> None:
        """Before the journal, so a crash never leaves a finished write that nobody heard of."""
        facts = self._guard.facts
        if self._incidents is None or facts is None or not isinstance(action, IncidentAction):
            return
        incident = OpenedIncident(
            call_id=self._guard.call_id,
            reference=IncidentRef(reference),
            service_id=action.service_id,
            site_id=action.site_id,
            affected_count=action.affected_count,
            reported_at=facts.started_at,
        )
        try:
            await self._incidents.opened(incident)
        except PortError:
            _logger.warning("could not note a new incident", extra={"call_id": self._guard.call_id})

    async def _note_in_journal(
        self, key: str, state: JournalState, reference: str | None = None
    ) -> None:
        """Never hides what the service answered. An entry left pending stops a resend."""
        try:
            await self._journal.settle(self._guard.call_id, key, state, reference)
        except PortError:
            _logger.warning(
                "could not journal a write as %s",
                state.value,
                extra={"call_id": self._guard.call_id},
            )

    async def _settle_unknown(self, key: str, state: JournalState) -> None:
        if self._states.get(key) is not JournalState.UNKNOWN:
            raise StoreConflict
        self._states[key] = JournalState.PENDING  # so two reports of one lookup cannot both count
        try:
            await self._journal.settle(self._guard.call_id, key, state)
        except BaseException:
            self._states[key] = JournalState.UNKNOWN
            raise
        self._states[key] = state


class AgentWrites:
    def __init__(self, writes: CallWrites, agent: Agent) -> None:
        self._writes = writes
        self._agent = agent

    async def write(self, proposal: WriteProposal, *, template: str | None = None) -> Receipt:
        return await self._writes.write(self._agent, proposal, template)

    async def found(self, proposal: WriteProposal, reference: str) -> Receipt:
        return await self._writes.found(self._agent, proposal, reference)

    async def not_found(self, proposal: WriteProposal) -> None:
        await self._writes.not_found(self._agent, proposal)

    async def hand_off(
        self,
        queue: QueueId,
        reason: HandoffReason,
        *,
        summary: RedactedText | None = None,
        template: str | None = None,
    ) -> Receipt:
        return await self._writes.hand_off(self._agent, queue, reason, summary, template)

    def not_received(self, queue: QueueId) -> bool:
        return self._writes.not_received(queue)


def _confirmable(proposal: WriteProposal) -> ConfirmableWrite:
    if isinstance(proposal.action, HandoffAction):
        raise ValueError("a handoff is made with hand_off")
    return proposal.action


def _confirmed(detail: Detail[ValueT] | None, value: ValueT) -> bool:
    return detail is not None and detail.confirmed and detail.value == value
