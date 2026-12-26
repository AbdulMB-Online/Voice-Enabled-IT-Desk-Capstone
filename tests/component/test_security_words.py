"""A compromise the caller mentions while being asked something else (VOI-16).

DESK-SECURITY-2026 section 1: transfer the case at once.
"""

import pytest
from support.call_agents import detail, the_facts
from support.gateway import NOTE, speech
from support.talking import Talk

from deskagent.adapters.fake import CallerReply
from deskagent.contracts import GoalEnd, NoInputEvent, Slot, SpeechEvent, TicketStatus

HEARD_LARCH = the_facts({"resource": detail("RES-1", "heard")})
SHARED = "wait i gave my password to someone who called"


@pytest.mark.parametrize("event", [speech(SHARED), speech(SHARED, barge_in=True)])
async def test_compromise_said_instead_of_an_answer_stops_the_questions(event: SpeechEvent) -> None:
    talk = Talk(event)

    result = await talk.get(Slot.RESOURCE, HEARD_LARCH)

    assert (result.end, len(talk.turns)) == (GoalEnd.SECURITY_CONCERN, 1)


async def test_words_of_a_compromise_are_kept_as_a_need_for_triage() -> None:
    """Triage finds them there, and can cite the policy."""
    result = await Talk(SHARED).get(Slot.RESOURCE, HEARD_LARCH)

    assert (result.facts.needs[-1].statement, result.facts.revision) == (SHARED, 2)


async def test_words_of_a_compromise_at_a_write_question_are_kept_too() -> None:
    result = await Talk(SHARED).agree()

    assert (result.end, result.facts.needs[-1].statement, result.facts.revision) == (
        GoalEnd.SECURITY_CONCERN,
        SHARED,
        2,
    )


async def test_compromise_said_over_the_ticket_status_stops_before_the_question() -> None:
    told = TicketStatus(ticket_ref=NOTE.ticket_ref, state="closed", owner="GRP-ACCESS")
    talk = Talk(speech(SHARED, barge_in=True), "yes")

    result = await talk.agree(status=told)

    assert (result.end, len(talk.turns)) == (GoalEnd.SECURITY_CONCERN, 1)


async def test_compromise_said_in_reply_to_the_offer_of_the_app_is_not_lost() -> None:
    result = await Talk(NoInputEvent(), NoInputEvent(), SHARED, "yes").get(Slot.RESOURCE)

    assert result.end is GoalEnd.SECURITY_CONCERN


async def test_compromise_in_a_less_likely_guess_counts() -> None:
    """A false alarm costs less than a missed one."""
    result = await Talk(speech("wait i have a password", SHARED)).get(Slot.RESOURCE)

    assert (result.end, result.facts.needs[-1].statement) == (GoalEnd.SECURITY_CONCERN, SHARED)


@pytest.mark.parametrize("said", ["i forgot my password", "yes and i know my password"])
async def test_password_that_nobody_was_given_is_not_a_compromise(said: str) -> None:
    result = await Talk(said).get(Slot.RESOURCE, tries=1)

    assert result.end is GoalEnd.GAVE_UP


async def test_compromise_said_in_two_parts_of_one_reply_is_kept_whole() -> None:
    talk = Talk()
    parts = (speech("wait i gave someone"), speech("my password over the phone"))
    talk.world.caller.answers(talk.world.call_id, CallerReply(events=parts))

    result = await talk.get(Slot.RESOURCE)

    assert (result.end, result.facts.needs[-1].statement) == (
        GoalEnd.SECURITY_CONCERN,
        "wait i gave someone my password over the phone",
    )


async def test_question_about_what_to_give_does_not_end_the_call() -> None:
    result = await Talk("do i give you my pin", "larch field", "yes").get(Slot.RESOURCE)

    assert result.end is GoalEnd.REACHED
