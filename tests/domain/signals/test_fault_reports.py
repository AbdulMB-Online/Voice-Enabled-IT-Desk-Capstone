"""Which needs of a call report a fault that can be compared with other calls (VOI-25)."""

import pytest
from support.call_agents import detail, the_facts

from deskagent.contracts import CaseType, Outcome
from deskagent.domain.call.report import NeedResult
from deskagent.domain.signals.reports import FaultReport, fault_reports

SYMPTOM = detail("files will not save", "heard")
SERVICE = detail("SVC-1")
LOCATION = detail({"site_id": "SITE-1"})
OPENED = NeedResult(outcome=Outcome.OPEN_INCIDENT, case_type=CaseType.INCIDENT, reference="INC-9")


def reports(
    result: NeedResult = OPENED, location: object = LOCATION, **need: object
) -> tuple[FaultReport, ...]:
    fields = {"service": SERVICE, "symptom": SYMPTOM, **need}
    facts = the_facts({key: value for key, value in fields.items() if value}, location=location)
    return fault_reports(facts, [(1, result)])


def test_fault_reports_a_fault_with_service_and_place_is_reported() -> None:
    assert reports(scope=detail(3)) == (
        FaultReport(
            service_id="SVC-1",
            site_id="SITE-1",
            symptom="files will not save",
            affected_count=3,
            reference="INC-9",
        ),
    )


@pytest.mark.parametrize("scope", [None, detail(5, "heard")], ids=["not said", "not confirmed"])
def test_fault_reports_count_without_a_confirmed_scope_is_one(scope: object) -> None:
    assert [report.affected_count for report in reports(scope=scope)] == [1]


@pytest.mark.parametrize(
    "changes",
    [
        {"service": None},
        {"service": detail("SVC-1", "heard")},
        {"location": None},
        {"location": detail({"site_id": "SITE-1"}, "heard")},
        {"symptom": None},
        {"resource": detail("RES-1")},
        {"result": NeedResult(Outcome.STATUS_ONLY, CaseType.STATUS_FOLLOWUP)},
        {"result": NeedResult(Outcome.SECURITY_ESCALATION, CaseType.INCIDENT)},
        {"result": NeedResult(Outcome.SECURE_HANDOFF, CaseType.INCIDENT, compromise=True)},
    ],
    ids=[
        "no service",
        "service only heard",
        "no location",
        "location only heard",
        "no symptom",
        "lost access",
        "not a fault",
        "security",
        "suspected compromise",
    ],
)
def test_fault_reports_leaves_out_what_cannot_or_should_not_be_compared(
    changes: dict[str, object],
) -> None:
    assert reports(**changes) == ()  # type: ignore[arg-type]
