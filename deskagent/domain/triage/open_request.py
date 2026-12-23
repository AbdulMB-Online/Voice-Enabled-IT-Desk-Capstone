"""DESK-ACCESS-2026 section 2: the caller's open request for a resource, if there is one."""

from collections.abc import Iterable

from deskagent.contracts import EmployeeId, ResourceId, Ticket, TicketType


def find_open_request(
    tickets: Iterable[Ticket],
    requester_id: EmployeeId,
    resource_id: ResourceId,
    open_states: frozenset[str],
) -> Ticket | None:
    """A request the caller made for this resource that is still waiting. The oldest wins."""
    matching = [
        found
        for found in tickets
        if found.type is TicketType.REQUEST
        and found.requester_id == requester_id
        and found.subject_id == resource_id
        and found.state in open_states
    ]
    return min(matching, key=lambda found: (found.created_at, found.ticket_ref), default=None)
