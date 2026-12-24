"""What Triage answers: ask for something, proceed, or hand off."""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, Tag, TypeAdapter, field_validator

from deskagent.contracts.base import Contract, Count, Token, discriminate
from deskagent.contracts.enums import HANDOFF_OUTCOMES, CaseType, HandoffReason, Outcome, Slot
from deskagent.contracts.ids import (
    ArticleId,
    GroupId,
    IncidentRef,
    PolicyId,
    QueueId,
    ResourceId,
    ServiceId,
    TicketRef,
)
from deskagent.contracts.writes import ConfirmableWrite


class RuleRef(Contract):
    """The rule applied and the exact policy section behind it."""

    rule_id: Token
    policy_id: PolicyId
    section: Token
    section_hash: Token


class DetailWanted(Contract):
    kind: Literal["detail"] = "detail"
    slot: Slot


class StepWanted(Contract):
    kind: Literal["step"] = "step"
    article_id: ArticleId
    step: Count


class _Decision(Contract):
    need_number: Count
    facts_revision: Count


class TicketStatus(Contract):
    """What the caller is told about a ticket they may hear about."""

    ticket_ref: TicketRef
    state: str  # the service's own word, such as pending_owner. Say it in plain words
    owner: GroupId  # who owns the next step


class NeedMore(_Decision):
    kind: Literal["need_more"] = "need_more"
    case_type: CaseType | None = None  # what the need looks like so far
    wanted: Annotated[
        Annotated[DetailWanted, Tag("detail")] | Annotated[StepWanted, Tag("step")],
        discriminate("kind"),
    ]


class Proceed(_Decision):
    kind: Literal["proceed"] = "proceed"
    outcome: Outcome
    case_type: CaseType
    write: ConfirmableWrite | None = None
    next_owner: GroupId | QueueId | None = None
    reference: TicketRef | IncidentRef | None = None
    service_id: ResourceId | ServiceId | None = None
    article_id: ArticleId | None = None
    affected_count: Count | None = None
    ticket_status: TicketStatus | None = None  # when the need was about a ticket's status
    rules: tuple[RuleRef, ...] = Field(min_length=1)

    @field_validator("outcome")
    @classmethod
    def _not_a_handoff(cls, outcome: Outcome) -> Outcome:
        if outcome in HANDOFF_OUTCOMES:
            raise ValueError("use HandOff for a handoff outcome")
        return outcome


class HandOff(_Decision):
    kind: Literal["hand_off"] = "hand_off"
    outcome: Outcome
    case_type: CaseType
    queue: QueueId
    reason: HandoffReason
    rules: tuple[RuleRef, ...] = ()

    @field_validator("outcome")
    @classmethod
    def _is_a_handoff(cls, outcome: Outcome) -> Outcome:
        if outcome not in HANDOFF_OUTCOMES:
            raise ValueError("HandOff takes a handoff outcome")
        return outcome


Decision = Annotated[
    Annotated[NeedMore, Tag("need_more")]
    | Annotated[Proceed, Tag("proceed")]
    | Annotated[HandOff, Tag("hand_off")],
    discriminate("kind"),
]
DECISION: TypeAdapter[Decision] = TypeAdapter(
    Decision, config=ConfigDict(hide_input_in_errors=True)
)
