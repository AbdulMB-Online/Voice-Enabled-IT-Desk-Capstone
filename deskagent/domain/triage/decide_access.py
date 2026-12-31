"""DESK-ACCESS-2026: a new request, a note on an open one, or a handoff."""

from datetime import date

from deskagent.contracts import (
    AccessLevel,
    CaseType,
    ClockTime,
    Contract,
    Count,
    Decision,
    DetailWanted,
    Employee,
    EmployeeId,
    Entitlement,
    NeedMore,
    NoteAction,
    Outcome,
    Proceed,
    Resource,
    Slot,
    Ticket,
    TicketAction,
    TicketStatus,
    TicketType,
)
from deskagent.domain.removal import WhoDecided
from deskagent.domain.triage.access_history import AccessHistory, History, classify_history
from deskagent.domain.triage.approver import choose_approver
from deskagent.domain.triage.config import TriageConfig
from deskagent.domain.triage.open_request import find_open_request
from deskagent.domain.triage.rules import cannot_decide, cite
from deskagent.policy.book import BlockedRule, PolicyBook


class AccessCase(Contract):
    """What an access decision needs, already read. `declined` is the caller's no to a note."""

    need_number: Count
    facts_revision: Count
    caller: EmployeeId
    resource: Resource
    owner: Employee
    entitlements: tuple[Entitlement, ...]
    tickets: tuple[Ticket, ...]
    level: AccessLevel | None
    deadline: ClockTime | None
    call_date: date
    declined: bool
    who_decided: WhoDecided = WhoDecided.UNCLEAR  # a removal, if a model had to read the reason


def decide_access(case: AccessCase, book: PolicyBook, config: TriageConfig) -> Decision:
    history = classify_history(
        case.entitlements,
        case.resource.resource_id,
        config.no_decision_markers,
        config.owner_decision_markers,
        config.job_markers,
        case.who_decided,
    )
    if _cannot_be_a_request(history, case.level):
        return _hand_off(case, book)
    if case.level is None or case.level not in case.resource.access_levels:
        return NeedMore(
            need_number=case.need_number,
            facts_revision=case.facts_revision,
            wanted=DetailWanted(slot=Slot.ACCESS_LEVEL),
        )
    open_request = find_open_request(
        case.tickets, case.caller, case.resource.resource_id, config.open_states
    )
    if open_request is not None:
        return _note_on(case, book, open_request)
    return _new_request(case, book, config, history, case.level)


def _cannot_be_a_request(history: AccessHistory, level: AccessLevel | None) -> bool:
    """A loss is an incident (a later ticket), and what we cannot read is not guessed."""
    if history.history in (History.LOST, History.UNCLEAR):
        return True
    return history.history is History.HELD and history.level == level


def _hand_off(case: AccessCase, book: PolicyBook) -> Decision:
    return cannot_decide(book, CaseType.SERVICE_REQUEST, case.need_number, case.facts_revision)


def _note_on(case: AccessCase, book: PolicyBook, existing: Ticket) -> Decision:
    declined = case.declined
    ids = (
        ("access.2", "records.1")
        if declined
        else ("access.2", *(("access.5",) * bool(case.deadline)))
    )
    rules = cite(book, ids)
    if isinstance(rules, BlockedRule):
        return _hand_off(case, book)
    return Proceed(
        need_number=case.need_number,
        facts_revision=case.facts_revision,
        outcome=Outcome.STATUS_ONLY if declined else Outcome.UPDATE_EXISTING,
        case_type=CaseType.SERVICE_REQUEST,
        write=None if declined else NoteAction(ticket_ref=existing.ticket_ref),
        next_owner=existing.assignee_group,
        reference=existing.ticket_ref,
        service_id=case.resource.resource_id,
        ticket_status=TicketStatus(
            ticket_ref=existing.ticket_ref,
            state=existing.state,
            owner=existing.assignee_group,
        ),
        rules=rules,
    )


def _new_request(
    case: AccessCase,
    book: PolicyBook,
    config: TriageConfig,
    history: AccessHistory,
    level: AccessLevel,
) -> Decision:
    ids = ("access.1", *_history_rule(history.history), *(("access.5",) if case.deadline else ()))
    rules = cite(book, ids)
    if isinstance(rules, BlockedRule):
        return _hand_off(case, book)
    return Proceed(
        need_number=case.need_number,
        facts_revision=case.facts_revision,
        outcome=Outcome.NEW_REQUEST,
        case_type=CaseType.SERVICE_REQUEST,
        write=TicketAction(
            type=TicketType.REQUEST,
            requester_id=case.caller,
            subject_id=case.resource.resource_id,
            assignee_group=config.access_group,
            access_level=level,
            approver_id=choose_approver(case.owner, case.call_date),
            deadline=case.deadline,
        ),
        next_owner=config.access_group,
        service_id=case.resource.resource_id,
        rules=rules,
    )


def _history_rule(history: History) -> tuple[str, ...]:
    """Prior access is decided from the entitlements, so say which section decided it."""
    if history is History.NEVER_HELD:
        return ("access.3",)
    if history is History.OWNER_REMOVED:
        return ("access.4",)
    return ()
