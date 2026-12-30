"""Conversation tells the caller how each need ended, and closes the call (VOI-14)."""

import pytest
from support.talking import FACTS, Talk

from deskagent.contracts import (
    CallEnding,
    CloseTurn,
    HangupEvent,
    NeedEnding,
    Outcome,
    TicketStatus,
)

GOODBYE = "Thank you for calling. Goodbye."


def ending(outcome: Outcome, **more: object) -> NeedEnding:
    return NeedEnding.model_validate({"outcome": outcome, **more})


async def test_call_is_closed_with_a_goodbye() -> None:
    talk = Talk("bye")

    await talk.finish(ending(Outcome.STATUS_ONLY))

    assert talk.turns == [CloseTurn(say=f"I have not changed anything. {GOODBYE}")]


INC, TICKET = {"reference": "INC-100"}, {"reference": "IT-1001"}
# DESK-AUTH-2026 section 3: say how to reach the queue. DESK-SECURITY-2026 section 2: recovery is
# finished through the app too.
PASSED_ON = (
    "I have passed this to a person, who will follow up with you. "
    "You can also carry on in the employee support app."
)
# DESK-AUTH-2026 section 6. It does not say whether there is such a ticket.
REFUSED = (
    "I can only discuss a ticket with the person who raised it or their delegate. "
    "They can check it in the employee support app. "
    "I have passed this to a person to follow up."
)


@pytest.mark.parametrize(
    ("need", "words"),
    [
        (ending(Outcome.RESOLVED_SELF_HELP), "I am glad it works now."),
        (ending(Outcome.LINK_INCIDENT, **INC), "Your report is on incident INC-100."),
        (ending(Outcome.OPEN_INCIDENT, **INC), "I have reported this as incident INC-100."),
        (ending(Outcome.NEW_REQUEST, **TICKET), "Your request is ticket IT-1001."),
        (ending(Outcome.UPDATE_EXISTING, **TICKET), "Your note is on ticket IT-1001."),
        (ending(Outcome.ROUTE_SPECIALIST, **TICKET), "Your ticket is IT-1001."),
        (ending(Outcome.STATUS_ONLY), "I have not changed anything."),
        (ending(Outcome.SECURE_HANDOFF, handed_off=True), PASSED_ON),
        (ending(Outcome.SECURE_HANDOFF, handed_off=True, ticket_refused=True), REFUSED),
        (
            ending(Outcome.SECURITY_ESCALATION, handed_off=True),
            "I have passed this to the security team, who will contact you.",
        ),
    ],
)
async def test_caller_is_told_how_a_need_ended(need: NeedEnding, words: str) -> None:
    talk = Talk("bye")

    await talk.finish(need)

    assert talk.said == [f"{words} {GOODBYE}"]


STATUS = {"ticket_ref": "IT-1001", "state": "closed", "owner": "GRP-ACCESS"}


@pytest.mark.parametrize(
    ("need", "words"),
    [
        (
            ending(Outcome.SECURE_HANDOFF),
            "I could not pass this on. Please carry on in the employee support app.",
        ),
        (
            ending(Outcome.SECURE_HANDOFF, ticket_refused=True),
            "I could not pass this on. Please carry on in the employee support app.",
        ),
        (
            ending(Outcome.STATUS_ONLY, ticket_status=STATUS),
            "Ticket IT-1001 is closed. Project Workspace Access looked after it.",
        ),
        (
            ending(Outcome.NEW_REQUEST, **TICKET, next_owner="GRP-ACCESS"),
            "Your request is ticket IT-1001. The next step is with Project Workspace Access.",
        ),
        (
            ending(Outcome.NEW_REQUEST, **TICKET, handed_off=True),
            f"Your request is ticket IT-1001. {PASSED_ON}",
        ),
    ],
    ids=[
        "not passed on",
        "refused and not passed on",
        "status",
        "owner",
        "written and then changed",
    ],
)
async def test_ending_promises_only_what_was_done_and_says_who_is_next(
    need: NeedEnding, words: str
) -> None:
    talk = Talk("bye")

    await talk.finish(need)

    assert talk.said == [f"{words} {GOODBYE}"]


def status_ending(state: str) -> NeedEnding:
    """As a real status follow-up ends: the ticket is the need's reference."""
    status = {**STATUS, "state": state}
    values = {**TICKET, "next_owner": "GRP-ACCESS", "ticket_status": status}
    return ending(Outcome.STATUS_ONLY, **values)


# DESK-RECORDS-2026 section 1: tell the caller the ticket's state and who owns the next step.
@pytest.mark.parametrize(
    ("state", "words"),
    [
        ("fulfilled", "Ticket IT-1001 is done. Project Workspace Access completed it."),
        ("closed", "Ticket IT-1001 is closed. Project Workspace Access looked after it."),
        (
            "rejected",
            "Ticket IT-1001 was not approved. Project Workspace Access can tell you more.",
        ),
        ("a_new_one", "Ticket IT-1001 is with Project Workspace Access."),
    ],
)
async def test_ending_of_a_ticket_not_yet_told_about_says_its_status(
    state: str, words: str
) -> None:
    talk = Talk("bye")

    await talk.finish(status_ending(state))

    assert talk.said == [f"{words} {GOODBYE}"]


async def test_ending_after_the_status_was_told_does_not_say_it_again() -> None:
    talk = Talk("alright thanks", "no", "bye")
    status = TicketStatus.model_validate({**STATUS, "state": "pending_owner"})
    await talk.agree(status=status)
    needs = (status_ending("pending_owner"),)

    # Not talk.finish: agreeing has already started the call and read the ticket.
    await talk.agent.finish(CallEnding(needs=needs), FACTS)

    assert talk.said[-1] == (
        f"I have not changed anything. The next step is with Project Workspace Access. {GOODBYE}"
    )


async def test_ending_of_a_handed_off_need_says_nothing_of_the_ticket_state() -> None:
    talk = Talk("bye")

    status = {**STATUS, "state": "closed"}

    await talk.finish(ending(Outcome.SECURE_HANDOFF, handed_off=True, ticket_status=status))

    assert talk.said == [f"{PASSED_ON} {GOODBYE}"]


async def test_two_needs_that_ended_alike_are_told_once() -> None:
    talk = Talk("bye")
    passed_on = ending(Outcome.SECURE_HANDOFF, handed_off=True)

    await talk.finish(passed_on, passed_on)

    assert talk.said == [f"{PASSED_ON} {GOODBYE}"]


THREE = (
    ending(Outcome.NEW_REQUEST, **TICKET, next_owner="GRP-ACCESS"),
    ending(Outcome.LINK_INCIDENT, **INC, next_owner="GRP-PLATFORM"),
    ending(Outcome.SECURE_HANDOFF, handed_off=True),
)


async def test_several_needs_are_told_in_as_few_turns_as_fit() -> None:
    """Only a few turns are kept back to finish a call."""
    talk = Talk("ok", "bye")

    await talk.finish(*THREE)

    assert talk.said == [
        "Your request is ticket IT-1001. The next step is with Project Workspace Access. "
        "Your report is on incident INC-100. The next step is with Storage Platform.",
        f"{PASSED_ON} {GOODBYE}",
    ]


async def test_caller_who_hangs_up_is_not_told_anything_more() -> None:
    talk = Talk(HangupEvent())

    await talk.finish(*THREE)

    assert len(talk.turns) == 1
