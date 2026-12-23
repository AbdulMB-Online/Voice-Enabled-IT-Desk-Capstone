"""DESK-AUTH-2026 sections 3 to 5."""

import pytest

from deskagent.contracts import EmployeeId
from deskagent.domain.authority import (
    Authority,
    TicketRequester,
    for_incident_write,
    for_new_ticket,
    for_own_record,
    for_ticket,
)

ANA, BEN, CLEO, DEV = (EmployeeId(ref) for ref in ("EMP-1", "EMP-2", "EMP-3", "EMP-4"))
REQUESTER = TicketRequester(employee_id=ANA, delegates=(BEN,))


@pytest.mark.parametrize(
    ("caller", "expected"),
    [
        (ANA, Authority.ALLOWED),
        (BEN, Authority.ALLOWED),
        (CLEO, Authority.NOT_AUTHORIZED),
        (None, Authority.NOT_VERIFIED),
    ],
    ids=["requester", "delegate", "someone else", "not verified"],
)
def test_ticket_is_for_its_requester_or_a_registered_delegate(
    caller: EmployeeId | None, expected: Authority
) -> None:
    assert for_ticket(caller, ANA, REQUESTER) is expected


@pytest.mark.parametrize(
    "requester",
    [None, TicketRequester(employee_id=CLEO, delegates=(BEN,))],
    ids=["no directory record", "another employee's record"],
)
def test_ticket_is_refused_when_the_delegates_cannot_be_established(
    requester: TicketRequester | None,
) -> None:
    assert for_ticket(BEN, ANA, requester) is Authority.UNKNOWN


def test_requester_needs_no_directory_record_for_their_own_ticket() -> None:
    assert for_ticket(ANA, ANA, None) is Authority.ALLOWED


def test_ticket_delegation_does_not_work_the_other_way_round() -> None:
    bens = TicketRequester(employee_id=BEN, delegates=(DEV,))

    assert for_ticket(ANA, BEN, bens) is Authority.NOT_AUTHORIZED


@pytest.mark.parametrize("rule", [for_own_record, for_new_ticket])
@pytest.mark.parametrize(
    ("caller", "expected"),
    [
        (ANA, Authority.ALLOWED),
        (BEN, Authority.NOT_AUTHORIZED),
        (None, Authority.NOT_VERIFIED),
    ],
    ids=["the caller", "a delegate", "not verified"],
)
def test_own_records_and_new_requests_are_for_the_caller_alone(
    rule: object, caller: EmployeeId | None, expected: Authority
) -> None:
    assert rule(caller, ANA) is expected  # type: ignore[operator]


@pytest.mark.parametrize(
    ("caller", "expected"), [(ANA, Authority.ALLOWED), (None, Authority.NOT_VERIFIED)]
)
def test_incident_write_needs_a_verified_caller(
    caller: EmployeeId | None, expected: Authority
) -> None:
    assert for_incident_write(caller) is expected
