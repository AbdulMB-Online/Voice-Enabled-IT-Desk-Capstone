"""Which kind of write is under review. Each has its own checks and policy sections."""

from collections.abc import Iterable
from enum import StrEnum
from typing import TypeVar

from deskagent.contracts import (
    CriticCode,
    Detail,
    DetailStatus,
    IncidentAction,
    Need,
    NoteAction,
    ReportAction,
    TicketAction,
    TicketType,
    WriteAction,
)

ValueT = TypeVar("ValueT")


class WriteCase(StrEnum):
    NOTE = "note"
    REQUEST = "request"
    LOST_ACCESS = "lost_access"
    OWN_PROBLEM = "own_problem"
    NEW_INCIDENT = "new_incident"
    REPORT = "report"
    LOST_REPORT = "lost_report"


def case_of(action: WriteAction, need: Need) -> WriteCase | None:
    """None for a write that cannot be checked, which is then refused."""
    if isinstance(action, NoteAction):
        return WriteCase.NOTE
    if isinstance(action, IncidentAction):
        return WriteCase.NEW_INCIDENT
    if isinstance(action, ReportAction):
        if action.affected_count > 1:
            return WriteCase.REPORT
        # One person is a workspace lost in a migration (DESK-ACCESS-2026 section 4).
        return WriteCase.LOST_REPORT if need.resource is not None else None
    if isinstance(action, TicketAction):
        if action.type is TicketType.REQUEST:
            return WriteCase.REQUEST
        about_access = need.resource is not None and need.resource.value == action.subject_id
        return WriteCase.LOST_ACCESS if about_access else WriteCase.OWN_PROBLEM
    return None


def agreed(detail: Detail[ValueT] | None) -> ValueT | None:
    """A value the caller confirmed or keyed in. One only heard counts for nothing."""
    if detail is None or detail.status is DetailStatus.HEARD:
        return None
    return detail.value


def read_back(detail: Detail[ValueT] | None) -> ValueT | None:
    """A count or a deadline, which goes in a record only after the caller confirmed it."""
    return detail.value if detail is not None and detail.confirmed else None


def failed(*checks: tuple[bool, CriticCode]) -> tuple[CriticCode, ...]:
    """The code of each check that did not hold, once each, in order."""
    return once(code for held, code in checks if not held)


def once(codes: Iterable[CriticCode]) -> tuple[CriticCode, ...]:
    return tuple(dict.fromkeys(codes))
