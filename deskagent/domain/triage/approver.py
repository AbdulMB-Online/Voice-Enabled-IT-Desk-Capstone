"""DESK-ACCESS-2026 section 1: who approves a request for a resource."""

from datetime import date

from deskagent.contracts import Employee, EmployeeId


def choose_approver(owner: Employee, call_date: date) -> EmployeeId:
    """The owner, or their delegate approver on a day of leave. Both ends of the leave count.

    The date is the call's own, never the machine clock. An owner who is away with no delegate
    approver stays the approver.
    """
    leave = owner.out_of_office
    if leave is None or leave.delegate_approver is None:
        return owner.employee_id
    return leave.delegate_approver if leave.start <= call_date <= leave.end else owner.employee_id
