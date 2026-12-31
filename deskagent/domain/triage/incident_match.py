"""DESK-TRIAGE-2026 section 3: which open incident, if any, a shared problem belongs to."""

from collections.abc import Collection, Sequence
from datetime import datetime
from enum import StrEnum
from typing import TypeVar

from deskagent.contracts import ComponentId, IncidentSummary, SiteId
from deskagent.domain.triage.symptom import Likeness

OTHER = "other"  # a symptom that fits none of the listed codes, so codes cannot compare it

IncidentT = TypeVar("IncidentT", bound=IncidentSummary)
FoundT = TypeVar("FoundT")


class Verdict(StrEnum):
    NO_MATCH = "no_match"
    CANNOT_TELL = "cannot_tell"
    SAYS_TOO_LITTLE = "says_too_little"  # the caller's words are why, so they are asked for more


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


def compare_codes(caller_code: str, incident_code: str) -> Likeness | None:
    """The fourth test, the symptom. None when a code is unlisted, so codes cannot say."""
    if OTHER in (caller_code, incident_code):
        return None
    return Likeness.SAME if caller_code == incident_code else Likeness.DIFFERENT


def judge(answers: Sequence[tuple[FoundT, Likeness]]) -> FoundT | Verdict:
    """One incident or article with the same symptom is the match. With none, one we are unsure
    of might still be the same fault, so nothing is opened or given instead of it."""
    same = [found for found, answer in answers if answer is Likeness.SAME]
    if len(same) == 1:
        return same[0]
    unsure = any(answer is Likeness.UNSURE for _, answer in answers)
    return Verdict.CANNOT_TELL if same or unsure else Verdict.NO_MATCH


def says_too_little(caller_code: str, verdict: object) -> bool:
    """Whether more words from the caller could settle it: theirs fit no code, and nobody can
    tell whether what they describe is the same."""
    return verdict is Verdict.CANNOT_TELL and caller_code == OTHER
