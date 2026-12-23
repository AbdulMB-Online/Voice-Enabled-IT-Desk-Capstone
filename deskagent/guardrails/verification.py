"""Counts pushes and remembers who the service verified: DESK-AUTH-2026 section 2.

One per call. Nothing here waits, so reserving an attempt cannot be interrupted.
"""

from enum import StrEnum

from deskagent.contracts import BlockReason, EmployeeId
from deskagent.ports import Blocked

ATTEMPTS_ALLOWED = 2


class PushOutcome(StrEnum):
    APPROVED = "approved"
    DENIED = "denied"
    UNAVAILABLE = "unavailable"  # the identity service said it could not send the push
    NOT_SENT = "not_sent"  # the request never left, so it uses no attempt
    UNKNOWN = "unknown"  # sent, but the answer was lost


_FINAL = {
    PushOutcome.DENIED: BlockReason.VERIFICATION_DENIED,
    PushOutcome.UNKNOWN: BlockReason.VERIFICATION_UNKNOWN,
}


class VerificationGuard:
    def __init__(self) -> None:
        self._verified: EmployeeId | None = None
        self._waiting_for: EmployeeId | None = None
        self._asked: EmployeeId | None = None
        self._last: PushOutcome | None = None
        self._attempts = 0

    @property
    def verified(self) -> EmployeeId | None:
        return self._verified

    def signed_in(self, employee_id: EmployeeId) -> None:
        """The service started the call with this employee signed in to the app."""
        self._verified = employee_id

    def reserve(self, employee_id: EmployeeId) -> None:
        """Call before sending a push. Settle it with what came back."""
        if self._verified is not None:
            raise Blocked(BlockReason.ALREADY_VERIFIED)
        if self._waiting_for is not None:
            raise Blocked(BlockReason.VERIFICATION_IN_PROGRESS)
        if self._last in _FINAL:
            raise Blocked(_FINAL[self._last])
        another_person = self._asked is not None and self._asked != employee_id
        if self._attempts >= ATTEMPTS_ALLOWED or another_person:
            raise Blocked(BlockReason.VERIFICATION_LIMIT)
        self._waiting_for = employee_id

    def settle(self, outcome: PushOutcome) -> None:
        employee_id, self._waiting_for = self._waiting_for, None
        if employee_id is None:
            raise RuntimeError("no push is waiting for an answer")
        if outcome is PushOutcome.NOT_SENT:
            return
        self._attempts += 1
        self._asked = employee_id
        self._last = outcome
        if outcome is PushOutcome.APPROVED:
            self._verified = employee_id

    def status_names(self, employee_id: EmployeeId | None) -> None:
        """Who the service says is verified. Settles a lost answer, and only that."""
        if self._last is PushOutcome.UNKNOWN and employee_id == self._asked:
            self._verified = employee_id
