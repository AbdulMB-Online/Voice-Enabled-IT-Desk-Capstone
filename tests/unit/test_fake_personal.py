from support.harness import context
from support.loader import load_world
from support.world import ANA, small_dataset

from deskagent.adapters.fake import FakeDesk, fake_ports
from deskagent.contracts import CallId, EmployeeId


async def test_devices_are_in_the_order_the_employee_record_lists_them() -> None:
    data = small_dataset()
    device = next(iter(data["devices"].values()))
    data["devices"] = {ref: {**device, "device_id": ref} for ref in ("DEV-1", "DEV-2")}
    data["employees"][ANA]["device_ids"] = ["DEV-2", "DEV-1"]
    desk = FakeDesk(load_world(data))
    desk.set_caller(CallId("CALL-APP"), EmployeeId(ANA))
    desk.start_call(CallId("CALL-APP"))

    devices = await fake_ports(desk).personal.devices(context("CALL-APP"), EmployeeId(ANA))

    assert [device.device_id for device in devices] == ["DEV-2", "DEV-1"]
