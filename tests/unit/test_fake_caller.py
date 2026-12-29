import pytest
from pydantic import SecretStr

from deskagent.adapters.fake import (
    CallerReply,
    FakeCaller,
    FakeDesk,
    FakeWorld,
    UnexpectedTurn,
)
from deskagent.contracts import (
    Agent,
    CallContext,
    CallId,
    CallInfo,
    CloseTurn,
    HangupEvent,
    HoldTurn,
    Hypothesis,
    InformTurn,
    NoInputEvent,
    SpeechEvent,
)
from deskagent.ports import PortError

CALL = CallId("CALL-1")
CTX = CallContext(call_id=CALL, client=Agent.CONVERSATION)
INFORM = InformTurn(say="I will note that.")
SILENCE = CallerReply(events=(NoInputEvent(),))


async def started_caller(*replies: CallerReply) -> FakeCaller:
    world = FakeWorld(
        calls=(CallInfo(call_id=CALL, started_at="2026-09-03T13:04", channel="phone"),)
    )
    caller = FakeCaller(FakeDesk(world))
    caller.answers(CALL, *replies)
    await caller.start(CTX)
    return caller


async def test_fake_caller_turn_nobody_listed_fails() -> None:
    caller = await started_caller()

    with pytest.raises(UnexpectedTurn):
        await caller.turn(CTX, INFORM)


async def test_fake_caller_turn_that_differs_from_the_expected_one_fails() -> None:
    caller = await started_caller(CallerReply(events=(NoInputEvent(),), expect=INFORM))

    with pytest.raises(UnexpectedTurn):
        await caller.turn(CTX, HoldTurn(say="One moment please."))


async def test_fake_caller_answers_the_expected_turn() -> None:
    caller = await started_caller(CallerReply(events=(NoInputEvent(),), expect=INFORM))

    assert await caller.turn(CTX, INFORM) == (NoInputEvent(),)


async def test_fake_caller_cannot_agree_to_a_turn_that_proposes_nothing() -> None:
    caller = await started_caller(CallerReply(events=(NoInputEvent(),), agrees=True))

    with pytest.raises(UnexpectedTurn):
        await caller.turn(CTX, INFORM)


async def test_fake_caller_records_the_turns_taken() -> None:
    caller = await started_caller(SILENCE)

    await caller.turn(CTX, INFORM)

    assert caller.turns == [(CALL, INFORM)]


async def test_fake_caller_lists_replies_that_were_never_used() -> None:
    caller = await started_caller(SILENCE)

    assert caller.unused(CALL) == [SILENCE]


def test_fake_caller_mismatch_is_not_an_error_an_agent_would_recover_from() -> None:
    assert not issubclass(UnexpectedTurn, PortError)


LATE = SpeechEvent(barge_in=True, nbest=(Hypothesis(text=SecretStr("wait"), confidence=0.9),))


async def test_fake_caller_who_speaks_late_has_spoken() -> None:
    caller = await started_caller()

    caller.speaks_late(CALL, LATE)

    assert caller.has_spoken(CTX) is True


async def test_fake_caller_late_speech_answers_the_next_turn() -> None:
    caller = await started_caller(SILENCE)
    caller.speaks_late(CALL, LATE)

    assert await caller.turn(CTX, INFORM) == (LATE,)


async def test_fake_caller_late_speech_is_delivered_once() -> None:
    caller = await started_caller(SILENCE)
    caller.speaks_late(CALL, LATE)
    await caller.turn(CTX, INFORM)

    assert caller.has_spoken(CTX) is False


async def test_fake_caller_closing_turn_is_not_held_up_by_late_speech() -> None:
    caller = await started_caller(CallerReply(events=(HangupEvent(),)))
    caller.speaks_late(CALL, LATE)

    assert await caller.turn(CTX, CloseTurn(say="Goodbye.")) == (HangupEvent(),)
