"""What a record says. Only confirmed details and record IDs, none of the caller's words.

VOI-24 replaces this with the full summary.
"""

from deskagent.contracts import (
    IncidentAction,
    NoteAction,
    ReportAction,
    TicketAction,
    TicketState,
    TicketType,
    WriteAction,
)

_PLAIN = {
    "note": "Added by the voice desk at the caller's request.",
    "ticket": "Made on the voice desk at the caller's request.",
    "incident": "Shared problem reported on the voice desk.",
    "report": "Further report of this problem from the voice desk.",
}


def record_text(action: WriteAction, deadline: str | None = None) -> str:
    """The deadline is the need's. A ticket carries its own in the action."""
    if isinstance(action, NoteAction):
        said = f"Voice desk note on {action.ticket_ref}. The caller asked for this to be added."
        return said + _needed_by(deadline)
    if isinstance(action, TicketAction):
        return _ticket_text(action)
    if isinstance(action, IncidentAction):
        where = f"{action.service_id} at {action.site_id}"
        return f"Shared problem with {where}. People affected: {action.affected_count}."
    if isinstance(action, ReportAction):
        said = f"Report added to {action.incident_ref}. People affected: {action.affected_count}."
        return said + _needed_by(deadline)
    raise ValueError("a handoff has no record text")


def plain_text(action: WriteAction, deadline: str | None = None) -> str:
    """For when the fuller text is blocked: no name, and no number but the caller's deadline."""
    return _PLAIN[action.kind] + _needed_by(deadline)


def _ticket_text(action: TicketAction) -> str:
    if action.type is TicketType.REQUEST:
        said = f"Request for {action.access_level} access to {action.subject_id}."
    else:
        said = f"Problem with {action.subject_id} reported on the voice desk."
    if action.article_id is not None:
        said += f" Article used: {action.article_id}."
    if action.state is TicketState.RESOLVED_FIRST_CONTACT:
        said += " Resolved on the call."
    elif action.article_id is not None:  # opened with an article only once every step failed
        said += " All its steps were tried and the problem remains."
    return said + _needed_by(action.deadline)


def _needed_by(deadline: str | None) -> str:
    return f" Needed by {deadline}." if deadline else ""
