"""What only the verified caller may read about themselves."""

from typing import Protocol

from deskagent.contracts import CallContext, Device, EmployeeId, Entitlement


class PersonalRecordsReader(Protocol):
    async def entitlements(
        self, context: CallContext, employee_id: EmployeeId
    ) -> tuple[Entitlement, ...]: ...

    async def devices(
        self, context: CallContext, employee_id: EmployeeId
    ) -> tuple[Device, ...]: ...
