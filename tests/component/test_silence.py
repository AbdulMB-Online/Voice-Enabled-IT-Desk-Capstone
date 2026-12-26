"""What the desk does when the caller says nothing (VOI-16, DESK-VOICE-2026 section 5)."""

import pytest
from pydantic import SecretStr
from support.call_agents import detail, the_facts
from support.gateway import NOTE, speech
from support.talking import Talk

from deskagent.contracts import GoalEnd, KeypadEvent, NoInputEvent, Slot, TicketStatus

SILENCE = NoInputEvent()
HEARD_LARCH = the_facts({"resource": detail("RES-1", "heard")})


async def test_question_is_repeated_in_the_same_words_after_one_silence() -> None:
    talk = Talk(SILENCE, "yes")

    await talk.get(Slot.RESOURCE, HEARD_LARCH)

    assert talk.said == ["I have the Larch Field workspace. Is that right?"] * 2


OFFER = "I cannot hear you. Would you like to use the employee support app instead?"


async def test_app_is_offered_after_two_silences_in_a_row() -> None:
    talk = Talk(SILENCE, SILENCE, SILENCE)

    result = await talk.get(Slot.RESOURCE)

    assert (talk.said[2:], result.end) == ([OFFER], GoalEnd.SILENT)


async def test_caller_who_comes_back_after_the_offer_is_asked_the_question_again() -> None:
    talk = Talk(SILENCE, SILENCE, "no im still here", "yes")

    result = await talk.get(Slot.RESOURCE, HEARD_LARCH)

    assert (talk.said[3], result.end) == (talk.said[0], GoalEnd.REACHED)


async def test_caller_who_takes_up_the_app_is_not_asked_again() -> None:
    talk = Talk(SILENCE, SILENCE, "yes please")

    result = await talk.get(Slot.RESOURCE)

    assert (result.end, len(talk.turns)) == (GoalEnd.SILENT, 3)


async def test_app_is_offered_only_once_for_a_question() -> None:
    talk = Talk(SILENCE, SILENCE, "hello", SILENCE)

    result = await talk.get(Slot.RESOURCE)

    assert (result.end, talk.said.count(OFFER)) == (GoalEnd.SILENT, 1)


async def test_silence_does_not_use_up_a_try() -> None:
    result = await Talk(SILENCE, "larch field", SILENCE, "yes").get(Slot.RESOURCE, tries=1)

    assert result.end is GoalEnd.REACHED


async def test_blank_speech_is_silence() -> None:
    talk = Talk("", "yes")

    await talk.get(Slot.RESOURCE, HEARD_LARCH)

    assert talk.said[1] == talk.said[0]


async def test_silence_at_a_write_question_repeats_it_and_writes_nothing() -> None:
    talk = Talk(SILENCE, SILENCE, SILENCE)

    result = await talk.agree()

    assert (talk.said[1], result.end, result.confirmation) == (
        talk.said[0],
        GoalEnd.SILENT,
        None,
    )


async def test_yes_to_the_repeated_write_question_carries_the_turn_it_answered() -> None:
    result = await Talk(SILENCE, "yes").agree()

    assert result.confirmation and result.confirmation.turn == 2


async def test_silence_after_which_one_repeats_that_question() -> None:
    talk = Talk("no that's the wrong ticket", SILENCE, "never mind")

    await talk.agree()

    assert talk.said[2] == talk.said[1]


async def test_silence_after_a_ticket_status_is_no_answer_to_repeat_for() -> None:
    """It is told, not asked."""
    status = TicketStatus(ticket_ref=NOTE.ticket_ref, state="closed", owner="GRP-ACCESS")
    talk = Talk(SILENCE, "yes")

    await talk.agree(status=status)

    assert [turn.act for turn in talk.turns] == ["inform", "confirm"]


async def test_interruption_that_nobody_can_read_is_asked_again_and_not_kept() -> None:
    """Without a model, "just carry on" cannot be told from a new problem."""
    talk = Talk(speech("one more thing the lift is stuck", barge_in=True), "yes")

    result = await talk.agree()

    assert (result.end, len(talk.turns), len(result.facts.needs)) == (GoalEnd.REACHED, 2, 1)


async def test_number_keyed_in_while_the_app_is_offered_is_the_answer() -> None:
    keyed = KeypadEvent(slot=Slot.TICKET_REF, digits=SecretStr("1001"))
    talk = Talk(SILENCE, SILENCE, keyed)

    result = await talk.get(Slot.TICKET_REF)

    assert (result.end, len(talk.turns)) == (GoalEnd.REACHED, 3)


async def test_answer_spoken_over_the_offer_of_the_app_is_not_asked_for_again() -> None:
    talk = Talk(SILENCE, SILENCE, "it's larch field", "yes")

    result = await talk.get(Slot.RESOURCE)

    assert (talk.said[3], result.end) == (
        "I have the Larch Field workspace. Is that right?",
        GoalEnd.REACHED,
    )


@pytest.mark.parametrize("slot", [Slot.SYMPTOM, Slot.WORKED_BEFORE])
async def test_words_said_to_the_offer_are_no_answer_that_nobody_would_read_back(
    slot: Slot,
) -> None:
    """ "No, it's still me" is about the app, not about what is wrong or whether it worked."""
    talk = Talk(SILENCE, SILENCE, "no it is still me", "it freezes, it worked yesterday")

    await talk.get(slot)

    assert talk.said[3:] == [talk.said[0]]


async def test_workspace_named_to_the_offer_after_which_one_is_the_answer() -> None:
    talk = Talk("no that's the wrong ticket", SILENCE, SILENCE, "it's larch field")

    result = await talk.agree()

    assert (result.end, len(talk.turns)) == (GoalEnd.CHANGED, 4)


@pytest.mark.parametrize(
    "said", ["yes carry on", "yes i would like to carry on", "yes i can hear you", "yes i hear you"]
)
async def test_yes_that_only_says_the_caller_is_back_does_not_take_the_app(said: str) -> None:
    talk = Talk(SILENCE, SILENCE, said, "yes")

    result = await talk.agree()

    assert result.end is GoalEnd.REACHED


async def test_no_to_the_offer_is_not_taken_for_having_no_deadline() -> None:
    talk = Talk(SILENCE, SILENCE, "no", "no deadline")

    await talk.get(Slot.DEADLINE)

    assert talk.said[3:] == [talk.said[0]]
