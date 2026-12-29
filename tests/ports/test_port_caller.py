import pytest
from support.harness import Harness, context
from support.world import ANA

from deskagent.contracts import (
    ArticleId,
    CloseTurn,
    EmployeeId,
    HangupEvent,
    HoldTurn,
    InformTurn,
    InstructTurn,
    Session,
    SpeechEvent,
)
from deskagent.ports import CallNotActive, InvalidRequest, NotFound

INFORM = InformTurn(say="I will note that.")


async def test_start_returns_the_callers_first_words(harness: Harness) -> None:
    started = await harness.ports.caller.start(context("CALL-PUSH"))

    assert [type(event) for event in started.events] == [SpeechEvent]


async def test_start_of_an_app_call_names_the_signed_in_employee(harness: Harness) -> None:
    started = await harness.ports.caller.start(context("CALL-APP"))

    assert started.session == Session(employee_id=EmployeeId(ANA), verified=True)


async def test_start_of_a_phone_call_has_no_session(harness: Harness) -> None:
    started = await harness.ports.caller.start(context("CALL-PUSH"))

    assert started.session is None


async def test_start_of_an_unknown_call_raises_not_found(harness: Harness) -> None:
    with pytest.raises(NotFound):
        await harness.ports.caller.start(context("CALL-NONE"))


@pytest.mark.parametrize("turn", [INFORM, HoldTurn(say="One moment please.")])
async def test_turn_returns_what_the_caller_does_next(
    harness: Harness, turn: InformTurn | HoldTurn
) -> None:
    ctx = await harness.start("CALL-PUSH")
    harness.will_answer("CALL-PUSH")

    events = await harness.ports.caller.turn(ctx, turn)

    assert [type(event) for event in events] == [SpeechEvent]


async def test_turn_before_the_call_starts_is_refused(harness: Harness) -> None:
    with pytest.raises(CallNotActive):
        await harness.ports.caller.turn(context("CALL-PUSH"), INFORM)


async def test_instruction_from_an_unknown_article_is_refused(harness: Harness) -> None:
    ctx = await harness.start("CALL-PUSH")
    turn = InstructTurn(say="Sign out and back in.", article_id=ArticleId("KB-9"), step=1)

    with pytest.raises(InvalidRequest):
        await harness.ports.caller.turn(ctx, turn)


async def test_instruction_from_a_known_article_is_answered(harness: Harness) -> None:
    ctx = await harness.start("CALL-PUSH")
    harness.will_answer("CALL-PUSH")
    turn = InstructTurn(say="Sign out and back in.", article_id=ArticleId("KB-1"), step=1)

    events = await harness.ports.caller.turn(ctx, turn)

    assert [type(event) for event in events] == [SpeechEvent]


async def test_closing_turn_ends_with_the_caller_hanging_up(harness: Harness) -> None:
    ctx = await harness.start("CALL-PUSH")
    harness.will_hang_up("CALL-PUSH")

    events = await harness.ports.caller.turn(ctx, CloseTurn(say="Goodbye."))

    assert events == (HangupEvent(),)


async def test_turn_after_the_call_is_closed_is_refused(harness: Harness) -> None:
    ctx = await harness.start("CALL-PUSH")
    harness.will_hang_up("CALL-PUSH")
    await harness.ports.caller.turn(ctx, CloseTurn(say="Goodbye."))

    with pytest.raises(CallNotActive):
        await harness.ports.caller.turn(ctx, INFORM)


async def test_a_caller_with_nothing_more_to_say_has_not_spoken(harness: Harness) -> None:
    ctx = await harness.start("CALL-PUSH")
    harness.will_answer("CALL-PUSH")
    await harness.ports.caller.turn(ctx, INFORM)

    assert harness.ports.caller.has_spoken(ctx) is False
