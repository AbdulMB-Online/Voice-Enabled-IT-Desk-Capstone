"""Which writes the caller is offered a deadline for (DESK-RECORDS-2026 1, DESK-ACCESS-2026 5)."""

from typing import Any

import pytest

from deskagent.contracts import IncidentAction, Need, NoteAction, ReportAction, TicketAction
from deskagent.domain.call.deadline_offer import offers_a_deadline

REQUEST = TicketAction.model_validate(
    {
        "type": "request",
        "requester_id": "EMP-1001",
        "subject_id": "RES-1",
        "assignee_group": "GRP-ACCESS",
        "access_level": "read-only",
        "approver_id": "EMP-1003",
    }
)
LOST = TicketAction.model_validate(
    {
        "type": "incident",
        "requester_id": "EMP-1001",
        "subject_id": "RES-1",
        "assignee_group": "GRP-IAM",
    }
)
FAULT = LOST.model_copy(update={"subject_id": "SVC-1", "assignee_group": "GRP-PLATFORM"})
NOTE = NoteAction(ticket_ref="IT-1001")
LOSS_REPORT = ReportAction(incident_ref="INC-100", affected_count=1)
SHARED_REPORT = ReportAction(incident_ref="INC-100", site_id="SITE-1", affected_count=3)
NEW_INCIDENT = IncidentAction(service_id="SVC-1", site_id="SITE-1", affected_count=3)


def need(**details: Any) -> Need:
    held = {
        name: {"value": value, "status": "confirmed", "turn": 1} for name, value in details.items()
    }
    return Need.model_validate({"number": 1, "statement": "needs help", **held})


ABOUT_A_WORKSPACE = need(resource="RES-1")
ABOUT_A_SERVICE = need(service="SVC-1")


@pytest.mark.parametrize(
    ("action", "about"),
    [
        (REQUEST, ABOUT_A_WORKSPACE),
        (NOTE, need(ticket_ref="IT-1001")),
        (LOST, ABOUT_A_WORKSPACE),
        (LOSS_REPORT, ABOUT_A_WORKSPACE),
    ],
    ids=["a-request", "a-note", "a-lost-access-ticket", "a-report-of-lost-access"],
)
def test_offers_a_deadline_for_a_request_a_note_or_lost_access(action: Any, about: Need) -> None:
    assert offers_a_deadline(action, about)


@pytest.mark.parametrize(
    ("action", "about"),
    [(FAULT, ABOUT_A_SERVICE), (SHARED_REPORT, ABOUT_A_SERVICE), (NEW_INCIDENT, ABOUT_A_SERVICE)],
    ids=["a-ticket-for-a-fault", "a-report-of-a-shared-fault", "a-new-incident"],
)
def test_offers_no_deadline_for_a_fault(action: Any, about: Need) -> None:
    assert not offers_a_deadline(action, about)


def test_offers_no_deadline_when_the_caller_gave_one() -> None:
    assert not offers_a_deadline(REQUEST, need(resource="RES-1", deadline="15:00"))
