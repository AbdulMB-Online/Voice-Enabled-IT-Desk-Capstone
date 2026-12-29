"""DESK-RECORDS-2026 section 2: confirmed facts, corrections, the action and the status."""

from datetime import datetime

import pytest

from deskagent.contracts import (
    WRITE_ACTION,
    Agent,
    AttemptResult,
    CorrectionStep,
    HandoffReason,
    InstructStep,
    Need,
    ResolutionStep,
    Slot,
    StepDetail,
    StepKind,
    StepResult,
    TicketStatus,
    WriteAction,
)
from deskagent.domain.ticket.text import Background, handoff_detail, record_text

INCIDENT = WRITE_ACTION.validate_python(
    {"kind": "incident", "service_id": "SVC-1", "site_id": "SITE-1", "affected_count": 3}
)
NOTE = WRITE_ACTION.validate_python({"kind": "note", "ticket_ref": "IT-1001"})
REPORT = WRITE_ACTION.validate_python(
    {"kind": "report", "incident_ref": "INC-1", "affected_count": 1}
)
_PROBLEM = {
    "kind": "ticket",
    "type": "incident",
    "requester_id": "EMP-1",
    "subject_id": "SVC-1",
    "assignee_group": "GRP-NETWORK",
}
TICKET = WRITE_ACTION.validate_python(_PROBLEM)
RESOLVED = WRITE_ACTION.validate_python(_PROBLEM | {"state": "resolved_first_contact"})


def need(**details: object) -> Need:
    given = {
        name: {"value": value, "status": "confirmed", "turn": 1} for name, value in details.items()
    }
    return Need.model_validate({"number": 1, "statement": "it is broken", **given})


def step(detail: StepDetail) -> ResolutionStep:
    return ResolutionStep(
        seq=1,
        at=datetime(2026, 9, 3),
        actor=Agent.CONVERSATION,
        detail=detail,
        result=StepResult.OK,
    )


def tried(number: int, result: AttemptResult) -> ResolutionStep:
    return step(InstructStep(kind=StepKind.INSTRUCT, article_id="KB-1", step=number, test=result))


def corrected(slot: Slot) -> ResolutionStep:
    return step(CorrectionStep(kind=StepKind.CORRECTION, slot=slot))


def added(write: WriteAction, about: Background) -> str:
    """What the background adds to the text."""
    return record_text(write, about=about).removeprefix(record_text(write))


def test_record_text_lists_the_confirmed_facts() -> None:
    about = Background(need=need(service="SVC-1", scope=3, worked_before=True))

    assert added(INCIDENT, about).startswith(
        " Confirmed with the caller: service SVC-1; people affected: 3; it worked before."
    )


def test_record_text_leaves_out_a_detail_only_heard() -> None:
    heard = Need.model_validate(
        {
            "number": 1,
            "statement": "it is broken",
            "service": {"value": "SVC-1", "status": "heard", "turn": 1},
        }
    )

    assert "Confirmed" not in added(INCIDENT, Background(need=heard))


def test_record_text_names_a_corrected_detail() -> None:
    about = Background(need=need(service="SVC-1"), steps=(corrected(Slot.SERVICE),))

    assert added(INCIDENT, about).count(" Corrected during the call: the service.") == 1


def test_record_text_ignores_a_correction_to_a_detail_this_need_lacks() -> None:
    about = Background(need=need(service="SVC-1"), steps=(corrected(Slot.RESOURCE),))

    assert "Corrected" not in added(INCIDENT, about)


def test_record_text_lists_the_steps_tried_in_words() -> None:
    steps = (tried(1, AttemptResult.STILL_FAILING), tried(2, AttemptResult.FIXED))

    assert added(INCIDENT, Background(steps=steps)).startswith(
        " Steps tried: the first did not fix it; the second fixed it."
    )


def test_record_text_tells_a_step_not_tried_apart_from_one_that_failed() -> None:
    steps = (tried(1, AttemptResult.STILL_FAILING), tried(2, AttemptResult.COULD_NOT_TRY))

    assert added(INCIDENT, Background(steps=steps)).startswith(
        " Steps tried: the first did not fix it. Steps not tried: the second."
    )


def test_record_text_with_only_a_step_not_tried_claims_none_was() -> None:
    steps = (tried(1, AttemptResult.COULD_NOT_TRY),)

    assert added(INCIDENT, Background(steps=steps)).startswith(" Steps not tried: the first.")


def test_record_text_gives_the_last_result_of_a_step() -> None:
    steps = (tried(1, AttemptResult.FIXED), tried(1, AttemptResult.STILL_FAILING))

    assert added(INCIDENT, Background(steps=steps)).startswith(
        " Steps tried: the first did not fix it. Status"
    )


def test_record_text_does_not_say_every_step_was_tried_when_one_was_not() -> None:
    ticket = WRITE_ACTION.validate_python(_PROBLEM | {"article_id": "KB-1"})
    about = Background(steps=(tried(1, AttemptResult.COULD_NOT_TRY),))

    assert record_text(ticket, about=about) == (
        "Problem with SVC-1 reported on the voice desk. Article used: KB-1."
        " The problem remains. Steps not tried: the first. Status: open, with GRP-NETWORK."
    )


def test_record_text_of_a_note_gives_the_ticket_status() -> None:
    status = TicketStatus(ticket_ref="IT-1001", state="pending_owner", owner="GRP-ACCESS")

    assert added(NOTE, Background(ticket_status=status)) == (
        " Ticket status: pending owner, with GRP-ACCESS."
    )


def test_record_text_passes_over_a_correction_it_has_no_words_for() -> None:
    about = Background(need=need(principal="E12345"), steps=(corrected(Slot.PRINCIPAL),))

    assert "Corrected" not in added(INCIDENT, about)


@pytest.mark.parametrize(
    ("write", "expected"),
    [
        (INCIDENT, " Status: newly reported."),
        (REPORT, " Status: added to an incident that is open."),
        (TICKET, " Status: open, with GRP-NETWORK."),
    ],
    ids=["incident", "report", "ticket"],
)
def test_record_text_gives_the_status_of_what_it_makes(write: WriteAction, expected: str) -> None:
    assert added(write, Background()) == expected


def test_record_text_of_a_resolved_ticket_does_not_call_it_open() -> None:
    assert added(RESOLVED, Background()) == ""


def test_handoff_detail_gives_the_confirmed_facts_and_steps() -> None:
    about = Background(need=need(service="SVC-1"), steps=(tried(1, AttemptResult.STILL_FAILING),))
    detail = handoff_detail(HandoffReason.CANNOT_DECIDE, (about,))

    assert detail == (
        " Confirmed with the caller: service SVC-1. Steps tried: the first did not fix it."
    )


def test_handoff_detail_never_names_a_ticket() -> None:
    held = (Background(need=need(ticket_ref="IT-1001")),)

    assert handoff_detail(HandoffReason.VERIFICATION_DENIED, held) == ""


@pytest.mark.parametrize(
    "reason",
    [
        HandoffReason.NOT_AUTHORIZED,
        HandoffReason.DELEGATE_CANNOT_REQUEST,
        HandoffReason.RECORD_NOT_FOUND,
        HandoffReason.SUSPECTED_COMPROMISE,
    ],
)
def test_handoff_detail_about_a_guarded_matter_is_empty(reason: HandoffReason) -> None:
    assert handoff_detail(reason, (Background(need=need(service="SVC-1")),)) == ""


@pytest.mark.parametrize("slot", [Slot.SERVICE, Slot.LOCATION], ids=["held_by_both", "of_the_call"])
def test_record_text_leaves_out_a_correction_another_need_may_own(slot: Slot) -> None:
    mine = need(service="SVC-1")
    other = need(service="SVC-2").model_copy(update={"number": 2})
    about = Background(need=mine, steps=(corrected(slot),), others=(mine, other))

    assert "Corrected" not in added(INCIDENT, about)
