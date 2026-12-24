"""DESK-ACCESS-2026 section 2: an open request for the same resource gets a note, not a copy."""

from datetime import datetime

import pytest

from deskagent.contracts import EmployeeId, ResourceId, Ticket, TicketType
from deskagent.domain.triage.open_request import find_open_request

ANA, BEN = EmployeeId("EMP-1"), EmployeeId("EMP-2")
RES, OTHER = ResourceId("RES-1"), ResourceId("RES-2")
OPEN = frozenset({"pending_owner", "in_fulfillment"})


def ticket(
    ref: str = "IT-1",
    *,
    state: str = "pending_owner",
    requester: EmployeeId = ANA,
    subject: ResourceId = RES,
    type_: TicketType = TicketType.REQUEST,
) -> Ticket:
    return Ticket.model_validate(
        {
            "ticket_ref": ref,
            "type": type_,
            "requester_id": requester,
            "subject_id": subject,
            "state": state,
            "assignee_group": "GRP-ACCESS",
            "created_at": datetime(2026, 8, 1, 9, 0),
            "summary": "s",
        }
    )


@pytest.mark.parametrize("state", ["pending_owner", "in_fulfillment"])
def test_find_open_request_in_an_open_state_is_found(state: str) -> None:
    assert find_open_request((ticket(state=state),), ANA, RES, OPEN) == ticket(state=state)


@pytest.mark.parametrize("state", ["fulfilled", "closed", "rejected"])
def test_find_open_request_in_a_finished_state_is_not_found(state: str) -> None:
    assert find_open_request((ticket(state=state),), ANA, RES, OPEN) is None


def test_find_open_request_for_another_resource_is_not_found() -> None:
    assert find_open_request((ticket(subject=OTHER),), ANA, RES, OPEN) is None


def test_find_open_request_for_another_requester_is_not_found() -> None:
    assert find_open_request((ticket(requester=BEN),), ANA, RES, OPEN) is None


def test_find_open_request_that_is_an_incident_is_not_found() -> None:
    assert find_open_request((ticket(type_=TicketType.INCIDENT),), ANA, RES, OPEN) is None


def test_find_open_request_among_several_takes_the_earliest_reference() -> None:
    tickets = (ticket("IT-9"), ticket("IT-3"))

    assert find_open_request(tickets, ANA, RES, OPEN) == ticket("IT-3")


def test_find_open_request_with_no_open_states_never_finds() -> None:
    assert find_open_request((ticket(),), ANA, RES, frozenset()) is None
