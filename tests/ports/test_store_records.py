from datetime import datetime, timedelta

import pytest
from support.stores import StoreHarness

from deskagent.contracts import (
    Agent,
    CallId,
    CallRecord,
    CallSteps,
    CaseSignature,
    CaseType,
    IncidentSignal,
    LookupStep,
    Outcome,
    QueueId,
    RecordKind,
    ResolutionStep,
    ServiceId,
    SiteId,
    StepKind,
    StepResult,
)
from deskagent.ports import StoreConflict, StoreUnavailable

START = datetime(2026, 9, 3, 13, 4)
CALL = CallId("CALL-1")


def step(seq: int, record_id: str = "IT-1") -> ResolutionStep:
    return ResolutionStep(
        seq=seq,
        at=START,
        actor=Agent.TRIAGE,
        detail=LookupStep(kind=StepKind.LOOKUP, record=RecordKind.TICKET, record_id=record_id),
        result=StepResult.OK,
    )


def record(call_id: str, minutes: int = 0, image: str = "Harbor", **changes: object) -> CallRecord:
    fields: dict[str, object] = {
        "call_id": call_id,
        "started_at": START + timedelta(minutes=minutes),
        "references": ("IT-1",),
        "next_owner": QueueId("Q-1"),
        "signature": CaseSignature(
            case_type=CaseType.INCIDENT,
            outcome=Outcome.RESOLVED_SELF_HELP,
            resolved=True,
            service_id=ServiceId("SVC-1"),
            symptom_code="save",
            device_image=image,
        ),
        **changes,
    }
    return CallRecord.model_validate(fields)


def signal(call_id: str, minutes: int = 0, **changes: object) -> IncidentSignal:
    fields: dict[str, object] = {
        "call_id": call_id,
        "started_at": START + timedelta(minutes=minutes),
        "service_id": "SVC-1",
        "site_id": "SITE-1",
        "symptom_code": "save",
        "affected_count": 2,
        **changes,
    }
    return IncidentSignal.model_validate(fields)


async def recent(stores: StoreHarness) -> tuple[IncidentSignal, ...]:
    return await stores.ports.records.signals(
        ServiceId("SVC-1"), SiteId("SITE-1"), "save", START - timedelta(hours=1), START
    )


async def similar(stores: StoreHarness, limit: int = 5) -> list[str]:
    found = await stores.ports.records.similar_cases(ServiceId("SVC-1"), "save", "Harbor", limit)
    return [case.call_id for case in found]


async def test_steps_come_back_in_order(stores: StoreHarness) -> None:
    await stores.ports.record_writes.append_step(CALL, step(2))
    await stores.ports.record_writes.append_step(CALL, step(1))

    assert await stores.ports.records.steps_for(CALL) == (step(1), step(2))


async def test_step_with_a_number_already_used_is_refused(stores: StoreHarness) -> None:
    await stores.ports.record_writes.append_step(CALL, step(1))

    with pytest.raises(StoreConflict):
        await stores.ports.record_writes.append_step(CALL, step(1, "IT-2"))


async def test_same_step_twice_is_kept_once(stores: StoreHarness) -> None:
    await stores.ports.record_writes.append_step(CALL, step(1))

    await stores.ports.record_writes.append_step(CALL, step(1))

    assert await stores.ports.records.steps_for(CALL) == (step(1),)


async def test_steps_for_a_reference_come_from_every_call_that_has_it(stores: StoreHarness) -> None:
    for call_id, references in [
        ("CALL-1", ("IT-1",)),
        ("CALL-2", ("IT-2",)),
        ("CALL-3", ("IT-1",)),
    ]:
        await stores.ports.record_writes.append_step(CallId(call_id), step(1))
        await stores.ports.record_writes.save_call(record(call_id, references=references))

    assert await stores.ports.records.steps_for_reference("IT-1") == (
        CallSteps(call_id=CallId("CALL-1"), steps=(step(1),)),
        CallSteps(call_id=CallId("CALL-3"), steps=(step(1),)),
    )


async def test_saved_call_replaces_the_earlier_version(stores: StoreHarness) -> None:
    await stores.ports.record_writes.save_call(record("CALL-1"))
    await stores.ports.record_writes.save_call(record("CALL-1", references=()))

    assert await stores.ports.records.call(CALL) == record("CALL-1", references=())


async def test_call_not_saved_is_answered_with_nothing(stores: StoreHarness) -> None:
    assert await stores.ports.records.call(CALL) is None


async def test_similar_cases_match_the_service_symptom_and_image(stores: StoreHarness) -> None:
    await stores.ports.record_writes.save_call(record("CALL-1"))
    await stores.ports.record_writes.save_call(record("CALL-2", image="Classic"))

    assert await similar(stores) == ["CALL-1"]


async def test_similar_cases_are_the_latest_up_to_the_limit(stores: StoreHarness) -> None:
    for call_id, minutes in [("CALL-1", 1), ("CALL-2", 3), ("CALL-3", 2)]:
        await stores.ports.record_writes.save_call(record(call_id, minutes))

    assert await similar(stores, limit=2) == ["CALL-2", "CALL-3"]


@pytest.mark.parametrize(
    "other",
    [
        signal("CALL-2", service_id="SVC-2"),
        signal("CALL-2", site_id="SITE-2"),
        signal("CALL-2", symptom_code="login"),
        signal("CALL-2", minutes=-61),
        signal("CALL-2", minutes=1),
    ],
    ids=["service", "site", "symptom", "too old", "after the call"],
)
async def test_signals_leave_out_what_does_not_match(
    stores: StoreHarness, other: IncidentSignal
) -> None:
    await stores.ports.record_writes.add_signal(signal("CALL-1"))
    await stores.ports.record_writes.add_signal(other)

    assert await recent(stores) == (signal("CALL-1"),)


async def test_signal_reported_again_by_the_same_call_counts_once(stores: StoreHarness) -> None:
    await stores.ports.record_writes.add_signal(signal("CALL-1"))
    await stores.ports.record_writes.add_signal(signal("CALL-1", affected_count=5))

    assert [found.affected_count for found in await recent(stores)] == [5]


async def test_records_that_are_down_raise_store_unavailable(stores: StoreHarness) -> None:
    stores.go_down()

    with pytest.raises(StoreUnavailable):
        await stores.ports.records.steps_for(CALL)
