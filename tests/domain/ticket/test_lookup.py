"""Did a write whose answer was lost land? Found, absent, or still unknown (VOI-21)."""

from datetime import datetime
from typing import Any

import pytest

from deskagent.contracts import (
    Incident,
    IncidentAction,
    ReportAction,
    Ticket,
    TicketAction,
    TicketNote,
)
from deskagent.domain.ticket.lookup import (
    ABSENT,
    UNKNOWN,
    Found,
    look_for_incident,
    look_for_note,
    look_for_report,
    look_for_ticket,
)

STARTED = datetime(2026, 9, 3, 13, 4)
NOTHING: frozenset[str] = frozenset()  # no record was there before the send
TEXT = "Voice desk note on IT-1001."


def note(ref: str = "NOTE-1", text: str = TEXT) -> TicketNote:
    return TicketNote.model_validate({"note_id": ref, "at": STARTED, "text": text})


@pytest.mark.parametrize(
    ("notes", "before", "expected"),
    [
        ((note(),), NOTHING, Found("NOTE-1")),
        ((note(text="Voice  desk note\non IT-1001. "),), NOTHING, Found("NOTE-1")),
        ((), NOTHING, ABSENT),
        ((note(text="Another note entirely."),), NOTHING, UNKNOWN),
        ((note("NOTE-0"),), frozenset({"NOTE-0"}), ABSENT),
        ((note("NOTE-0"), note("NOTE-1")), frozenset({"NOTE-0"}), Found("NOTE-1")),
        ((note("NOTE-1"), note("NOTE-2")), NOTHING, UNKNOWN),
        ((note("NOTE-1"), note("NOTE-2", "Someone else.")), NOTHING, Found("NOTE-1")),
    ],
    ids=[
        "same",
        "spacing",
        "none",
        "other_text",
        "earlier",
        "beside_earlier",
        "two",
        "beside_another",
    ],
)
def test_look_for_note(
    notes: tuple[TicketNote, ...], before: frozenset[str], expected: object
) -> None:
    assert look_for_note(notes, TEXT, before) == expected


SUMMARY = "Request for read-only access to RES-1."
ACTION = TicketAction.model_validate(
    {
        "type": "request",
        "requester_id": "EMP-1",
        "subject_id": "RES-1",
        "assignee_group": "GRP-ACCESS",
        "access_level": "read-only",
        "approver_id": "EMP-5",
    }
)


def ticket(ref: str = "IT-5001", **changes: Any) -> Ticket:
    return Ticket.model_validate(
        {
            "ticket_ref": ref,
            "type": "request",
            "requester_id": "EMP-1",
            "subject_id": "RES-1",
            "assignee_group": "GRP-ACCESS",
            "access_level": "read-only",
            "approver_id": "EMP-5",
            "state": "open",
            "created_at": STARTED,
            "summary": SUMMARY,
            **changes,
        }
    )


@pytest.mark.parametrize(
    ("tickets", "before", "expected"),
    [
        ((ticket(),), NOTHING, Found("IT-5001")),
        ((ticket(state="pending_owner"),), NOTHING, Found("IT-5001")),
        ((), NOTHING, ABSENT),
        ((ticket(subject_id="RES-2"),), NOTHING, ABSENT),
        ((ticket("IT-1"),), frozenset({"IT-1"}), ABSENT),
        ((ticket("IT-1", summary="Older."), ticket()), frozenset({"IT-1"}), Found("IT-5001")),
        ((ticket(summary="Reworded by the service."),), NOTHING, UNKNOWN),
        ((ticket(access_level="contributor"),), NOTHING, UNKNOWN),
        ((ticket("IT-5001"), ticket("IT-5002")), NOTHING, UNKNOWN),
    ],
    ids=[
        "same",
        "new_state",
        "none",
        "other_subject",
        "earlier",
        "beside_earlier",
        "other_text",
        "other_field",
        "two",
    ],
)
def test_look_for_ticket(
    tickets: tuple[Ticket, ...], before: frozenset[str], expected: object
) -> None:
    assert look_for_ticket(tickets, ACTION, SUMMARY, before) == expected


OUTAGE = "3 people affected on SVC-1 at SITE-1."
OPEN = IncidentAction.model_validate(
    {"service_id": "SVC-1", "site_id": "SITE-1", "affected_count": 3}
)


def incident(ref: str = "INC-901", **changes: Any) -> Incident:
    return Incident.model_validate(
        {
            "incident_ref": ref,
            "title": "t",
            "sites": ("SITE-1",),
            "opened_at": STARTED,
            "status": "open",
            "owner_group": "GRP-PLATFORM",
            "summary": OUTAGE,
            "service_id": "SVC-1",
            "affected_count": 3,
            **changes,
        }
    )


@pytest.mark.parametrize(
    ("incidents", "before", "expected"),
    [
        ((incident(),), NOTHING, Found("INC-901")),
        ((), NOTHING, ABSENT),
        ((incident(service_id="SVC-2"),), NOTHING, ABSENT),
        ((incident(sites=("SITE-2",)),), NOTHING, ABSENT),
        ((incident("INC-1"),), frozenset({"INC-1"}), ABSENT),
        ((incident(affected_count=4),), NOTHING, UNKNOWN),
        ((incident(service_id=None),), NOTHING, UNKNOWN),
        ((incident("INC-901"), incident("INC-902")), NOTHING, UNKNOWN),
    ],
    ids=[
        "same",
        "none",
        "other_service",
        "other_site",
        "earlier",
        "other_count",
        "no_service",
        "two",
    ],
)
def test_look_for_incident(
    incidents: tuple[Incident, ...], before: frozenset[str], expected: object
) -> None:
    assert look_for_incident(incidents, OPEN, OUTAGE, before) == expected


REPORTED = "3 people affected, reported for INC-1."
REPORT = ReportAction.model_validate(
    {"incident_ref": "INC-1", "affected_count": 3, "site_id": "SITE-1"}
)


def report(ref: str = "RPT-1", count: int = 3, text: str = REPORTED) -> dict[str, Any]:
    return {"report_id": ref, "affected_count": count, "site_id": "SITE-1", "note": text}


@pytest.mark.parametrize(
    ("reports", "before", "expected"),
    [
        ((report(),), NOTHING, Found("RPT-1")),
        ((), NOTHING, ABSENT),
        ((report(count=5),), NOTHING, UNKNOWN),
        ((report("RPT-0"),), frozenset({"RPT-0"}), ABSENT),
        ((report(text="Someone else's report."),), NOTHING, UNKNOWN),
        ((report("RPT-1"), report("RPT-2")), NOTHING, UNKNOWN),
    ],
    ids=["same", "none", "other_count", "earlier", "other_text", "two"],
)
def test_look_for_report(
    reports: tuple[dict[str, Any], ...], before: frozenset[str], expected: object
) -> None:
    found = incident("INC-1", reports=reports).reports
    assert look_for_report(found, REPORT, REPORTED, before) == expected
