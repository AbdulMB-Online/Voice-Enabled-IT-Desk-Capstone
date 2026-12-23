"""Who may read or change which record: DESK-AUTH-2026 sections 3 to 5.

The one place these rules live. The caller is the employee the service verified on this call,
or None. The guard gateway applies the answer to every private request.
"""

from enum import StrEnum

from deskagent.contracts import Contract, EmployeeId


class Authority(StrEnum):
    ALLOWED = "allowed"
    NOT_VERIFIED = "not_verified"
    NOT_AUTHORIZED = "not_authorized"
    UNKNOWN = "unknown"  # what we need to decide is missing, so the answer is no


class TicketRequester(Contract):
    """The requester's own directory record. Delegation is one step, never a chain."""

    employee_id: EmployeeId
    delegates: tuple[EmployeeId, ...]


def for_ticket(
    caller: EmployeeId | None, requester_id: EmployeeId, requester: TicketRequester | None
) -> Authority:
    """Read a ticket or add a note: its requester, or a delegate they registered."""
    if caller is None:
        return Authority.NOT_VERIFIED
    if caller == requester_id:
        return Authority.ALLOWED
    if requester is None or requester.employee_id != requester_id:
        return Authority.UNKNOWN
    return Authority.ALLOWED if caller in requester.delegates else Authority.NOT_AUTHORIZED


def for_own_record(caller: EmployeeId | None, employee_id: EmployeeId) -> Authority:
    """Entitlements and devices: the caller's own, with no delegates."""
    if caller is None:
        return Authority.NOT_VERIFIED
    return Authority.ALLOWED if caller == employee_id else Authority.NOT_AUTHORIZED


def for_new_ticket(caller: EmployeeId | None, requester_id: EmployeeId) -> Authority:
    """A delegate may not submit a request for someone else."""
    return for_own_record(caller, requester_id)


def for_incident_write(caller: EmployeeId | None) -> Authority:
    return Authority.NOT_VERIFIED if caller is None else Authority.ALLOWED
