"""DESK-TRIAGE-2026 sections 3 and 4: report to the matching incident, or open one."""

from dataclasses import dataclass

from deskagent.contracts import (
    CaseType,
    Count,
    Decision,
    Incident,
    IncidentAction,
    Outcome,
    Proceed,
    ReportAction,
    Service,
    SiteId,
)
from deskagent.domain.triage.rules import cannot_decide, cite
from deskagent.policy.book import BlockedRule, PolicyBook


@dataclass(frozen=True)
class IncidentCase:
    need_number: Count
    facts_revision: Count
    service: Service
    site_id: SiteId  # where the caller is today
    affected_count: Count  # including the caller
    match: Incident | None


def decide_incident(case: IncidentCase, book: PolicyBook) -> Decision:
    match = case.match
    rules = cite(book, ("triage.2", "triage.4" if match is None else "triage.3"))
    if isinstance(rules, BlockedRule):
        return cannot_decide(book, CaseType.INCIDENT, case.need_number, case.facts_revision)
    write: IncidentAction | ReportAction
    if match is None:
        write = IncidentAction(
            service_id=case.service.service_id,
            site_id=case.site_id,
            affected_count=case.affected_count,
        )
    else:
        write = ReportAction(
            incident_ref=match.incident_ref,
            affected_count=case.affected_count,
            site_id=case.site_id,
        )
    return Proceed(
        need_number=case.need_number,
        facts_revision=case.facts_revision,
        outcome=Outcome.OPEN_INCIDENT if match is None else Outcome.LINK_INCIDENT,
        case_type=CaseType.INCIDENT,
        write=write,
        next_owner=case.service.owner_group if match is None else match.owner_group,
        reference=None if match is None else match.incident_ref,
        service_id=case.service.service_id,
        affected_count=case.affected_count,
        rules=rules,
    )
