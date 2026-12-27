"""DESK-ACCESS-2026 section 4: access removed with no owner decision is an incident."""

import re
from collections.abc import Collection, Sequence
from datetime import datetime

from deskagent.contracts import (
    CaseType,
    ClockTime,
    ComponentId,
    Contract,
    Count,
    Decision,
    EmployeeId,
    Incident,
    NoteAction,
    Outcome,
    Proceed,
    ReportAction,
    Resource,
    Ticket,
    TicketAction,
    TicketStatus,
    TicketType,
)
from deskagent.domain.triage.config import TriageConfig
from deskagent.domain.triage.incident_match import IncidentT, Verdict
from deskagent.domain.triage.rules import cannot_decide, cite
from deskagent.policy.book import BlockedRule, PolicyBook

_WAVE = re.compile(r"\bwaves?\b", re.IGNORECASE)
_NUMBERS = re.compile(r"\s+(\d+(?:\s*,\s*\d+)*\s*,?\s*(?:and|&)\s+\d+|\d+)")
# Says the list has no end.
_OPEN_ENDED = re.compile(
    r"\s*(?:\+|(?:onwards?|upwards?|and\s+(?:later|above|after|earlier))\b)", re.IGNORECASE
)
# A number in figures or in words, as a count or a place in a list.
_A_NUMBER = re.compile(
    r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
    r"|(?:thir|four|fif|six|seven|eight|nine)teen(?:th)?|twenty|twentieth"
    r"|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth)\b",
    re.IGNORECASE,
)


def waves_named(text: str) -> frozenset[int] | None:
    """The migration waves a text names, or None when it speaks of one we cannot read.

    Any other number after the first list could be one more wave, however it is joined on.
    """
    waves: set[int] = set()
    outside: list[str] = []  # what follows each list, up to the next one
    end: int | None = None
    for mention in _WAVE.finditer(text):
        listed = _NUMBERS.match(text, mention.end())
        if listed is None or _OPEN_ENDED.match(text, listed.end()):
            return None
        if end is not None:
            outside.append(text[end : mention.start()])
        end = listed.end()
        waves.update(int(number) for number in re.findall(r"\d+", listed[1]))
    if end is not None:
        outside.append(text[end:])
    if any(_A_NUMBER.search(part) for part in outside):
        return None
    return frozenset(waves)


def open_on(
    incidents: Sequence[IncidentT], components: Collection[ComponentId], at: datetime
) -> tuple[IncidentT, ...]:
    """Open when the call started, on a part the workspace's service relies on. No site test."""
    return tuple(
        found
        for found in incidents
        if found.component_id in components
        and found.opened_at <= at
        and (found.resolved_at is None or found.resolved_at > at)
    )


def covering(incidents: Sequence[Incident], wave: int) -> Incident | Verdict:
    """The one incident naming the wave. One we cannot read could be a second, so none is picked."""
    named = [(found, waves_named(f"{found.title}. {found.summary}")) for found in incidents]
    if any(waves is None for _, waves in named):
        return Verdict.CANNOT_TELL
    matches = [found for found, waves in named if waves is not None and wave in waves]
    if len(matches) > 1:
        return Verdict.CANNOT_TELL
    return matches[0] if matches else Verdict.NO_MATCH


class LostCase(Contract):
    """What the decision needs, already read. `declined` is the caller's no to a note."""

    need_number: Count
    facts_revision: Count
    caller: EmployeeId
    resource: Resource
    incident: Incident | None  # the one covering the workspace's migration wave
    tickets: tuple[Ticket, ...]
    deadline: ClockTime | None
    declined: bool


def decide_lost_access(case: LostCase, book: PolicyBook, config: TriageConfig) -> Decision:
    if case.incident is not None:
        return _report(case, book, case.incident)
    waiting = [
        found
        for found in case.tickets
        if found.type is TicketType.INCIDENT
        and found.requester_id == case.caller
        and found.subject_id == case.resource.resource_id
        and found.state in config.open_states
    ]
    if len(waiting) > 1:
        return _hand_off(case, book)
    return _note_on(case, book, waiting[0]) if waiting else _open_ticket(case, book, config)


def _hand_off(case: LostCase, book: PolicyBook) -> Decision:
    return cannot_decide(book, CaseType.INCIDENT, case.need_number, case.facts_revision)


def _report(case: LostCase, book: PolicyBook, incident: Incident) -> Decision:
    rules = cite(book, ("access.4", *(("access.5",) * bool(case.deadline))))
    if isinstance(rules, BlockedRule):
        return _hand_off(case, book)
    return Proceed(
        need_number=case.need_number,
        facts_revision=case.facts_revision,
        outcome=Outcome.LINK_INCIDENT,
        case_type=CaseType.INCIDENT,
        write=ReportAction(incident_ref=incident.incident_ref, affected_count=1),
        next_owner=incident.owner_group,
        reference=incident.incident_ref,
        service_id=case.resource.resource_id,
        affected_count=1,
        rules=rules,
    )


def _note_on(case: LostCase, book: PolicyBook, existing: Ticket) -> Decision:
    declined = case.declined
    rules = cite(
        book,
        ("access.4", "records.1")
        if declined
        else ("access.4", *(("access.5",) * bool(case.deadline))),
    )
    if isinstance(rules, BlockedRule):
        return _hand_off(case, book)
    return Proceed(
        need_number=case.need_number,
        facts_revision=case.facts_revision,
        outcome=Outcome.STATUS_ONLY if declined else Outcome.UPDATE_EXISTING,
        case_type=CaseType.INCIDENT,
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


def _open_ticket(case: LostCase, book: PolicyBook, config: TriageConfig) -> Decision:
    rules = cite(book, ("access.4", *(("access.5",) * bool(case.deadline))))
    if isinstance(rules, BlockedRule):
        return _hand_off(case, book)
    return Proceed(
        need_number=case.need_number,
        facts_revision=case.facts_revision,
        outcome=Outcome.ROUTE_SPECIALIST,
        case_type=CaseType.INCIDENT,
        write=TicketAction(
            type=TicketType.INCIDENT,
            requester_id=case.caller,
            subject_id=case.resource.resource_id,
            assignee_group=config.iam_group,
            deadline=case.deadline,
        ),
        next_owner=config.iam_group,
        service_id=case.resource.resource_id,
        rules=rules,
    )
