"""A model reads the replies that no rule can (VOI-34).

The replies here are our own. Never use the wording held back from the build set.
"""

import pytest
from support.call_agents import detail, the_facts
from support.gateway import speech
from support.reply_model import ReplyModel
from support.talking import Talk

from deskagent.contracts import DetailStatus, GoalEnd, Slot, SpeechEvent
from deskagent.domain.conversation.reply_question import ReplyMeaning

UNKNOWN = "you have my vote"  # no rule reads it, and "my" keeps the rule-only path out
HEARD_LARCH = the_facts({"resource": detail("RES-1", "heard")})


def agreeing() -> ReplyModel:
    return ReplyModel(ReplyMeaning.AGREES)


def refusing() -> ReplyModel:
    return ReplyModel(ReplyMeaning.REFUSES)


async def test_detail_agreed_to_in_unknown_words_at_the_second_read_back_is_confirmed() -> None:
    result = await Talk(UNKNOWN, UNKNOWN, llm=agreeing()).get(Slot.RESOURCE, HEARD_LARCH)

    assert (result.end, result.facts.needs[0].resource.status) == (
        GoalEnd.REACHED,
        DetailStatus.CONFIRMED,
    )


async def test_model_is_not_asked_about_the_first_reply_to_a_read_back() -> None:
    model = agreeing()

    await Talk(UNKNOWN, "yes", llm=model).get(Slot.RESOURCE, HEARD_LARCH)

    assert model.asked == []


async def test_model_is_given_the_question_and_what_was_heard() -> None:
    talk_model = agreeing()
    talk = Talk(UNKNOWN, UNKNOWN, llm=talk_model)

    await talk.get(Slot.RESOURCE, HEARD_LARCH)

    asked = talk_model.asked[0]
    assert (asked.question, [guess.text for guess in asked.said[0]]) == (talk.said[1], [UNKNOWN])


async def test_no_in_unknown_words_at_the_second_read_back_drops_the_value() -> None:
    talk = Talk(UNKNOWN, UNKNOWN, llm=refusing())

    result = await talk.get(Slot.RESOURCE, HEARD_LARCH, tries=2)

    assert (result.end, result.facts.needs[0].resource) == (GoalEnd.GAVE_UP, None)


async def test_reply_the_model_cannot_read_either_confirms_nothing() -> None:
    model = ReplyModel(ReplyMeaning.NEITHER)

    result = await Talk(UNKNOWN, UNKNOWN, llm=model).get(Slot.RESOURCE, HEARD_LARCH, tries=2)

    assert result.facts.needs[0].resource.status is DetailStatus.HEARD


async def test_model_never_confirms_an_employee_number() -> None:
    heard = the_facts({}, employee_number=detail("E10002", "heard"))
    talk = Talk(UNKNOWN, UNKNOWN, llm=agreeing())

    result = await talk.get(Slot.EMPLOYEE_ID, heard, tries=2)

    assert result.facts.employee_number.status is DetailStatus.HEARD


BLOCKED = {
    "over_the_question": speech(UNKNOWN, barge_in=True),
    "another_guess_is_a_no": speech(UNKNOWN, "no"),
    "doubt": speech(f"maybe {UNKNOWN}"),
    "a_number": speech(f"{UNKNOWN} twice over three"),
    "a_word_of_a_workspace": speech(f"{UNKNOWN} juniper"),
    "a_word_of_a_building": speech(f"{UNKNOWN} tower"),
    "a_word_of_a_site": speech(f"{UNKNOWN} harbor"),
    "a_word_of_a_person": speech(f"{UNKNOWN} okoro"),
    "a_word_of_an_access_level": speech(f"{UNKNOWN} contributor"),
}


@pytest.mark.parametrize("second", BLOCKED.values(), ids=BLOCKED.keys())
async def test_model_yes_is_not_taken_when_code_sees_a_reason_against_it(
    second: SpeechEvent,
) -> None:
    talk = Talk(UNKNOWN, second, llm=agreeing())

    result = await talk.get(Slot.RESOURCE, HEARD_LARCH, tries=2)

    assert result.end is GoalEnd.GAVE_UP


@pytest.mark.parametrize("word", ["towel", "harbour", "okora"])
async def test_word_that_is_only_close_to_a_name_does_not_stop_a_model_yes(word: str) -> None:
    """A catalog has a near name for many ordinary words."""
    talk = Talk(UNKNOWN, f"{UNKNOWN} {word}", llm=agreeing())

    result = await talk.get(Slot.RESOURCE, HEARD_LARCH, tries=2)

    assert result.end is GoalEnd.REACHED


async def test_reply_with_something_withheld_is_never_sent_to_the_model() -> None:
    model = agreeing()
    talk = Talk(UNKNOWN, "you have my [withheld] vote", llm=model)

    await talk.get(Slot.RESOURCE, HEARD_LARCH, tries=2)

    assert model.asked == []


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
