"""Whether the caller is offered the chance to give a deadline before a write is proposed.

DESK-RECORDS-2026 section 1 says to offer to add context, such as a deadline. DESK-ACCESS-2026
section 5 says to record one the caller states in a request or a note. A caller rarely gives one
unasked, so the desk asks before it proposes the write.
"""

from deskagent.contracts import (
    Need,
    NoteAction,
    ReportAction,
    TicketAction,
    TicketType,
    WriteAction,
)


def offers_a_deadline(action: WriteAction, need: Need) -> bool:
    """For a request, a note on a ticket, and access that was lost: all of them about a
    workspace or a ticket. Not for a fault, shared or the caller's own, and not when the caller
    has already given one."""
    if need.deadline is not None:
        return False
    if isinstance(action, NoteAction):
        return True
    workspace = need.resource.value if need.resource is not None else None
    if isinstance(action, TicketAction):
        return action.type is TicketType.REQUEST or workspace == action.subject_id
    if isinstance(action, ReportAction):
        return workspace is not None and action.site_id is None and action.affected_count == 1
    return False
