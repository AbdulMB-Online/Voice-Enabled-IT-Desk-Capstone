from deskagent.adapters.mock_service.client import ServiceClient
from deskagent.contracts import CallContext, Device, EmployeeId, Entitlement
from deskagent.contracts.service_records import Record


class _Entitlements(Record):
    entitlements: tuple[Entitlement, ...]


class _Devices(Record):
    devices: tuple[Device, ...]


class ServicePersonalRecords:
    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    async def entitlements(
        self, context: CallContext, employee_id: EmployeeId
    ) -> tuple[Entitlement, ...]:
        found = await self._client.get(
            context, _Entitlements, "employees", employee_id, "entitlements"
        )
        return found.entitlements

    async def devices(self, context: CallContext, employee_id: EmployeeId) -> tuple[Device, ...]:
        found = await self._client.get(context, _Devices, "employees", employee_id, "devices")
        return found.devices
