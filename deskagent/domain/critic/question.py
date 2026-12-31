"""What the model is asked about a write, and what its answer comes to.

The question holds only what needs judgement. Code has already checked the rest, so there is no
employee number or ID, entitlement, device or ticket in it, and no time but the caller's deadline.
Of the entitlements it holds one word: what they say of the caller's access to the workspace.
"""

from enum import StrEnum

from deskagent.contracts import (
    AccessLevel,
    ArticleId,
    AttemptResult,
    ClockTime,
    Contract,
    Count,
    CriticCode,
    RedactedText,
    Token,
)
from deskagent.domain.critic.access import PastAccess
from deskagent.domain.critic.case import WriteCase, once


class PolicyText(Contract):
    section: str
    text: str


class StepDone(Contract):
    article_id: ArticleId
    step: Count
    result: AttemptResult


class IncidentText(Contract):
    title: str
    summary: str


class ArticleText(Contract):
    title: str
    text: str


class ProposedWrite(Contract):
    kind: WriteCase
    target: Token
    target_name: str | None = None  # of the workspace or the service
    access_level: AccessLevel | None = None
    affected_count: Count | None = None
    deadline: ClockTime | None = None
    article_id: ArticleId | None = None
    resolved_on_the_call: bool = False
    text: RedactedText


class CallerNeed(Contract):
    statement: RedactedText
    symptom: RedactedText | None = None
    # Details the caller agreed to.
    access_level: AccessLevel | None = None
    affected_count: Count | None = None
    deadline: ClockTime | None = None
    worked_before: bool | None = None


class ReviewQuestion(Contract):
    write: ProposedWrite
    need: CallerNeed
    steps: tuple[StepDone, ...] = ()
    article: ArticleText | None = None  # the one the steps come from
    incident: IncidentText | None = None  # the one a report goes to
    # Open incidents that match in every way code can check, and that the write is not for.
    other_incidents: tuple[IncidentText, ...] = ()
    migration_wave: int | None = None  # the wave the lost workspace moves in
    # What the access records say of the caller and the workspace. The model sees no record.
    history: PastAccess | None = None
    policy: tuple[PolicyText, ...]


class Answer(StrEnum):
    APPROVE = "approve"
    REFUSE = "refuse"
    UNSURE = "unsure"


class Reason(StrEnum):
    """The refusal codes that take judgement. Only code gives the others."""

    WRONG_TARGET = "wrong_target"
    POLICY_MISMATCH = "policy_mismatch"
    MISSING_EVIDENCE = "missing_evidence"
    SUMMARY_OVERCLAIMS = "summary_overclaims"
    SUSPECTED_COMPROMISE = "suspected_compromise"


class ReviewReply(Contract):
    answer: Answer
    reasons: tuple[Reason, ...]


def codes_from(reply: ReviewReply) -> tuple[CriticCode, ...]:
    """Nothing only for a plain yes. A sign of a compromise outweighs everything else said."""
    if Reason.SUSPECTED_COMPROMISE in reply.reasons:
        return (CriticCode.SUSPECTED_COMPROMISE,)
    if reply.reasons:
        return once(CriticCode(reason.value) for reason in reply.reasons)
    return () if reply.answer is Answer.APPROVE else (CriticCode.MISSING_EVIDENCE,)
