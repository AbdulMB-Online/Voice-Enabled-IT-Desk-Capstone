"""DESK-TRIAGE-2026 section 5: a problem only the caller has.

One article step at a time, then a ticket that records how it ended.
"""

from collections.abc import Sequence

from deskagent.contracts import (
    Article,
    AttemptResult,
    CaseType,
    ClockTime,
    Contract,
    Count,
    Decision,
    EmployeeId,
    HandoffReason,
    NeedMore,
    NoteAction,
    Outcome,
    Proceed,
    Service,
    StepTried,
    StepWanted,
    Ticket,
    TicketAction,
    TicketState,
    TicketStatus,
    TicketType,
)
from deskagent.domain.triage.articles import steps_of
from deskagent.domain.triage.config import TriageConfig
from deskagent.domain.triage.rules import cannot_decide, cite, hand_off
from deskagent.policy.book import BlockedRule, PolicyBook


class SelfHelpCase(Contract):
    """What the decision needs, already read."""

    need_number: Count
    facts_revision: Count
    caller: EmployeeId
    service: Service
    article: Article | None  # the one current article that fits, if any does
    tried: tuple[StepTried, ...]
    deadline: ClockTime | None


def open_problem_tickets(
    tickets: Sequence[Ticket], caller: EmployeeId, subject: str, config: TriageConfig
) -> tuple[Ticket, ...]:
    """The caller's own open incident tickets for a service or workspace."""
    return tuple(
        found
        for found in tickets
        if found.type is TicketType.INCIDENT
        and found.requester_id == caller
        and found.subject_id == subject
        and found.state in config.open_states
    )


def decide_existing(
    case: SelfHelpCase, waiting: Sequence[Ticket], book: PolicyBook, *, declined: bool
) -> Decision:
    """A note on the open ticket instead of a second one. Symptoms are not compared."""
    if len(waiting) != 1:
        return _cannot(case, book)
    existing = waiting[0]
    rules = cite(book, ("triage.5", "records.1" if declined else "records.2"))
    if isinstance(rules, BlockedRule):
        return _cannot(case, book)
    return Proceed(
        need_number=case.need_number,
        facts_revision=case.facts_revision,
        outcome=Outcome.STATUS_ONLY if declined else Outcome.UPDATE_EXISTING,
        case_type=CaseType.INCIDENT,
        write=None if declined else NoteAction(ticket_ref=existing.ticket_ref),
        next_owner=existing.assignee_group,
        reference=existing.ticket_ref,
        service_id=case.service.service_id,
        ticket_status=TicketStatus(
            ticket_ref=existing.ticket_ref,
            state=existing.state,
            owner=existing.assignee_group,
        ),
        rules=rules,
    )


def decide_self_help(case: SelfHelpCase, book: PolicyBook, config: TriageConfig) -> Decision:
    if case.article is None:
        return _record(case, book, case.service.owner_group, TicketState.OPEN)
    # The last result for a step counts: the caller may say later that a fix did not last.
    tried = {s.step: s.result for s in case.tried if s.article_id == case.article.kb_id}
    if AttemptResult.FIXED in tried.values():
        return _record(case, book, config.desk_group, TicketState.RESOLVED_FIRST_CONTACT)
    if AttemptResult.NO_ANSWER in tried.values():
        return hand_off(
            book,
            CaseType.INCIDENT,
            HandoffReason.NO_RESPONSE,
            case.need_number,
            case.facts_revision,
        )
    if AttemptResult.COULD_NOT_TRY in tried.values():  # later steps build on the one not done
        return _record(case, book, case.service.owner_group, TicketState.OPEN)
    steps = steps_of(case.article.text)
    if not steps or isinstance(cite(book, ("triage.5",)), BlockedRule):
        return _cannot(case, book)  # no step is read out under a rule that is blocked
    waiting = next((n for n in range(1, len(steps) + 1) if n not in tried), None)
    if waiting is None:
        return _record(case, book, case.service.owner_group, TicketState.OPEN)
    return NeedMore(
        need_number=case.need_number,
        facts_revision=case.facts_revision,
        case_type=CaseType.INCIDENT,
        wanted=StepWanted(article_id=case.article.kb_id, step=waiting),
    )


def _record(case: SelfHelpCase, book: PolicyBook, group: str, state: TicketState) -> Decision:
    rules = cite(book, ("triage.5",))
    if isinstance(rules, BlockedRule):
        return _cannot(case, book)
    resolved = state is TicketState.RESOLVED_FIRST_CONTACT
    article_id = case.article.kb_id if case.article else None
    return Proceed(
        need_number=case.need_number,
        facts_revision=case.facts_revision,
        outcome=Outcome.RESOLVED_SELF_HELP if resolved else Outcome.ROUTE_SPECIALIST,
        case_type=CaseType.INCIDENT,
        write=TicketAction.model_validate(
            {
                "type": TicketType.INCIDENT,
                "requester_id": case.caller,
                "subject_id": case.service.service_id,
                "assignee_group": group,
                "state": state,
                "article_id": article_id,
                "deadline": case.deadline,
            }
        ),
        next_owner=None if resolved else case.service.owner_group,
        service_id=case.service.service_id,
        article_id=article_id,
        rules=rules,
    )


def _cannot(case: SelfHelpCase, book: PolicyBook) -> Decision:
    return cannot_decide(book, CaseType.INCIDENT, case.need_number, case.facts_revision)
