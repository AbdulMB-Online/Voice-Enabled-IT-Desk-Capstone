"""Employees, as the directory shows them."""

from typing import Protocol

from deskagent.contracts import (
    Employee,
    EmployeeId,
    EmployeeMatches,
    EmployeeNumber,
    RequestContext,
)


class DirectoryReader(Protocol):
    async def find_by_number(
        self, context: RequestContext, number: EmployeeNumber
    ) -> Employee | None: ...

    async def search_by_name(self, context: RequestContext, name: str) -> EmployeeMatches: ...

    async def employee(self, context: RequestContext, employee_id: EmployeeId) -> Employee: ...
