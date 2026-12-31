"""DESK-TRIAGE-2026 section 1: what kind of need this is, from what Conversation recorded."""

import re
from enum import StrEnum

from deskagent.contracts import Need


class NeedKind(StrEnum):
    STATUS = "status"
    ACCESS = "access"
    INCIDENT = "incident"
    UNCLEAR = "unclear"


def classify_need(
    need: Need, status_words: frozenset[str], access_words: frozenset[str]
) -> NeedKind:
    """Structured details first. Wording only separates a status check from a new request.

    A workspace with no access level could be either, so the caller's own words break the tie:
    a status word says status, but an access word ("check if I can get access") says request.
    A symptom always means an incident, which later tickets decide.
    """
    if need.ticket_ref is not None:
        return NeedKind.STATUS
    if need.symptom is not None:
        return NeedKind.INCIDENT
    if need.access_level is not None:  # also for someone else: that request is refused later
        return NeedKind.ACCESS
    if need.principal is not None:
        asks_access = mentions(need.statement, access_words)
        return (
            NeedKind.ACCESS
            if asks_access and not mentions(need.statement, status_words)
            else NeedKind.STATUS
        )
    if need.resource is not None:
        asks_status = mentions(need.statement, status_words)
        return (
            NeedKind.STATUS
            if asks_status and not mentions(need.statement, access_words)
            else NeedKind.ACCESS
        )
    if need.service is not None:
        return NeedKind.INCIDENT
    return NeedKind.UNCLEAR


def mentions(statement: str, words: frozenset[str]) -> bool:
    return bool(words & set(re.findall(r"[a-z']+", statement.lower())))


def says(statement: str, phrases: frozenset[str]) -> bool:
    """Whole words only, in the order of the phrase."""
    said = " ".join(re.findall(r"[a-z']+", statement.lower()))
    return any(f" {phrase} " in f" {said} " for phrase in phrases)
