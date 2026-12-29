"""The fixed wording of what the desk writes, built from confirmed details and IDs (VOI-21)."""

from typing import Any

import pytest

from deskagent.contracts import WRITE_ACTION, TicketAction, TicketType, WriteAction
from deskagent.domain.ticket.text import plain_text, record_text


def action(**fields: Any) -> WriteAction:
    return WRITE_ACTION.validate_python(fields)


NOTE = action(kind="note", ticket_ref="IT-1001")
REQUEST = action(
    kind="ticket",
    type="request",
    requester_id="EMP-1",
    subject_id="RES-1",
    assignee_group="GRP-ACCESS",
    access_level="read-only",
    approver_id="EMP-5",
    deadline="16:30",
)
PROBLEM = {
    "kind": "ticket",
    "type": "incident",
    "requester_id": "EMP-1",
    "subject_id": "SVC-1",
    "assignee_group": "GRP-DESK",
}
INCIDENT = action(kind="incident", service_id="SVC-1", site_id="SITE-1", affected_count=3)
REPORT = action(kind="report", incident_ref="INC-1", affected_count=1)


@pytest.mark.parametrize(
    ("write", "deadline", "expected"),
    [
        (NOTE, None, "Voice desk note on IT-1001. The caller asked for this to be added."),
        (
            NOTE,
            "11:00",
            "Voice desk note on IT-1001. The caller asked for this to be added. Needed by 11:00.",
        ),
        (REQUEST, None, "Request for read-only access to RES-1. Needed by 16:30."),
        (action(**PROBLEM), None, "Problem with SVC-1 reported on the voice desk."),
        (
            action(**PROBLEM, article_id="KB-MEET-C", state="resolved_first_contact"),
            None,
            "Problem with SVC-1 reported on the voice desk. Article used: KB-MEET-C."
            " Resolved on the call.",
        ),
        (INCIDENT, None, "Shared problem with SVC-1 at SITE-1. People affected: 3."),
        (REPORT, None, "Report added to INC-1. People affected: 1."),
    ],
    ids=["note", "note_deadline", "request", "problem", "resolved", "incident", "report"],
)
def test_record_text(write: WriteAction, deadline: str | None, expected: str) -> None:
    assert record_text(write, deadline) == expected


@pytest.mark.parametrize("write", [NOTE, REQUEST, INCIDENT, REPORT], ids=lambda w: w.kind)
def test_plain_text_holds_no_number(write: WriteAction) -> None:
    assert not any(character.isdigit() for character in plain_text(write))


def test_plain_text_keeps_the_deadline() -> None:
    expected = "Further report of this problem from the voice desk. Needed by 16:30."

    assert plain_text(REPORT, "16:30") == expected


@pytest.mark.parametrize("write", [NOTE, REQUEST, INCIDENT, REPORT], ids=lambda w: w.kind)
def test_plain_text_is_long_enough_for_the_service(write: WriteAction) -> None:
    assert len(plain_text(write)) >= 10


def test_record_text_of_an_open_ticket_with_an_article_says_its_steps_were_tried() -> None:
    action = TicketAction(
        type=TicketType.INCIDENT,
        requester_id="EMP-1",
        subject_id="SVC-1",
        assignee_group="GRP-NETWORK",
        article_id="KB-1",
    )

    assert record_text(action) == (
        "Problem with SVC-1 reported on the voice desk. Article used: KB-1."
        " All its steps were tried and the problem remains."
    )
