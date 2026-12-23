"""What a trace keeps: record IDs, codes and redacted text, never a whole record."""

from typing import Annotated, Literal

from pydantic import Field, NaiveDatetime, Tag

from deskagent.contracts.base import Contract, RedactedText, Token, discriminate
from deskagent.contracts.enums import Agent, ModelRole
from deskagent.contracts.ids import CallId
from deskagent.contracts.steps import ResolutionStep

Amount = Annotated[int, Field(ge=0)]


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


TraceDetail = Annotated[
    Annotated[StepTrace, Tag("step")]
    | Annotated[TurnTrace, Tag("turn")]
    | Annotated[RequestTrace, Tag("request")]
    | Annotated[ModelTrace, Tag("model")]
    | Annotated[GuardTrace, Tag("guard")],
    discriminate("kind"),
]


class TraceEvent(Contract):
    """The client and call match the X-Client and X-Call-Id headers of any request made."""

    call_id: CallId | None = None
    client: Agent
    at: NaiveDatetime
    duration_ms: Amount | None = None
    detail: TraceDetail
