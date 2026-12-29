"""Talking to the caller, verifying them, and recording what they and the Critic answered."""

import asyncio
import re

from deskagent.contracts import (
    Agent,
    AgentTurn,
    BlockReason,
    CallContext,
    CallerEvent,
    CallFacts,
    CallOpening,
    CallStatus,
    ConfirmableWrite,
    ConfirmActionTurn,
    Confirmation,
    ConfirmDetailTurn,
    CriticVerdict,
    Detail,
    EmployeeId,
    EmployeeNumber,
    HangupEvent,
    HeardReply,
    KeypadEvent,
    PushResult,
    ReplyKind,
    Slot,
    SpeechEvent,
    TicketRef,
    TurnTrace,
    VerificationReply,
    WriteProposal,
)
from deskagent.domain.permissions import Operation
from deskagent.guardrails.call_guard import CallGuard, values_in
from deskagent.guardrails.verification import PushOutcome
from deskagent.ports import (
    Blocked,
    CircuitOpen,
    IdentityUnavailable,
    InvalidRequest,
    NotFound,
    ServiceUnreachable,
    VerificationOutcomeUnknown,
)

_COUNT = re.compile(r"[1-9]\d*", re.ASCII)
_CLOCK_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d", re.ASCII)
# What the caller tells us and no record can confirm. Only the shape can be checked.
_TOLD_BY_THE_CALLER = {Slot.SCOPE: _COUNT, Slot.DEADLINE: _CLOCK_TIME}


class CallLine:
    """One per call, shared by the agents that speak, so only one turn is under way at a time."""

    def __init__(self, guard: CallGuard) -> None:
        self._guard = guard
        self._speaking = asyncio.Lock()
        self._started = False
        self._turns = 0

    async def start(self, agent: Agent) -> CallOpening:
        guard = self._guard
        async with guard.allow(agent, Operation.START_CALL):
            if self._started:
                raise Blocked(BlockReason.ALREADY_STARTED)
            self._started = True
            try:
                opened = await guard.service.caller.start(guard.context(agent))
            except ServiceUnreachable:
                self._started = False
                raise
            if opened.call_id != guard.call_id:
                raise Blocked(BlockReason.WRONG_CALL)
            signed_in = None
            if opened.session is not None and opened.session.verified:
                signed_in = opened.session.employee_id
                guard.verification.signed_in(signed_in)
                guard.learn_who_is_verified()
            heard = await guard.hear(agent, opened.events)
            return CallOpening(
                call_id=opened.call_id,
                started_at=opened.started_at,
                channel=opened.channel,
                signed_in=signed_in,
                events=heard,
            )

    async def say(
        self,
        agent: Agent,
        turn: AgentTurn,
        about: ConfirmableWrite | None,
        template: str | None,
        plain: str | None,
    ) -> HeardReply:
        guard = self._guard
        async with guard.allow(agent, Operation.SPEAK), self._speaking:
            context = guard.context(agent)
            if isinstance(turn, ConfirmActionTurn) != (about is not None):
                raise Blocked(BlockReason.WRONG_QUESTION)
            if about is not None:
                await guard.require_write(context, about)
            try:
                self._check(turn, template)
            except Blocked as blocked:
                if plain is None:
                    raise
                await guard.trace_block(agent, Operation.SPEAK, blocked)
                turn = type(turn).model_validate({**turn.model_dump(), "say": plain})
                self._check(turn, template)
            # Nothing waits between the check and the turn leaving.
            self._turns += 1
            number = self._turns
            if isinstance(turn, ConfirmActionTurn) and about is not None:
                guard.approvals.question_asked(number, about, turn)
            began = guard.tracer.now()
            events = await guard.service.caller.turn(context, turn)
            guard.approvals.question_answered(number, events)
            reply = HeardReply(turn=number, events=await guard.hear(agent, events))
            await guard.tracer.record(context, _trace_of(turn, events), began=began)
            return reply

    def _check(self, turn: AgentTurn, template: str | None) -> None:
        said = turn.model_dump(mode="json", exclude={"act", "slot", "channel"})
        self._guard.outgoing.check(
            tuple(values_in(said)),
            template=self._guard.template(template),
            read_back=turn.slot if isinstance(turn, ConfirmDetailTurn) else None,
        )


class AgentLine:
    """One agent's way to speak, look up a detail, push, and record answers."""

    def __init__(self, guard: CallGuard, agent: Agent, line: CallLine) -> None:
        self._guard = guard
        self._agent = agent
        self._line = line

    async def start(self) -> CallOpening:
        return await self._line.start(self._agent)

    async def say(
        self,
        turn: AgentTurn,
        *,
        about: ConfirmableWrite | None = None,
        template: str | None = None,
        plain: str | None = None,
    ) -> HeardReply:
        return await self._line.say(self._agent, turn, about, template, plain)

    async def status(self) -> CallStatus:
        guard = self._guard
        async with guard.allow(self._agent, Operation.READ_CALL_STATUS):
            status = await guard.service.queue.status(guard.context(self._agent))
            if status.call_id != guard.call_id:
                raise Blocked(BlockReason.WRONG_CALL)
            guard.verification.status_names(status.verified_employee_id)
            guard.learn_who_is_verified()
            return status

    async def verify(self, context: CallContext, employee_id: EmployeeId) -> VerificationReply:
        guard = self._guard
        async with guard.allow(self._agent, Operation.VERIFY):
            context = guard.context(self._agent, context)
            if guard.verification.resend_due:
                guard.verification.check(employee_id)  # no wait for a push that may not go
                await guard.resend.wait()
            # Checked again in full: the wait may have changed what is allowed. Nothing waits
            # between here and the push leaving.
            guard.verification.check(employee_id)
            if guard.service.caller.has_spoken(context):
                raise Blocked(BlockReason.CALLER_SPOKE)  # perhaps to correct their number
            guard.verification.reserve(employee_id)
            # Whatever else happens, a push that may have gone out is never repeated.
            outcome = PushOutcome.UNKNOWN
            try:
                reply = await guard.service.identity.verify(context, employee_id)
                if reply.employee_id != employee_id:
                    raise VerificationOutcomeUnknown
                approved = reply.result is PushResult.APPROVED
                outcome = PushOutcome.APPROVED if approved else PushOutcome.DENIED
                return reply
            except IdentityUnavailable:
                outcome = PushOutcome.UNAVAILABLE
                raise
            except CircuitOpen:
                outcome = PushOutcome.HELD_BACK
                raise
            except ServiceUnreachable:
                outcome = PushOutcome.NOT_SENT
                raise
            finally:
                guard.verification.settle(outcome)
                guard.learn_who_is_verified()

    async def may_read_back(self, slot: Slot, value: str) -> bool:
        guard = self._guard
        async with guard.allow(self._agent, Operation.CHECK_RECORD):
            guard.outgoing.refuse_secrets([value])
            allowed = await self._checks_out(slot, value)
            if allowed:
                guard.outgoing.allow_read_back(slot, value)
            return allowed

    async def _checks_out(self, slot: Slot, value: str) -> bool:
        guard, context = self._guard, self._guard.context(self._agent)
        if slot in _TOLD_BY_THE_CALLER:
            return _TOLD_BY_THE_CALLER[slot].fullmatch(value) is not None
        if slot is Slot.TICKET_REF:
            guard.require_verified()
        try:
            if slot in (Slot.EMPLOYEE_ID, Slot.PRINCIPAL):
                number = EmployeeNumber(value)
                return await guard.service.directory.find_by_number(context, number) is not None
            if slot is Slot.TICKET_REF:
                await guard.require_ticket(context, TicketRef(value))
                return True
        except Blocked as blocked:
            if blocked.reason is BlockReason.CANNOT_KEEP_RECORDS:
                raise  # it says nothing about the ticket
        except (NotFound, InvalidRequest):
            pass  # the same answer for a ticket that is missing and one that is private
        return False

    async def facts_are(self, facts: CallFacts) -> None:
        guard = self._guard
        async with guard.allow(self._agent, Operation.RECORD_ANSWERS):
            if facts.call_id != guard.call_id:
                raise Blocked(BlockReason.WRONG_CALL)
            held = guard.facts
            if held is not None and facts != held and facts.revision <= held.revision:
                raise Blocked(BlockReason.STALE_FACTS)
            confirmed = tuple(_confirmed_in(facts))
            guard.outgoing.refuse_secrets(confirmed)
            guard.facts = facts
            guard.approvals.facts_are_at(facts.revision)
            guard.outgoing.set_facts(*confirmed)

    async def caller_answered(self, confirmation: Confirmation) -> None:
        async with self._guard.allow(self._agent, Operation.RECORD_ANSWERS):
            self._guard.approvals.record_confirmation(confirmation)

    async def critic_answered(self, proposal: WriteProposal, verdict: CriticVerdict) -> None:
        async with self._guard.allow(self._agent, Operation.RECORD_VERDICT):
            self._guard.approvals.record_verdict(proposal, verdict)


def _trace_of(turn: AgentTurn, events: tuple[CallerEvent, ...]) -> TurnTrace:
    """How long it was and what kind of answer came, never a word of either."""
    return TurnTrace(
        act=turn.act,
        slot=getattr(turn, "slot", None),
        words=len(turn.say.split()),
        replies=tuple(_kind_of(event) for event in events),
    )


def _kind_of(event: CallerEvent) -> ReplyKind:
    if isinstance(event, SpeechEvent):
        return ReplyKind.INTERRUPTION if event.barge_in else ReplyKind.SPEECH
    if isinstance(event, KeypadEvent):
        return ReplyKind.KEYPAD
    return ReplyKind.HANGUP if isinstance(event, HangupEvent) else ReplyKind.SILENCE


def _confirmed_in(facts: CallFacts) -> list[str]:
    values: list[str] = []
    for holder in (facts, *facts.needs):
        for name in type(holder).model_fields:
            detail = getattr(holder, name)
            if isinstance(detail, Detail) and detail.confirmed:
                values += _text_of(detail.value)
    return values


def _text_of(value: object) -> list[str]:
    return list(values_in(value))
