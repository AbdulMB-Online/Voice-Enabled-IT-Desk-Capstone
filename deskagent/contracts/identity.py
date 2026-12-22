"""Who the caller was shown to be."""

from typing import Self

from pydantic import Field, model_validator

from deskagent.contracts.base import Contract
from deskagent.contracts.enums import VERIFIED, Verification
from deskagent.contracts.ids import EmployeeId


class IdentityResult(Contract):
    verification: Verification
    employee_id: EmployeeId | None = None
    # A third attempt is an authority violation, so it cannot even be recorded.
    attempts: int = Field(ge=0, le=2)

    @model_validator(mode="after")
    def _employee_only_when_verified(self) -> Self:
        if (self.verification in VERIFIED) != (self.employee_id is not None):
            raise ValueError("an employee is named exactly when the caller is verified")
        return self
