"""Verifies a phone caller with a push to their registered device (VOI-15).

DESK-AUTH-2026 section 2. The gateway counts the pushes and blocks a forbidden one. This decides
what to send and what each answer means. It never waits and never repeats a read: the gateway
waits before a second push, and the service adapter retries reads (VOI-6). Who may read which
record is `domain/authority.py`.
"""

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
    CircuitOpen,
    IdentityUnavailable,
    NotFound,
    PortError,
    ServiceUnreachable,
    VerificationOutcomeUnknown,
)

_AGREED = frozenset({DetailStatus.CONFIRMED, DetailStatus.KEYED})
_ATTEMPTS = 2  # DESK-AUTH-2026 section 2, so not a setting
_RESENDS_WHEN_UNSENT = 1  # in the whole call, for a push that never left


class Identity:
    """One per call. Asked once, or again if the caller spoke before a push could leave."""

    def __init__(self, ports: AgentPorts) -> None:
        self._ports = ports
        self._attempts, self._unsent = 0, 0  # over the whole call

    async def identify(self, facts: CallFacts) -> IdentityResult:
        """Raises a PortError if the directory cannot be read, a guard says no, or the service
        refuses the push with a 400 or a 409. No push follows one."""
        context = CallContext(call_id=facts.call_id, client=Agent.IDENTITY)
        number = facts.employee_number
        if number is None or number.status not in _AGREED:
            return _not_shown(Verification.NOT_VERIFIED, attempts=0)
        employee = await self._ports.directory.find_by_number(context, number.value)
        if employee is None:  # the service would count a push for nobody as an attempt
            return _not_shown(Verification.NOT_VERIFIED, attempts=0)
        return await self._verify(context, employee.employee_id)

    async def _verify(self, context: CallContext, employee_id: EmployeeId) -> IdentityResult:
        """Asks again only after an outage. Every other answer is final. The gateway waits first."""
        while self._attempts < _ATTEMPTS:
            try:
                reply = await self._ports.identity.verify(context, employee_id)
            except CircuitOpen:
                break  # the breaker held it back, and would again
            except ServiceUnreachable:  # it never left, so it uses no attempt
                self._unsent += 1
                if self._unsent > _RESENDS_WHEN_UNSENT:
                    break
                continue
            except IdentityUnavailable:
                self._attempts += 1
                continue
            except VerificationOutcomeUnknown:
                return await self._settled_by_status(employee_id, self._attempts + 1)
            except AttemptLimitReached:
                return _not_shown(Verification.UNAVAILABLE, self._attempts + 1)
            except NotFound:
                return _not_shown(Verification.NOT_VERIFIED, self._attempts + 1)
            if reply.result is PushResult.APPROVED:
                return _shown(employee_id, self._attempts + 1)
            return _not_shown(Verification.DENIED, self._attempts + 1)
        return _not_shown(Verification.UNAVAILABLE, self._attempts)

    async def _settled_by_status(self, employee_id: EmployeeId, attempts: int) -> IdentityResult:
        """The push may have been denied, so it is never sent again."""
        try:
            status = await self._ports.status.status()
        except PortError:
            return _not_shown(Verification.UNAVAILABLE, attempts)
        if status.verified_employee_id == employee_id:
            return _shown(employee_id, attempts)
        return _not_shown(Verification.UNAVAILABLE, attempts)


def _shown(employee_id: EmployeeId, attempts: int) -> IdentityResult:
    return IdentityResult(
        verification=Verification.VERIFIED_PUSH, employee_id=employee_id, attempts=attempts
    )


def _not_shown(verification: Verification, attempts: int) -> IdentityResult:
    return IdentityResult(verification=verification, attempts=attempts)
