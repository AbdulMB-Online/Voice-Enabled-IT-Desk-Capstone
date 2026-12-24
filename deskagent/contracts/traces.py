"""What a trace keeps: record IDs, codes and redacted text, never a whole record."""

from typing import Annotated, Literal, Self

from pydantic import Field, NaiveDatetime, Tag, model_validator

from deskagent.contracts.base import Contract, RedactedText, Token, discriminate
from deskagent.contracts.enums import Agent, ModelRole, ResilienceEvent
from deskagent.contracts.ids import CallId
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
    kind: Literal["turn"] = "turn"
    act: Token
    say: RedactedText
    heard: tuple[RedactedText, ...] = ()


class RequestTrace(Contract):
    """One request to the service, to line up with the service's own audit."""

    kind: Literal["request"] = "request"
    operation: Token
    result: Token
    record_id: Token | None = None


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


TraceDetail = Annotated[
    Annotated[StepTrace, Tag("step")]
    | Annotated[TurnTrace, Tag("turn")]
    | Annotated[RequestTrace, Tag("request")]
    | Annotated[ModelTrace, Tag("model")]
    | Annotated[GuardTrace, Tag("guard")]
    | Annotated[ResilienceTrace, Tag("resilience")],
    discriminate("kind"),
]


class TraceEvent(Contract):
    """The client and call match the X-Client and X-Call-Id headers of any request made."""

    call_id: CallId | None = None
    client: Agent
    at: NaiveDatetime
    duration_ms: Amount | None = None
    detail: TraceDetail
