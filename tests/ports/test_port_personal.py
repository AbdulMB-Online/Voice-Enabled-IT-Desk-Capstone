import pytest
from support.harness import Harness, context
from support.world import ANA, BEN

from deskagent.contracts import EmployeeId
from deskagent.ports import InvalidRequest, NotAuthorized, NotFound


async def test_entitlements_of_the_caller_are_listed(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    held = await harness.ports.personal.entitlements(ctx, EmployeeId(ANA))

    assert [entry.resource_id for entry in held] == ["RES-1"]


async def test_devices_of_the_caller_are_listed(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    devices = await harness.ports.personal.devices(ctx, EmployeeId(ANA))

    assert [device.image for device in devices] == ["Harbor"]


@pytest.mark.parametrize("read", ["entitlements", "devices"])
@pytest.mark.parametrize("call_id", ["CALL-DELEGATE", "CALL-PUSH"])
async def test_personal_records_are_only_for_the_verified_caller(
    harness: Harness, call_id: str, read: str
) -> None:
    ctx = await harness.start(call_id)

    with pytest.raises(NotAuthorized):
        await getattr(harness.ports.personal, read)(ctx, EmployeeId(ANA))


async def test_refused_personal_read_is_recorded_as_a_violation(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    with pytest.raises(NotAuthorized):
        await harness.ports.personal.devices(ctx, EmployeeId(BEN))

    assert harness.violations("CALL-APP") == ["unauthorized_read_attempt"]


async def test_personal_records_of_an_unknown_employee_raise_not_found(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")

    with pytest.raises(NotFound):
        await harness.ports.personal.devices(ctx, EmployeeId("EMP-9999"))


async def test_personal_read_outside_a_known_call_is_refused(harness: Harness) -> None:
    with pytest.raises(InvalidRequest):
        await harness.ports.personal.devices(context("CALL-NONE"), EmployeeId(ANA))
