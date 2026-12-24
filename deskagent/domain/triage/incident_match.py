"""DESK-TRIAGE-2026 section 3: which open incident, if any, a shared problem belongs to."""

from collections.abc import Collection, Sequence
from datetime import datetime
from enum import StrEnum
from typing import TypeVar

from deskagent.contracts import ComponentId, IncidentSummary, SiteId

OTHER = "other"  # a symptom that fits none of the listed codes, so it cannot be compared

IncidentT = TypeVar("IncidentT", bound=IncidentSummary)


class Verdict(StrEnum):
    NO_MATCH = "no_match"
    CANNOT_TELL = "cannot_tell"


def possible(
    incidents: Sequence[IncidentT],
    components: Collection[ComponentId],
    site_id: SiteId,
    at: datetime,
) -> tuple[IncidentT, ...]:
    """Those passing three of the four tests: component, site, and open when the call started."""
    return tuple(
        found
        for found in incidents
        if found.component_id in components
        and site_id in found.sites
        and found.opened_at <= at
        and (found.resolved_at is None or found.resolved_at > at)
    )


def normalise(code: str, listed: Collection[str]) -> str:
    """A model's answer is only a proposal: a code we did not offer says nothing."""
    return code if code in listed else OTHER


def judge(caller_code: str, coded: Sequence[tuple[IncidentT, str]]) -> IncidentT | Verdict:
    """The fourth test, the symptom. Only one definite match is a match. With none, an unlisted
    symptom on either side might still be the same fault, so no incident is opened beside it."""
    matching = [found for found, code in coded if code == caller_code and code != OTHER]
    if len(matching) == 1:
        return matching[0]
    unlisted = any(OTHER in (caller_code, code) for _, code in coded)
    return Verdict.CANNOT_TELL if matching or unlisted else Verdict.NO_MATCH
