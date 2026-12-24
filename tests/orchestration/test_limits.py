import pytest
from support.limits import limits

from deskagent.contracts import (
    CloseTurn,
    HangupEvent,
    HeardReply,
    InformTurn,
)
from deskagent.orchestration.limits import CallBudget, CallLimitReached, LimitedLine
from deskagent.ports import CallNotActive, PortError

HELLO, BYE = InformTurn(say="Hello."), CloseTurn(say="Goodbye.")


class Line:
    def __init__(self, reply: HeardReply | Exception | None = None) -> None:
        self.reply = reply or HeardReply(turn=1, events=())
        self.said = 0

    async def say(self, turn: object, **_: object) -> HeardReply:
        self.said += 1
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


async def test_line_past_the_turn_limit_says_nothing_more() -> None:
    inner = Line()
    line = LimitedLine(inner, CallBudget(limits(turns=1)))
    await line.say(HELLO)

    with pytest.raises(CallLimitReached):
        await line.say(HELLO)

    assert inner.said == 1


async def test_line_after_the_turn_limit_still_has_room_to_finish() -> None:
    budget = CallBudget(limits(turns=1, turns_to_finish=1))
    line = LimitedLine(Line(), budget)
    await line.say(HELLO)
    budget.leave_room_to_finish()

    assert (await line.say(BYE)).turn == 1


def test_limit_is_not_a_port_error_an_agent_would_handle() -> None:
    assert not issubclass(CallLimitReached, PortError)


def test_budget_past_the_step_limit_stops_the_call() -> None:
    budget = CallBudget(limits(steps=1))
    budget.step()

    with pytest.raises(CallLimitReached):
        budget.step()


def test_budget_the_same_question_too_often_stops_the_call() -> None:
    budget = CallBudget(limits(rounds_without_progress=2))
    budget.asked("same")
    budget.asked("same")

    with pytest.raises(CallLimitReached):
        budget.asked("same")


def test_budget_different_questions_are_progress() -> None:
    budget = CallBudget(limits(rounds_without_progress=1))
    budget.asked("first")

    budget.asked("second")


async def test_line_a_close_ends_the_call() -> None:
    line = LimitedLine(Line(), CallBudget(limits()))

    await line.say(BYE)

    assert line.ended


async def test_line_a_hang_up_ends_the_call() -> None:
    line = LimitedLine(Line(HeardReply(turn=1, events=(HangupEvent(),))), CallBudget(limits()))

    await line.say(HELLO)

    assert line.ended


async def test_line_a_call_the_service_ended_is_known_to_be_over() -> None:
    line = LimitedLine(Line(CallNotActive()), CallBudget(limits()))

    with pytest.raises(CallNotActive):
        await line.say(HELLO)

    assert line.ended
