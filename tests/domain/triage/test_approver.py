"""DESK-ACCESS-2026 section 1: the owner approves, or the delegate approver when they are away."""

from datetime import date

import pytest

from deskagent.contracts import Employee, EmployeeId, OutOfOffice
from deskagent.domain.triage.approver import choose_approver

OWNER, COVER = EmployeeId("EMP-1"), EmployeeId("EMP-9")


def owner(leave: OutOfOffice | None) -> Employee:
    return Employee.model_validate(
        {
            "employee_id": OWNER,
            "employee_number": "E1",
            "name": "Owner",
            "site_id": "SITE-1",
            "building_id": "BLD-1",
            "department": "d",
            "title": "t",
            "out_of_office": leave.model_dump(by_alias=True, mode="json") if leave else None,
        }
    )


def leave(start: str, end: str, cover: EmployeeId | None = COVER) -> OutOfOffice:
    return OutOfOffice.model_validate({"from": start, "to": end, "delegate_approver": cover})


CALL = date(2026, 11, 9)


def test_choose_approver_with_no_leave_is_the_owner() -> None:
    assert choose_approver(owner(None), CALL) == OWNER


@pytest.mark.parametrize(
    ("start", "end"),
    [("2026-11-01", "2026-11-20"), ("2026-11-09", "2026-11-17"), ("2026-11-01", "2026-11-09")],
    ids=["inside", "leave starts today", "leave ends today"],
)
def test_choose_approver_on_a_day_of_leave_is_the_delegate_approver(start: str, end: str) -> None:
    assert choose_approver(owner(leave(start, end)), CALL) == COVER


@pytest.mark.parametrize(
    ("start", "end"),
    [("2026-11-10", "2026-11-17"), ("2026-10-01", "2026-11-08")],
    ids=["not gone yet", "already back"],
)
def test_choose_approver_outside_the_leave_is_the_owner(start: str, end: str) -> None:
    assert choose_approver(owner(leave(start, end)), CALL) == OWNER


def test_choose_approver_on_leave_with_no_delegate_approver_stays_the_owner() -> None:
    assert choose_approver(owner(leave("2026-11-01", "2026-11-20", None)), CALL) == OWNER
