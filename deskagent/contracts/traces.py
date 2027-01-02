"""What a trace keeps: record IDs and codes, never a whole record or a word that was spoken."""

from typing import Annotated, Literal, Self

from pydantic import Field, NaiveDatetime, Tag, model_validator

from deskagent.contracts.base import Contract, Token, discriminate
from deskagent.contracts.enums import (
    Agent,
    ModelRole,
    ReplyKind,
    ResilienceEvent,
    Slot,
    UnreadPart,
)
from deskagent.contracts.ids import CallId, ComponentId
from deskagent.contracts.steps import ResolutionStep

Amount = Annotated[int, Field(ge=0)]
# A name we give an outside system, such as "service". The pattern has no room for an address.
Dependency = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.-]*$")]
# Which send this is, counting the first as 1. A retry is never the first.
RetryAttempt = Annotated[int, Field(ge=2)]


class StepTrace(Contract):
    kind: Literal["step"] = "step"
    step: ResolutionStep


class TurnTrace(Contract):
    """One turn. What was said can name people and hold secrets, so there is no field for it."""

    kind: Literal["turn"] = "turn"
    act: Literal["ask", "confirm", "offer_channel", "instruct", "inform", "hold", "close"]
    slot: Slot | Literal["action"] | None = None  # "action" asks for a yes to a write
    words: Amount  # how long the prompt was
    replies: tuple[ReplyKind, ...] = ()


class RequestTrace(Contract):
    """One request sent to the service, to line up with the service's own audit."""

    kind: Literal["request"] = "request"
    operation: Token
    result: Token
    record_id: Token | None = None


class GraphTrace(Contract):
    """A read answered by the reference graph, so nothing was sent to the service."""

    kind: Literal["graph"] = "graph"
    operation: Token
    record_id: Token | None = None
    reached: tuple[ComponentId, ...] = ()  # what a dependency query found


class SkippedModel(Contract):
    model: Token
    reason: Token


class ModelTrace(Contract):
    """The model is empty when none of them answered."""

    kind: Literal["model"] = "model"
    role: ModelRole
    prompt: Token
    prompt_version: Token
    prompt_hash: Token
    model: Token | None = None
    skipped: tuple[SkippedModel, ...] = ()
    input_tokens: Amount = 0
    output_tokens: Amount = 0


class GuardTrace(Contract):
    """Something a guard stopped."""

    kind: Literal["guard"] = "guard"
    guard: Token
    reason: Token


class ResilienceTrace(Contract):
    """A retry, or a change in a breaker. It carries the request that caused it, not its address."""

    kind: Literal["resilience"] = "resilience"
    dependency: Dependency
    event: ResilienceEvent
    attempt: RetryAttempt | None = None

    @model_validator(mode="after")
    def _only_a_retry_has_an_attempt(self) -> Self:
        if (self.event is ResilienceEvent.RETRY) != (self.attempt is not None):
            raise ValueError("give the attempt for a retry, and for nothing else")
        return self


class ReplyTimeTrace(Contract):
    """How long a caller on a live call waited, counted from when they finished speaking."""

    kind: Literal["reply_time"] = "reply_time"
    reply_ms: Amount  # to the first sound of the real reply
    holding_ms: Amount | None = None  # to the first holding phrase, if there was one

    @model_validator(mode="after")
    def _the_holding_phrase_came_first(self) -> Self:
        if self.holding_ms is not None and self.holding_ms > self.reply_ms:
            raise ValueError("a holding phrase comes before the reply")
        return self


class UnreadTrace(Contract):
    """A record that arrived, and the part of it the desk could not read. Never its words."""

    kind: Literal["unread"] = "unread"
    record: Token  # the kind of record, as the service's addresses name it: "kb", "incidents"
    part: UnreadPart
    record_id: Token | None = None


TraceDetail = Annotated[
    Annotated[StepTrace, Tag("step")]
    | Annotated[TurnTrace, Tag("turn")]
    | Annotated[RequestTrace, Tag("request")]
    | Annotated[GraphTrace, Tag("graph")]
    | Annotated[ModelTrace, Tag("model")]
    | Annotated[GuardTrace, Tag("guard")]
    | Annotated[ResilienceTrace, Tag("resilience")]
    | Annotated[ReplyTimeTrace, Tag("reply_time")]
    | Annotated[UnreadTrace, Tag("unread")],
    discriminate("kind"),
]


class TraceEvent(Contract):
    """The client and call match the X-Client and X-Call-Id headers of any request made."""

    call_id: CallId | None = None
    client: Agent
    at: NaiveDatetime
    duration_ms: Amount | None = None
    detail: TraceDetail
