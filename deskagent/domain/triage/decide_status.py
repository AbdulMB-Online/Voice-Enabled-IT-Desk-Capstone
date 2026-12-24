"""DESK-RECORDS-2026 section 1: the ticket's status, then a note only if the caller agrees."""

from deskagent.contracts import (
    CaseType,
    Contract,
    Count,
    Decision,
    NoteAction,
    Outcome,
    Proceed,
    Ticket,
    TicketStatus,
)
from deskagent.domain.triage.config import TriageConfig
from deskagent.domain.triage.rules import cannot_decide, cite
from deskagent.policy.book import BlockedRule, PolicyBook


class StatusCase(Contract):
    """A ticket the caller may read. `declined` is the caller's no to the note."""

    need_number: Count
    facts_revision: Count
    ticket: Ticket
    by_delegate: bool
    declined: bool


def decide_status(case: StatusCase, book: PolicyBook, config: TriageConfig) -> Decision:
    rules = cite(book, ("records.1", "auth.5") if case.by_delegate else ("records.1",))
    if isinstance(rules, BlockedRule):
        return cannot_decide(book, CaseType.STATUS_FOLLOWUP, case.need_number, case.facts_revision)
    # A ticket that is not waiting any more, or in a state we do not know, takes no note.
    takes_note = case.ticket.state in config.open_states and not case.declined
    return Proceed(
        need_number=case.need_number,
        facts_revision=case.facts_revision,
        outcome=Outcome.UPDATE_EXISTING if takes_note else Outcome.STATUS_ONLY,
        case_type=CaseType.STATUS_FOLLOWUP,
        write=NoteAction(ticket_ref=case.ticket.ticket_ref) if takes_note else None,
        next_owner=case.ticket.assignee_group,
        reference=case.ticket.ticket_ref,
        service_id=case.ticket.subject_id,
        ticket_status=TicketStatus(
            ticket_ref=case.ticket.ticket_ref,
            state=case.ticket.state,
            owner=case.ticket.assignee_group,
        ),
        rules=rules,
    )
