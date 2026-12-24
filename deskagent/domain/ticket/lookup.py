"""Whether a write whose answer was lost landed (VOI-21).

Records that were there before the send are not ours, so their references are passed in as
`before`. A write is absent only when no new record resembles it, because a wrong "absent" sends
it again. Anything that resembles it without matching it exactly leaves the answer unknown.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import Enum

from deskagent.contracts import (
    Incident,
    IncidentAction,
    IncidentReport,
    ReportAction,
    Ticket,
    TicketAction,
    TicketNote,
)


class Missing(Enum):
    ABSENT = "absent"  # proved not recorded, so it may be sent again
    UNKNOWN = "unknown"  # may be recorded, so it is never sent again


ABSENT, UNKNOWN = Missing.ABSENT, Missing.UNKNOWN


@dataclass(frozen=True)
class Found:
    reference: str


Answer = Found | Missing


def look_for_note(notes: Iterable[TicketNote], text: str, before: frozenset[str]) -> Answer:
    """A note has only its text, which the service may change, so any new one could be ours."""
    new = [n for n in notes if n.note_id not in before]
    return _one_of([n.note_id for n in new], [n.note_id for n in new if _same(n.text, text)])


def look_for_ticket(
    tickets: Iterable[Ticket], action: TicketAction, summary: str, before: frozenset[str]
) -> Answer:
    """The state is left out: the service moves a new ticket on by itself."""
    alike = [
        t
        for t in tickets
        if t.ticket_ref not in before
        and (t.type, t.requester_id, t.subject_id)
        == (action.type, action.requester_id, action.subject_id)
    ]
    exact = [
        t
        for t in alike
        if _same(t.summary, summary)
        and (t.assignee_group, t.access_level, t.approver_id, t.article_id, t.deadline)
        == (
            action.assignee_group,
            action.access_level,
            action.approver_id,
            action.article_id,
            action.deadline,
        )
    ]
    return _answer([t.ticket_ref for t in alike], [t.ticket_ref for t in exact])


def look_for_incident(
    incidents: Iterable[Incident], action: IncidentAction, summary: str, before: frozenset[str]
) -> Answer:
    """One with no service named could be ours, so it is never proof of absence."""
    alike = [
        i
        for i in incidents
        if i.incident_ref not in before
        and i.service_id in (action.service_id, None)
        and action.site_id in i.sites
    ]
    exact = [
        i
        for i in alike
        if i.service_id == action.service_id
        and i.affected_count == action.affected_count
        and _same(i.summary, summary)
    ]
    return _answer([i.incident_ref for i in alike], [i.incident_ref for i in exact])


def look_for_report(
    reports: Iterable[IncidentReport], action: ReportAction, note: str, before: frozenset[str]
) -> Answer:
    """The service may change any field of a report, so any new one could be ours."""
    new = [r for r in reports if r.report_id not in before]
    exact = [
        r.report_id
        for r in new
        if (r.affected_count, r.site_id) == (action.affected_count, action.site_id)
        and _same(r.note, note)
    ]
    return _one_of([r.report_id for r in new], exact)


def _one_of(new: Sequence[str], exact: Sequence[str]) -> Answer:
    """For records on one ticket or incident: an exact match is ours whatever is beside it."""
    if len(exact) == 1:
        return Found(exact[0])
    return UNKNOWN if new else ABSENT


def _answer(alike: Sequence[str], exact: Sequence[str]) -> Answer:
    if not alike:
        return ABSENT
    return Found(exact[0]) if len(alike) == 1 and exact else UNKNOWN


def _same(one: str, other: str) -> bool:
    return one.split() == other.split()
