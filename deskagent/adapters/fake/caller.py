"""A caller who says what a test lists, turn by turn. It does not imitate the simulator."""

from dataclasses import dataclass

from deskagent.adapters.fake.desk import FakeDesk
from deskagent.contracts import (
    AgentTurn,
    CallContext,
    CallerEvent,
    CallId,
    CallInfo,
    CallStart,
    CallStatus,
    CloseTurn,
    ConfirmActionTurn,
    InstructTurn,
    RequestContext,
    Session,
)
from deskagent.ports import InvalidRequest, NotFound


class UnexpectedTurn(AssertionError):
    """Not a PortError, so an agent cannot recover from a test mistake."""


@dataclass(frozen=True)
class CallerReply:
    events: tuple[CallerEvent, ...]
    expect: AgentTurn | None = None
    # The caller says yes to the write this turn proposes.
    agrees: bool = False


class FakeCaller:
    def __init__(self, desk: FakeDesk) -> None:
        self._desk = desk
        self._openings: dict[CallId, tuple[CallerEvent, ...]] = {}
        self._replies: dict[CallId, list[CallerReply]] = {}
        self._late: dict[CallId, tuple[CallerEvent, ...]] = {}
        self.turns: list[tuple[CallId, AgentTurn]] = []

    def opens_with(self, call_id: CallId, *events: CallerEvent) -> None:
        self._openings[call_id] = events

    def answers(self, call_id: CallId, *replies: CallerReply) -> None:
        self._replies.setdefault(call_id, []).extend(replies)

    def speaks_late(self, call_id: CallId, *events: CallerEvent) -> None:
        """The caller says this now, while nobody is asking. The next turn gives it back."""
        self._late[call_id] = events

    def unused(self, call_id: CallId) -> list[CallerReply]:
        return list(self._replies.get(call_id, []))

    async def start(self, context: CallContext) -> CallStart:
        self._desk.seen(context)
        call = self._call(context.call_id)
        self._desk.start_call(call.call_id)
        verified = self._desk.state(call.call_id).verified
        return CallStart(
            call_id=call.call_id,
            started_at=call.started_at,
            channel=call.channel,
            session=Session(employee_id=verified, verified=True) if verified else None,
            events=self._openings.get(call.call_id, ()),
        )

    async def turn(self, context: CallContext, turn: AgentTurn) -> tuple[CallerEvent, ...]:
        call = self._desk.active_call(context)
        articles = {article.kb_id for article in self._desk.world.articles}
        if isinstance(turn, InstructTurn) and turn.article_id not in articles:
            raise InvalidRequest
        if call.call_id in self._late and not isinstance(turn, CloseTurn):
            return self._late.pop(call.call_id)
        replies = self._replies.get(call.call_id, [])
        if not replies:
            raise UnexpectedTurn(f"no reply is listed for the {turn.act} turn")
        reply = replies[0]
        if reply.expect is not None and reply.expect != turn:
            raise UnexpectedTurn(f"the {turn.act} turn is not the one the test expected")
        if reply.agrees:
            if not isinstance(turn, ConfirmActionTurn):
                raise UnexpectedTurn(f"a {turn.act} turn proposes nothing to agree to")
            self._desk.record_consent(call.call_id, turn.value.action, turn.value.target)
        replies.pop(0)
        self.turns.append((call.call_id, turn))
        if isinstance(turn, CloseTurn):
            self._desk.end_call(call.call_id)
        return reply.events

    def has_spoken(self, context: CallContext) -> bool:
        return context.call_id in self._late

    def _call(self, call_id: CallId) -> CallInfo:
        call = self._desk.calls.get(call_id)
        if call is None:
            raise NotFound
        return call


class FakeCallQueue:
    def __init__(self, desk: FakeDesk) -> None:
        self._desk = desk

    async def calls(self, context: RequestContext) -> tuple[CallInfo, ...]:
        self._desk.seen(context)
        return self._desk.world.calls

    async def status(self, context: CallContext) -> CallStatus:
        self._desk.seen(context)
        call = self._desk.calls.get(context.call_id)
        if call is None:
            raise NotFound
        state = self._desk.state(call.call_id)
        return CallStatus(
            call_id=call.call_id,
            started_at=call.started_at,
            channel=call.channel,
            started=state.started,
            ended=state.ended,
            verified_employee_id=state.verified,
        )
