"""Conversation reads a write back and gets a clear yes or no to it (VOI-14)."""

import pytest
from pydantic import SecretStr
from support.call_agents import detail, the_facts
from support.gateway import NOTE, speech
from support.talking import Talk
from support.world import ANA, CLEO

from deskagent.adapters.fake import ScriptedLLM
from deskagent.agents.caller_reading import PROMPT, CallerWords, NeedWords
from deskagent.contracts import (
    ActionTarget,
    AttemptResult,
    ConfirmableWrite,
    ConfirmAction,
    ConfirmActionTurn,
    Confirmation,
    Detail,
    DetailStatus,
    GoalEnd,
    GoalResult,
    HangupEvent,
    IncidentAction,
    KeypadEvent,
    ModelRole,
    NoInputEvent,
    ReportAction,
    Slot,
    SpeechEvent,
    TicketAction,
    TicketStatus,
)


def answer(agreed: bool, turn: int = 1) -> Confirmation:
    return Confirmation(
        action_fingerprint=NOTE.fingerprint, facts_revision=1, agreed=agreed, turn=turn
    )


async def test_yes_to_a_write_is_the_callers_confirmation() -> None:
    result = await Talk("yes go ahead").agree()

    assert (result.end, result.confirmation) == (GoalEnd.REACHED, answer(agreed=True))


async def test_write_is_read_back_with_its_action_and_target() -> None:
    talk = Talk("yes go ahead")

    await talk.agree()

    assert talk.turns == [
        ConfirmActionTurn(
            say="I can add a note to ticket IT-1001. Shall I do that?",
            value=ActionTarget(action=ConfirmAction.ADD_NOTE, target="IT-1001"),
        )
    ]


@pytest.mark.parametrize("event", ["no leave it", speech("no", barge_in=True)])
async def test_no_to_a_write_is_a_refusal_even_over_the_question(event: str | SpeechEvent) -> None:
    result = await Talk(event).agree()

    assert (result.end, result.confirmation) == (GoalEnd.DECLINED, answer(agreed=False))


UNCLEAR = ["okay", "whatever you think", speech("yes", barge_in=True), speech("yes", "no")]


@pytest.mark.parametrize("event", UNCLEAR)
async def test_unclear_answer_to_a_write_is_asked_once_more(event: str | SpeechEvent) -> None:
    talk = Talk(event, "yes please")

    result = await talk.agree()

    assert (result.confirmation, talk.said[-1]) == (
        answer(agreed=True, turn=2),
        "Please say yes or no. I can add a note to ticket IT-1001. Shall I do that?",
    )


async def test_second_unclear_answer_goes_to_a_person_and_is_not_a_no() -> None:
    result = await Talk("okay", "whatever you think").agree()

    assert (result.end, result.confirmation) == (GoalEnd.GAVE_UP, None)


async def test_yes_with_something_the_guard_would_not_accept_is_asked_again() -> None:
    """The guard takes a yes only when speech is all there was."""
    talk = Talk()
    talk.world.answers(speech("yes"), NoInputEvent())
    talk.world.answers(speech("yes"))

    result = await talk.agree()

    assert result.confirmation == answer(agreed=True, turn=2)


REQUEST = TicketAction.model_validate(
    {
        "type": "request",
        "requester_id": ANA,
        "subject_id": "RES-1",
        "assignee_group": "GRP-ACCESS",
        "access_level": "read-only",
        "approver_id": CLEO,
    }
)
FAULT = TicketAction.model_validate(
    {
        "type": "incident",
        "requester_id": ANA,
        "subject_id": "SVC-1",
        "assignee_group": "GRP-PLATFORM",
    }
)
OUTAGE = IncidentAction.model_validate(
    {"service_id": "SVC-1", "site_id": "SITE-1", "affected_count": 3}
)
REPORT = ReportAction.model_validate({"incident_ref": "INC-100", "affected_count": 3})
DEADLINE = {"deadline": detail("16:30")}


def by(action: TicketAction, **changes: object) -> TicketAction:
    return TicketAction.model_validate({**action.model_dump(), **changes})


@pytest.mark.parametrize(
    ("action", "need", "words"),
    [
        (NOTE, DEADLINE, "add a note to ticket IT-1001, saying you need this by 4:30 pm"),
        (REQUEST, {}, "request read only access to Larch Field for you"),
        (
            by(REQUEST, deadline="16:30"),
            DEADLINE,
            "request read only access to Larch Field for you, needed by 4:30 pm",
        ),
        (FAULT, {}, "open a ticket about Project Workspaces"),
        (
            by(FAULT, subject_id="RES-1"),
            {"resource": detail("RES-1")},
            "open a ticket about Larch Field",
        ),
        (
            by(FAULT, deadline="16:30"),
            DEADLINE,
            "open a ticket about Project Workspaces, needed by 4:30 pm",
        ),
        (
            by(FAULT, state="resolved_first_contact"),
            {},
            "record that the problem with Project Workspaces is solved",
        ),
        (
            OUTAGE,
            {"scope": detail(3)},
            "report a new problem with Project Workspaces at Harbor Point, "
            "affecting 3 people, including you",
        ),
        (
            REPORT,
            {"scope": detail(3)},
            "add your report to incident INC-100, affecting 3 people, including you",
        ),
        (
            REPORT,
            {"scope": detail(3), **DEADLINE},
            "add your report to incident INC-100, affecting 3 people, including you, "
            "needed by 4:30 pm",
        ),
    ],
)
async def test_write_question_says_what_goes_into_the_record(
    action: ConfirmableWrite, need: dict[str, object], words: str
) -> None:
    talk = Talk("yes")

    await talk.agree(action, the_facts(need))

    assert talk.said == [f"I can {words}. Shall I do that?"]


async def test_caller_who_hangs_up_has_agreed_to_nothing() -> None:
    result = await Talk(HangupEvent()).agree()

    assert (result.end, result.confirmation) == (GoalEnd.HUNG_UP, None)


def status(state: str) -> TicketStatus:
    return TicketStatus(ticket_ref=NOTE.ticket_ref, state=state, owner="GRP-ACCESS")


@pytest.mark.parametrize(
    ("state", "words"),
    [
        (
            "pending_owner",
            "Ticket IT-1001 is waiting for approval. "
            "The next step is with Project Workspace Access.",
        ),
        (
            "in_fulfillment",
            "Ticket IT-1001 is approved. Project Workspace Access is working on it now.",
        ),
        ("fulfilled", "Ticket IT-1001 is done. Project Workspace Access completed it."),
        ("closed", "Ticket IT-1001 is closed. Project Workspace Access looked after it."),
        (
            "rejected",
            "Ticket IT-1001 was not approved. Project Workspace Access can tell you more.",
        ),
        ("a_new_one", "Ticket IT-1001 is with Project Workspace Access."),
    ],
)
async def test_ticket_status_is_told_before_the_question(state: str, words: str) -> None:
    talk = Talk("alright thanks", "yes")

    await talk.agree(status=status(state))

    assert talk.said == [words, "I can add a note to ticket IT-1001. Shall I do that?"]


async def test_ticket_status_is_told_only_once() -> None:
    talk = Talk("alright thanks", "okay", "yes")

    await talk.agree(status=status("closed"))

    assert [turn.act for turn in talk.turns] == ["inform", "confirm", "confirm"]


async def test_caller_who_hangs_up_on_the_status_is_not_asked_anything() -> None:
    talk = Talk(HangupEvent())

    result = await talk.agree(status=status("closed"))

    assert (result.end, len(talk.turns)) == (GoalEnd.HUNG_UP, 1)


ASKED_FOR = {"resource": detail("RES-1"), "access_level": detail("read-only"), **DEADLINE}


@pytest.mark.parametrize(
    ("said", "slot", "value"),
    [
        ("no make it contributor", "access_level", "contributor"),
        ("yes but contributor access", "access_level", "contributor"),
        ("yes but by five thirty pm", "deadline", "17:30"),
        ("no it's for juniper lane", "resource", "RES-2"),
        (speech("hang on juniper lane", barge_in=True), "resource", "RES-2"),
    ],
)
async def test_detail_changed_instead_of_agreeing_is_heard_and_nothing_is_agreed(
    said: str | SpeechEvent, slot: str, value: str
) -> None:
    result = await Talk(said).agree(by(REQUEST, deadline="16:30"), the_facts(ASKED_FOR))

    changed = {**ASKED_FOR, slot: {**detail(value, "heard"), "turn": 1}}
    expected = the_facts(changed, revision=2)
    assert result == GoalResult(end=GoalEnd.CHANGED, facts=expected)


NOT_JUST_ME = speech("hang on it's not just me", barge_in=True)


async def test_count_said_again_over_the_question_is_not_a_no() -> None:
    talk = Talk(NOT_JUST_ME, "yes please add that")

    result = await talk.agree(OUTAGE, the_facts({"scope": detail(3)}))

    assert (result.end, result.confirmation and result.confirmation.agreed) == (
        GoalEnd.REACHED,
        True,
    )


async def test_count_said_again_over_the_question_and_no_yes_writes_nothing() -> None:
    result = await Talk(NOT_JUST_ME, "okay").agree(OUTAGE, the_facts({"scope": detail(3)}))

    assert (result.end, result.confirmation) == (GoalEnd.GAVE_UP, None)


async def test_status_with_an_owner_nobody_lists_still_gets_said() -> None:
    talk = Talk("ok", "yes")

    await talk.agree(status=status("closed").model_copy(update={"owner": "GRP-GONE"}))

    assert talk.said[0] == "Ticket IT-1001 is closed. The support team looked after it."


async def test_no_with_a_reason_that_changes_nothing_is_a_no() -> None:
    result = await Talk("no my manager will sort it out").agree()

    assert (result.end, result.confirmation) == (GoalEnd.DECLINED, answer(agreed=False))


TICKET = {"ticket_ref": detail("IT-1001")}


async def test_not_knowing_the_number_does_not_remove_the_ticket() -> None:
    talk = Talk("i dont know the number", "yes")

    result = await talk.agree(facts=the_facts(TICKET))

    assert (result.end, result.facts) == (GoalEnd.REACHED, the_facts(TICKET))


async def test_deadline_the_caller_takes_back_is_removed() -> None:
    result = await Talk("actually there's no deadline").agree(facts=the_facts(DEADLINE))

    assert (result.end, result.facts.needs[0].deadline) == (GoalEnd.CHANGED, None)


REPORTED = {"scope": detail(3), **DEADLINE}


async def test_new_deadline_for_a_report_is_heard_and_nothing_is_agreed() -> None:
    result = await Talk("yes but by five thirty pm").agree(REPORT, the_facts(REPORTED))

    deadline = result.facts.needs[0].deadline
    assert (result.end, deadline and deadline.value) == (GoalEnd.CHANGED, "17:30")


async def test_deadline_taken_back_from_a_report_is_removed() -> None:
    result = await Talk("actually there's no deadline").agree(REPORT, the_facts(REPORTED))

    assert (result.end, result.facts.needs[0].deadline) == (GoalEnd.CHANGED, None)


WRONG = "no that's not the right one"


async def test_wrong_target_is_asked_for_and_the_new_one_goes_back_to_triage() -> None:
    talk = Talk(WRONG, "it's juniper lane")

    result = await talk.agree(REQUEST, the_facts(ASKED_FOR))

    assert (talk.said[-1], result.end, result.facts.needs[0].resource.value) == (
        "Which workspace is it?",
        GoalEnd.CHANGED,
        "RES-2",
    )


async def test_caller_who_is_gone_when_asked_which_one_ends_the_goal() -> None:
    result = await Talk(WRONG, HangupEvent()).agree(facts=the_facts(TICKET))

    assert (result.end, result.confirmation) == (GoalEnd.HUNG_UP, None)


@pytest.mark.parametrize("said", ["i dont know", "never mind"])
async def test_wrong_target_without_another_one_is_a_no(said: str) -> None:
    result = await Talk(WRONG, said).agree(facts=the_facts(TICKET))

    assert result == GoalResult(
        end=GoalEnd.DECLINED, facts=the_facts(TICKET), confirmation=answer(agreed=False)
    )


async def test_right_ticket_may_be_keyed_in() -> None:
    right = KeypadEvent(slot=Slot.TICKET_REF, digits=SecretStr("1002"))

    result = await Talk(WRONG, right).agree(facts=the_facts(TICKET))

    assert result.facts.needs[0].ticket_ref == Detail(
        value="IT-1002", status=DetailStatus.KEYED, turn=2
    )


async def test_change_only_the_model_can_place_is_taken() -> None:
    said = "yes but it stops working when i save"
    words = CallerWords(needs=(NeedWords(statement=said, symptom="stops working when i save"),))
    llm = ScriptedLLM()
    llm.expect(ModelRole.CONVERSATION, PROMPT, words)

    result = await Talk(said, llm=llm).agree()

    assert (result.end, result.facts.needs[0].symptom.value) == (
        GoalEnd.CHANGED,
        "stops working when i save",
    )


@pytest.mark.parametrize(
    ("action", "need", "said", "slot", "value"),
    [
        (FAULT, {"service": detail("SVC-1")}, "no it's staff mail", "service", "SVC-2"),
        (OUTAGE, {"scope": detail(3)}, "yes but it's five people now", "scope", 5),
    ],
)
async def test_detail_of_a_fault_can_be_changed_instead_of_agreeing(
    action: ConfirmableWrite, need: dict[str, object], said: str, slot: str, value: object
) -> None:
    result = await Talk(said).agree(action, the_facts(need))

    changed = getattr(result.facts.needs[0], slot)
    assert (result.end, changed and changed.value) == (GoalEnd.CHANGED, value)


async def test_ticket_corrected_over_its_status_goes_back_to_triage() -> None:
    talk = Talk(speech("sorry other ticket its 1 0 0 2", barge_in=True))

    result = await talk.agree(facts=the_facts(TICKET), status=status("closed"))

    assert (result.end, result.facts.needs[0].ticket_ref.value) == (GoalEnd.CHANGED, "IT-1002")


async def test_no_over_the_status_cancels_the_note() -> None:
    talk = Talk(speech("no leave it", barge_in=True))

    result = await talk.agree(status=status("closed"))

    assert (result.end, result.confirmation) == (GoalEnd.DECLINED, answer(agreed=False))


async def test_no_after_the_whole_status_is_not_an_answer_to_the_question() -> None:
    talk = Talk("no", "yes")

    result = await talk.agree(status=status("closed"))

    assert (result.end, len(talk.turns)) == (GoalEnd.REACHED, 2)


async def test_deadline_that_was_only_heard_is_left_out_of_the_question() -> None:
    talk = Talk("yes")

    await talk.agree(facts=the_facts({"deadline": detail("16:30", "heard")}))

    assert talk.said == ["I can add a note to ticket IT-1001. Shall I do that?"]


async def test_another_workspace_for_a_note_takes_the_ticket_away() -> None:
    """Triage then looks for the ticket of that workspace."""
    found = {**TICKET, "resource": detail("RES-1")}

    result = await Talk("no i meant juniper lane").agree(facts=the_facts(found))

    need = result.facts.needs[0]
    assert (result.end, need.ticket_ref, need.resource.value) == (GoalEnd.CHANGED, None, "RES-2")


async def test_wrong_ticket_found_by_its_workspace_is_asked_for_by_workspace() -> None:
    talk = Talk(WRONG, "juniper lane")

    await talk.agree(facts=the_facts({"resource": detail("RES-1")}))

    assert talk.said[1] == "Which workspace is it?"


async def test_building_that_sounds_like_a_workspace_is_taken_as_the_building() -> None:
    result = await Talk("no i'm over in north power").agree(OUTAGE, the_facts({"scope": detail(3)}))

    place = result.facts.location
    assert (place and place.value.building_id, result.facts.needs[0].service) == ("BLD-2", None)


SOLVED = by(FAULT, state="resolved_first_contact", article_id="KB-1")


@pytest.mark.parametrize(
    "reply",
    [
        "no, it's still broken",
        "it's still doing it",
        "it isn't solved",
        speech("no, still broken", barge_in=True),
    ],
)
async def test_still_broken_to_recording_a_fix_is_a_no_and_a_failed_step(
    reply: str | SpeechEvent,
) -> None:
    result = await Talk(reply).agree(SOLVED)

    assert (result.end, result.attempt) == (GoalEnd.DECLINED, AttemptResult.STILL_FAILING)


async def test_still_broken_over_the_offer_of_the_app_counts() -> None:
    result = await Talk(NoInputEvent(), NoInputEvent(), "it's still broken").agree(SOLVED)

    assert result.attempt is AttemptResult.STILL_FAILING


@pytest.mark.parametrize(
    ("action", "reply"),
    [
        (SOLVED, "no"),
        (SOLVED, "no leave it"),
        (SOLVED, "no, it's back, but I do not want to do any more steps"),
        (FAULT, "no, it's still broken"),
    ],
    ids=["bare no", "does not want it", "wants no more steps", "another write"],
)
async def test_no_that_is_not_about_a_fix_says_nothing_about_a_step(
    action: ConfirmableWrite, reply: str
) -> None:
    result = await Talk(reply).agree(action)

    assert (result.end, result.attempt) == (GoalEnd.DECLINED, None)


async def test_still_broken_with_another_service_named_is_a_change() -> None:
    result = await Talk("no it's still broken and it is staff mail").agree(SOLVED)

    assert (result.end, result.attempt) == (GoalEnd.CHANGED, None)
