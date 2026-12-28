"""A note on a ticket (DESK-RECORDS-2026 section 1, DESK-ACCESS-2026 sections 2 and 5)."""

from dataclasses import dataclass

from deskagent.contracts import CriticCode, Need, NoteAction, Ticket
from deskagent.domain.critic.case import agreed, failed, read_back
from deskagent.domain.critic.config import CriticConfig


@dataclass(frozen=True)
class NoteRecords:
    ticket: Ticket
    # Needed only when the caller did not give the ticket's number.
    requester_number: str | None = None
    listed: tuple[Ticket, ...] = ()  # the requester's tickets


def check_note(
    action: NoteAction, need: Need, text: str, records: NoteRecords, config: CriticConfig
) -> tuple[CriticCode, ...]:
    deadline = need.deadline
    kept = deadline is None or (read_back(deadline) is not None and deadline.value in text)
    return failed(
        (_is_the_one_meant(action, need, records), CriticCode.WRONG_TARGET),
        (_could_be_no_other(need, records, config), CriticCode.MISSING_EVIDENCE),
        (records.ticket.state in config.open_states, CriticCode.POLICY_MISMATCH),
        (kept, CriticCode.WRONG_FIELDS),
    )


def _is_the_one_meant(action: NoteAction, need: Need, records: NoteRecords) -> bool:
    """By its number, or else by the person and the workspace or service the caller named."""
    if need.ticket_ref is not None:
        return agreed(need.ticket_ref) == action.ticket_ref
    if need.principal is not None and agreed(need.principal) != records.requester_number:
        return False
    named = _named(need)
    return named is None or records.ticket.subject_id == named


def _could_be_no_other(need: Need, records: NoteRecords, config: CriticConfig) -> bool:
    """A workspace can have several open tickets, so naming one is not enough by itself. The
    caller is then asked for the number (VOI-20)."""
    if need.ticket_ref is not None:
        return True
    if _only_heard(need):
        return False
    named = _named(need)
    return not any(
        held.ticket_ref != records.ticket.ticket_ref
        and held.state in config.open_states
        and (named is None or held.subject_id == named)
        for held in records.listed
    )


def _only_heard(need: Need) -> bool:
    """What the ticket is about was said and not agreed to, which is not the same as not said.
    A workspace says more than its service, so an agreed one is enough."""
    if need.resource is not None:
        return agreed(need.resource) is None
    return need.service is not None and agreed(need.service) is None


def _named(need: Need) -> str | None:
    """The workspace says more than its service, so the service counts only when no workspace was
    given. Triage finds the ticket the same way."""
    if need.resource is not None:
        return agreed(need.resource)
    return agreed(need.service)
