import pytest
from support.harness import Harness, context

from deskagent.contracts import (
    ConfirmAction,
    IncidentAction,
    IncidentFilter,
    IncidentRef,
    IncidentStatus,
    RedactedText,
    ReportAction,
    ServiceId,
    SiteId,
)
from deskagent.ports import CallerNotVerified, InvalidRequest, NotFound

TEXT = RedactedText("Saving fails for the caller and two colleagues.")
NEW = IncidentAction(service_id=ServiceId("SVC-1"), site_id=SiteId("SITE-1"), affected_count=3)
REPORT = ReportAction(incident_ref=IncidentRef("INC-100"), affected_count=3)


@pytest.mark.parametrize(
    ("status", "refs"),
    [
        (IncidentFilter.OPEN, ["INC-100"]),
        (IncidentFilter.RESOLVED, ["INC-101"]),
        (IncidentFilter.ALL, ["INC-100", "INC-101"]),
    ],
)
async def test_incidents_are_shown_as_of_the_start_of_the_call(
    harness: Harness, status: IncidentFilter, refs: list[str]
) -> None:
    ctx = await harness.start("CALL-PUSH")

    incidents = await harness.ports.incidents.incidents(ctx, status)

    assert [incident.incident_ref for incident in incidents] == refs


async def test_incident_resolved_after_the_call_started_still_reads_as_open(
    harness: Harness,
) -> None:
    ctx = await harness.start("CALL-PUSH")

    incident = await harness.ports.incidents.incident(ctx, IncidentRef("INC-100"))

    assert (incident.status, incident.resolved_at) == (IncidentStatus.OPEN, None)


@pytest.mark.parametrize("ref", ["INC-102", "INC-999"])
async def test_incident_not_known_at_the_time_of_the_call_raises_not_found(
    harness: Harness, ref: str
) -> None:
    ctx = await harness.start("CALL-PUSH")

    with pytest.raises(NotFound):
        await harness.ports.incidents.incident(ctx, IncidentRef(ref))


async def test_incidents_outside_a_known_call_are_refused(harness: Harness) -> None:
    with pytest.raises(InvalidRequest):
        await harness.ports.incidents.incidents(context("CALL-NONE"))


async def test_opened_incident_is_listed_in_the_same_call(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    receipt = await harness.ports.incident_writes.open_incident(ctx, NEW, TEXT)

    listed = await harness.ports.incidents.incidents(ctx)
    assert [incident.incident_ref for incident in listed] == ["INC-100", receipt.reference]


async def test_added_report_is_on_the_incident(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    receipt = await harness.ports.incident_writes.add_report(ctx, REPORT, TEXT)

    incident = await harness.ports.incidents.incident(ctx, REPORT.incident_ref)
    assert [report.report_id for report in incident.reports] == [receipt.reference]


async def test_report_on_an_unknown_incident_raises_not_found(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    with pytest.raises(NotFound):
        await harness.ports.incident_writes.add_report(
            ctx, ReportAction(incident_ref=IncidentRef("INC-102"), affected_count=1), TEXT
        )


@pytest.mark.parametrize(
    "changes", [{"service_id": "SVC-9"}, {"site_id": "SITE-9"}], ids=["service", "site"]
)
async def test_incident_for_an_unknown_place_is_refused(
    harness: Harness, changes: dict[str, str]
) -> None:
    ctx = await harness.start("CALL-APP")

    with pytest.raises(InvalidRequest):
        await harness.ports.incident_writes.open_incident(ctx, NEW.model_copy(update=changes), TEXT)


async def test_incident_from_an_unverified_caller_is_refused(harness: Harness) -> None:
    ctx = await harness.start("CALL-PUSH")

    with pytest.raises(CallerNotVerified):
        await harness.ports.incident_writes.open_incident(ctx, NEW, TEXT)


async def test_confirmed_report_is_recorded_as_confirmed(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")
    await harness.confirm("CALL-APP", ConfirmAction.LINK_INCIDENT, "INC-100")

    await harness.ports.incident_writes.add_report(ctx, REPORT, TEXT)

    assert [write.confirmed for write in harness.writes("CALL-APP")] == [True]
