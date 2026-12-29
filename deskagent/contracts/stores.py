"""What the desk keeps for itself: call records, incident signals and the write journal.

None of these has a place for a name, an employee number or the caller's words.
"""

from typing import Self

from pydantic import NaiveDatetime, model_validator

from deskagent.contracts.base import Contract, Count, Token
from deskagent.contracts.decision import RuleRef
from deskagent.contracts.enums import ArticleStatus, CaseType, JournalState, Outcome, WriteKind
from deskagent.contracts.ids import (
    ArticleId,
    CallId,
    ComponentId,
    GroupId,
    QueueId,
    ServiceId,
    SiteId,
)
from deskagent.contracts.steps import ResolutionStep


class Dependencies(Contract):
    """Every component a service relies on, directly or through another component.

    What a missing component relies on is unknown, so the answer is complete only when
    nothing is missing.
    """

    components: frozenset[ComponentId]
    missing: frozenset[ComponentId]


class CaseSignature(Contract):
    """What makes two calls the same kind of case."""

    case_type: CaseType
    outcome: Outcome
    resolved: bool
    service_id: ServiceId | None = None
    symptom_code: Token | None = None
    device_image: Token | None = None
    site_id: SiteId | None = None
    article_id: ArticleId | None = None


class CallRecord(Contract):
    call_id: CallId
    started_at: NaiveDatetime
    references: tuple[Token, ...] = ()
    next_owner: GroupId | QueueId | None = None
    signature: CaseSignature
    rules: tuple[RuleRef, ...] = ()
    article_status: ArticleStatus | None = None


class CallSteps(Contract):
    call_id: CallId
    steps: tuple[ResolutionStep, ...]


class IncidentSignal(Contract):
    """One call's report of a problem. It only advises, and never changes an outcome."""

    call_id: CallId
    started_at: NaiveDatetime
    service_id: ServiceId
    site_id: SiteId
    symptom_code: Token
    affected_count: Count
    reference: Token | None = None


class SignalledCall(Contract):
    """One call behind a possible incident."""

    call_id: CallId
    started_at: NaiveDatetime
    affected_count: Count  # never added up: two callers may be counting the same people
    reference: Token | None = None


class PossibleIncident(Contract):
    """Calls whose signals look like one fault. A suggestion to the desk lead, and no more."""

    service_id: ServiceId
    site_id: SiteId
    symptom_code: Token
    calls: tuple[SignalledCall, ...]  # earliest first


class JournalEntry(Contract):
    call_id: CallId
    key: Token
    kind: WriteKind
    target: Token
    state: JournalState = JournalState.PENDING
    reference: Token | None = None

    @model_validator(mode="after")
    def _reference_only_when_committed(self) -> Self:
        if (self.reference is not None) != (self.state is JournalState.COMMITTED):
            raise ValueError("a write has a reference exactly when it is committed")
        return self
