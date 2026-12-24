"""Verifies a phone caller with a push to their registered device (VOI-15).

DESK-AUTH-2026 section 2. The gateway counts the pushes and blocks a forbidden one. This decides
what to send and what each answer means. Who may read which record is `domain/authority.py`.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol, TypeVar

from deskagent.contracts import (
    Agent,
    CallContext,
    CallFacts,
    DetailStatus,
    EmployeeId,
    IdentityResult,
    PushResult,
    Verification,
)
from deskagent.ports import (
    AgentPorts,
    AttemptLimitReached,
    IdentityUnavailable,
    NotFound,
    PortError,
    ServiceUnreachable,
    VerificationOutcomeUnknown,
)

ReplyT = TypeVar("ReplyT")
Wait = Callable[[float], Awaitable[None]]  # seconds

_AGREED = frozenset({DetailStatus.CONFIRMED, DetailStatus.KEYED})
_ATTEMPTS = 2  # DESK-AUTH-2026 section 2, so not a setting


@dataclass(frozen=True)
class Pauses:
    exactly: Wait
    up_to: Wait  # a random part of it, so that calls do not all come back at once


class Limits(Protocol):
    """The `identity` settings."""

    @property
    def retry_wait_seconds(self) -> float: ...
    @property
    def tries_when_unreachable(self) -> int: ...
    @property
    def unreachable_wait_seconds(self) -> float: ...


class Identity:
    """One per call, and asked once."""

    def __init__(self, ports: AgentPorts, pauses: Pauses, limits: Limits) -> None:
        self._ports = ports
        self._pauses = pauses
        self._limits = limits

    async def identify(self, facts: CallFacts) -> IdentityResult:
        """Raises a PortError only if the directory cannot be read or a guard says no."""
        context = CallContext(call_id=facts.call_id, client=Agent.IDENTITY)
        number = facts.employee_number
        if number is None or number.status not in _AGREED:
            return _not_shown(Verification.NOT_VERIFIED, attempts=0)
        spoken = number.value
        employee = await self._reached(
            lambda: self._ports.directory.find_by_number(context, spoken)
        )
        if employee is None:  # the service would count a push for nobody as an attempt
            return _not_shown(Verification.NOT_VERIFIED, attempts=0)
        return await self._verify(context, employee.employee_id)

    async def _verify(self, context: CallContext, employee_id: EmployeeId) -> IdentityResult:
        """Attempts again only after an outage. Every other answer is final."""
        for attempt in range(1, _ATTEMPTS + 1):
            if attempt > 1:
                await self._pauses.exactly(self._limits.retry_wait_seconds)
            try:
                reply = await self._reached(
                    lambda: self._ports.identity.verify(context, employee_id)
                )
            except ServiceUnreachable:
                return _not_shown(Verification.UNAVAILABLE, attempt - 1)
            except IdentityUnavailable:
                continue
            except VerificationOutcomeUnknown:
                return await self._settled_by_status(employee_id, attempt)
            except AttemptLimitReached:
                return _not_shown(Verification.UNAVAILABLE, attempt)
            except NotFound:
                return _not_shown(Verification.NOT_VERIFIED, attempt)
            if reply.result is PushResult.APPROVED:
                return _shown(employee_id, attempt)
            return _not_shown(Verification.DENIED, attempt)
        return _not_shown(Verification.UNAVAILABLE, _ATTEMPTS)

    async def _settled_by_status(self, employee_id: EmployeeId, attempts: int) -> IdentityResult:
        """The push may have been denied, so it is never sent again."""
        try:
            status = await self._reached(self._ports.status.status)
        except PortError:
            return _not_shown(Verification.UNAVAILABLE, attempts)
        if status.verified_employee_id == employee_id:
            return _shown(employee_id, attempts)
        return _not_shown(Verification.UNAVAILABLE, attempts)

    async def _reached(self, request: Callable[[], Awaitable[ReplyT]]) -> ReplyT:
        """Asks again only when the service was not reached: a failed read, or a push that never
        left. A push that may have arrived has another error, so it is not repeated here."""
        for failures in range(self._limits.tries_when_unreachable - 1):
            try:
                return await request()
            except ServiceUnreachable:
                await self._pauses.up_to(self._limits.unreachable_wait_seconds * 2**failures)
        return await request()


def _shown(employee_id: EmployeeId, attempts: int) -> IdentityResult:
    return IdentityResult(
        verification=Verification.VERIFIED_PUSH, employee_id=employee_id, attempts=attempts
    )


def _not_shown(verification: Verification, attempts: int) -> IdentityResult:
    return IdentityResult(verification=verification, attempts=attempts)
