"""A model looks for a no in a reply to a write question that no rule can read (VOI-34).

The replies here are our own. Never use the wording held back from the build set.
"""

from collections.abc import Callable

import pytest
from support.call_agents import detail, the_facts
from support.reply_model import ReplyModel
from support.talking import Talk

from deskagent.contracts import GoalEnd, Slot
from deskagent.domain.conversation.reply_question import ReplyMeaning

UNKNOWN = "you have my vote"  # no rule reads it
HEARD_LARCH = the_facts({"resource": detail("RES-1", "heard")})


def agreeing() -> ReplyModel:
    return ReplyModel(ReplyMeaning.AGREES)


def refusing() -> ReplyModel:
    return ReplyModel(ReplyMeaning.REFUSES)


@pytest.mark.parametrize("model", [agreeing, refusing], ids=["agreeing", "refusing"])
async def test_model_is_never_asked_about_a_read_back(model: Callable[[], ReplyModel]) -> None:
    """The rules settle those, and a model could confirm a detail that is wrong."""
    asked = model()

    await Talk(UNKNOWN, UNKNOWN, llm=asked).get(Slot.RESOURCE, HEARD_LARCH, tries=2)

    assert asked.asked == []


async def test_no_to_a_write_in_unknown_words_on_the_second_ask_is_declined() -> None:
    result = await Talk(UNKNOWN, UNKNOWN, llm=refusing()).agree()

    assert (result.end, result.confirmation.agreed) == (GoalEnd.DECLINED, False)


async def test_model_never_gives_the_yes_to_a_write() -> None:
    result = await Talk(UNKNOWN, UNKNOWN, llm=agreeing()).agree()

    assert (result.end, result.confirmation) == (GoalEnd.GAVE_UP, None)


async def test_model_is_not_asked_about_the_first_reply_to_a_write() -> None:
    model = refusing()

    await Talk(UNKNOWN, "yes please", llm=model).agree()

    assert model.asked == []


async def test_model_is_not_asked_about_a_correction_on_the_second_ask() -> None:
    """A changed detail goes back to Triage. A model's no would drop the write instead."""
    model = refusing()

    result = await Talk(UNKNOWN, "make it juniper lane", llm=model).agree()

    assert (result.end, model.asked) == (GoalEnd.CHANGED, [])


async def test_model_is_given_the_question_and_what_was_heard() -> None:
    model = refusing()
    talk = Talk(UNKNOWN, UNKNOWN, llm=model)

    await talk.agree()

    asked = model.asked[0]
    assert (asked.question, [guess.text for guess in asked.said[0]]) == (talk.said[1], [UNKNOWN])


async def test_reply_with_something_withheld_is_never_sent_to_the_model() -> None:
    model = refusing()

    await Talk(UNKNOWN, "you have my [withheld] vote", llm=model).agree()

    assert model.asked == []


async def test_reply_the_model_cannot_read_either_is_not_recorded_as_a_no() -> None:
    model = ReplyModel(ReplyMeaning.NEITHER)

    result = await Talk(UNKNOWN, UNKNOWN, llm=model).agree()

    assert (result.end, result.confirmation) == (GoalEnd.GAVE_UP, None)
