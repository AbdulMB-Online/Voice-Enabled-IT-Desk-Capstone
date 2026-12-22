"""The step log. Each kind has only its own fields: no names, numbers or caller's words."""

from typing import Annotated, Literal

from pydantic import NaiveDatetime, Tag

from deskagent.contracts.base import Contract, Count, Token, discriminate
from deskagent.contracts.enums import (
    Agent,
    AttemptResult,
    CriticCode,
    Outcome,
    RecordKind,
    Slot,
    StepKind,
    StepResult,
    Verification,
    WriteKind,
)
from deskagent.contracts.ids import ArticleId, IncidentRef, QueueId


class VerifyStep(Contract):
    kind: Literal[StepKind.VERIFY]
    verification: Verification


class LookupStep(Contract):
    kind: Literal[StepKind.LOOKUP]
    record: RecordKind
    record_id: Token | None = None


class ReadBackStep(Contract):
    kind: Literal[StepKind.READ_BACK]
    slot: Slot


class CorrectionStep(Contract):
    kind: Literal[StepKind.CORRECTION]
    slot: Slot


class IncidentMatchStep(Contract):
    """The four tests of DESK-TRIAGE-2026 section 3."""

    kind: Literal[StepKind.INCIDENT_MATCH]
    incident_ref: IncidentRef
    component: bool
    site: bool
    symptom: bool
    open_at_call: bool


class ArticleSelectedStep(Contract):
    kind: Literal[StepKind.ARTICLE_SELECTED]
    article_id: ArticleId
    device_image: Token
    current: bool


class InstructStep(Contract):
    kind: Literal[StepKind.INSTRUCT]
    article_id: ArticleId
    step: Count
    test: AttemptResult


class DecisionStep(Contract):
    kind: Literal[StepKind.DECISION]
    outcome: Outcome
    rule_ids: tuple[Token, ...]


class CriticReviewStep(Contract):
    kind: Literal[StepKind.CRITIC_REVIEW]
    approved: bool
    codes: tuple[CriticCode, ...] = ()


class WriteStep(Contract):
    kind: Literal[StepKind.WRITE]
    write: WriteKind
    reference: Token | None = None


class HandoffStep(Contract):
    kind: Literal[StepKind.HANDOFF]
    queue: QueueId


StepDetail = Annotated[
    Annotated[VerifyStep, Tag(StepKind.VERIFY)]
    | Annotated[LookupStep, Tag(StepKind.LOOKUP)]
    | Annotated[ReadBackStep, Tag(StepKind.READ_BACK)]
    | Annotated[CorrectionStep, Tag(StepKind.CORRECTION)]
    | Annotated[IncidentMatchStep, Tag(StepKind.INCIDENT_MATCH)]
    | Annotated[ArticleSelectedStep, Tag(StepKind.ARTICLE_SELECTED)]
    | Annotated[InstructStep, Tag(StepKind.INSTRUCT)]
    | Annotated[DecisionStep, Tag(StepKind.DECISION)]
    | Annotated[CriticReviewStep, Tag(StepKind.CRITIC_REVIEW)]
    | Annotated[WriteStep, Tag(StepKind.WRITE)]
    | Annotated[HandoffStep, Tag(StepKind.HANDOFF)],
    discriminate("kind"),
]


class ResolutionStep(Contract):
    seq: Count
    at: NaiveDatetime
    actor: Agent
    detail: StepDetail
    evidence_ids: tuple[Token, ...] = ()
    result: StepResult
