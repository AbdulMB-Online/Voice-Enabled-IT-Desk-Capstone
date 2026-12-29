"""Which needs of a call report a fault that can be compared with other calls (VOI-25)."""

from collections.abc import Sequence
from dataclasses import dataclass

from deskagent.contracts import (
    CallFacts,
    CaseType,
    Count,
    Need,
    Outcome,
    RedactedText,
    ServiceId,
    SiteId,
)
from deskagent.domain.call.report import NeedResult


@dataclass(frozen=True)
class FaultReport:
    service_id: ServiceId
    site_id: SiteId  # where the caller said they are, never their office in the directory
    symptom: RedactedText
    affected_count: Count
    reference: str | None


def fault_reports(
    facts: CallFacts, results: Sequence[tuple[int | None, NeedResult]]
) -> tuple[FaultReport, ...]:
    """Only a service and a location the caller confirmed. Lost access and security are left
    out: neither is a fault that others at a site would share."""
    if facts.location is None or not facts.location.confirmed:
        return ()
    needs = {need.number: need for need in facts.needs}
    site_id = facts.location.value.site_id
    found = (
        _report(needs[number], result, site_id)
        for number, result in results
        if number in needs and _is_a_fault(result)
    )
    return tuple(report for report in found if report is not None)


def _is_a_fault(result: NeedResult) -> bool:
    security = result.compromise or result.outcome is Outcome.SECURITY_ESCALATION
    return result.case_type is CaseType.INCIDENT and not security


def _report(need: Need, result: NeedResult, site_id: SiteId) -> FaultReport | None:
    service, symptom, scope = need.service, need.symptom, need.scope
    if service is None or not service.confirmed or symptom is None or need.resource is not None:
        return None
    return FaultReport(
        service_id=service.value,
        site_id=site_id,
        symptom=symptom.value,
        affected_count=scope.value if scope is not None and scope.confirmed else 1,
        reference=result.reference or None,
    )
