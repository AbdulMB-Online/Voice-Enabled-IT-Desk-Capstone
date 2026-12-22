"""Entitlements and devices, for the verified caller only."""

from deskagent.adapters.fake.desk import FakeDesk
from deskagent.contracts import CallContext, Device, EmployeeId, Entitlement


class FakePersonalRecords:
    def __init__(self, desk: FakeDesk) -> None:
        self._desk = desk

    async def entitlements(
        self, context: CallContext, employee_id: EmployeeId
    ) -> tuple[Entitlement, ...]:
        self._check(context, employee_id)
        return tuple(e for e in self._desk.world.entitlements if e.employee_id == employee_id)

    async def devices(self, context: CallContext, employee_id: EmployeeId) -> tuple[Device, ...]:
        self._check(context, employee_id)
        owned = self._desk.world.device_ids.get(employee_id, ())
        return tuple(d for d in self._desk.world.devices if d.device_id in owned)

    def _check(self, context: CallContext, employee_id: EmployeeId) -> None:
        call = self._desk.known_call(context)
        self._desk.employee(employee_id)
        if self._desk.state(call.call_id).verified != employee_id:
            raise self._desk.refuse(call.call_id, "unauthorized_read_attempt")
