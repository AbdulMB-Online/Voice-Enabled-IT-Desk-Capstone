"""Verification. A call allows two attempts, and an outage uses one up."""

from typing import Protocol

from deskagent.contracts import CallContext, EmployeeId, VerificationReply


class IdentityVerifier(Protocol):
    async def verify(self, context: CallContext, employee_id: EmployeeId) -> VerificationReply: ...
