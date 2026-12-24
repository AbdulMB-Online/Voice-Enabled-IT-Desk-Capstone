"""DESK-TRIAGE-2026 sections 3 and 4: link to the incident, or open one."""

from datetime import datetime

from support.book import real_book

from deskagent.contracts import (
    CaseType,
    HandOff,
    HandoffReason,
    Incident,
    IncidentAction,
    Outcome,
    Proceed,
    ReportAction,
    Service,
    SiteId,
)
from deskagent.domain.triage.decide_incident import IncidentCase, decide_incident

SERVICE = Service.model_validate(
    {"service_id": "SVC-1", "name": "s", "depends_on": (), "owner_group": "GRP-PLATFORM"}
)
INCIDENT = Incident.model_validate(
    {
        "incident_ref": "INC-1",
        "title": "t",
        "sites": ("SITE-1",),
        "opened_at": datetime(2026, 9, 3, 8, 0),
        "status": "open",
        "summary": "s",
        "owner_group": "GRP-IAM",
    }
)


def case(match: Incident | None) -> IncidentCase:
    return IncidentCase(
        need_number=1,
        facts_revision=2,
        service=SERVICE,
        site_id=SiteId("SITE-1"),
        affected_count=4,
        match=match,
    )


def test_decide_incident_match_links_a_report_owned_by_the_incidents_group() -> None:
    book = real_book()

    decision = decide_incident(case(INCIDENT), book)

    assert decision == Proceed(
        need_number=1,
        facts_revision=2,
        outcome=Outcome.LINK_INCIDENT,
        case_type=CaseType.INCIDENT,
        write=ReportAction(incident_ref="INC-1", affected_count=4, site_id="SITE-1"),
        next_owner="GRP-IAM",
        reference="INC-1",
        service_id="SVC-1",
        affected_count=4,
        rules=(book.rule("triage.2"), book.rule("triage.3")),
    )


def test_decide_incident_no_match_opens_one_owned_by_the_services_group() -> None:
    book = real_book()

    decision = decide_incident(case(None), book)

    assert decision == Proceed(
        need_number=1,
        facts_revision=2,
        outcome=Outcome.OPEN_INCIDENT,
        case_type=CaseType.INCIDENT,
        write=IncidentAction(service_id="SVC-1", site_id="SITE-1", affected_count=4),
        next_owner="GRP-PLATFORM",
        service_id="SVC-1",
        affected_count=4,
        rules=(book.rule("triage.2"), book.rule("triage.4")),
    )


def test_decide_incident_with_a_reworded_rule_hands_off() -> None:
    book = real_book(reword=("DESK-TRIAGE-2026", "4"))

    decision = decide_incident(case(None), book)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE
