"""How a trace event becomes a span in Arize Phoenix. Nothing here sends anything.

A span holds what its event holds. The one addition is the text of a model request, which is
given apart from the event and is never in a trace. A span's ID comes from the run and from the
event's place in the trace file: sent while the run goes on or loaded from its folder afterwards,
an event gets the same ID, and Phoenix keeps one copy. Decisions: docs/adr/phoenix-traces.md.
"""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from hashlib import sha256
from typing import Any

from deskagent.contracts import (
    Agent,
    CallId,
    GraphTrace,
    GuardTrace,
    ModelTrace,
    RequestTrace,
    ResilienceEvent,
    ResilienceTrace,
    StepTrace,
    TraceDetail,
    TraceEvent,
    TurnTrace,
    UnreadTrace,
)
from deskagent.ports import ModelText

Attribute = str | int | bool | tuple[str, ...]
_JSON = "application/json"

OUTSIDE_CALLS = "outside any call"  # the name of the span above the events that have no call
_NO_ANSWER = "no_answer"  # what a request trace says when the service never answered


class Kind(StrEnum):
    """OpenInference's span kinds, which decide how Phoenix draws a span."""

    AGENT = "AGENT"
    CHAIN = "CHAIN"
    GUARDRAIL = "GUARDRAIL"
    LLM = "LLM"
    TOOL = "TOOL"


@dataclass(frozen=True)
class Span:
    trace_id: bytes
    span_id: bytes
    parent_id: bytes | None  # None for the span of a call, or of the run
    name: str
    kind: Kind
    start: datetime  # UTC without a time zone, as every trace is
    end: datetime
    failed: bool
    attributes: Mapping[str, Attribute]


@dataclass(frozen=True)
class Label:
    """What Phoenix calls an annotation. One with the same name on a span replaces the last."""

    span_id: bytes
    name: str
    label: str
    score: float
    explanation: str


@dataclass(frozen=True)
class Stretch:
    """From the start of the first event to the end of the last, in whatever order they came."""

    began: datetime
    ended: datetime

    @classmethod
    def of(cls, event: TraceEvent, before: "Stretch | None" = None) -> "Stretch":
        ended = event.at + timedelta(milliseconds=event.duration_ms or 0)
        if before is None:
            return cls(event.at, ended)
        return cls(min(before.began, event.at), max(before.ended, ended))


def project_name(mode: str, run_id: str) -> str:
    """A project for each run, so that Phoenix's totals are the run's. The same for a run that is
    sent while it goes on, recovered, or loaded from its folder."""
    return f"desk-{mode}-{run_id[:12]}"


def trace_id(run_id: str, call_id: CallId | None) -> bytes:
    """One trace for each call of a run, and one for what the run did outside any call."""
    return _id(16, run_id, "trace", call_id or "")


def event_span_id(run_id: str, position: int) -> bytes:
    """`position` counts the events of the run's trace file from 0.

    Phoenix keeps one span for an ID across all its projects, so the run is part of it.
    """
    return _id(8, run_id, "event", str(position))


def call_span_id(run_id: str, call_id: CallId) -> bytes:
    return _id(8, run_id, "call", call_id)


def block_span_id(run_id: str, first: int) -> bytes:
    """`first` is the place of the first event of the block."""
    return _id(8, run_id, "block", str(first))


def run_span_id(run_id: str) -> bytes:
    return _id(8, run_id, "run", "")


def event_span(
    run_id: str,
    position: int,
    event: TraceEvent,
    *,
    under: bytes | None = None,
    text: ModelText | None = None,
) -> Span:
    """`under` is the block the event belongs to. Without one it is under its call, or the run."""
    call, detail = event.call_id, event.detail
    held: dict[str, Attribute] = {"desk.run_id": run_id, "desk.position": position}
    if call is not None:
        held["desk.call_id"] = call
    held["desk.client"] = event.client.value
    held.update(_fields("desk", detail.model_dump(mode="json")))
    if isinstance(detail, ModelTrace):
        held.update(_model_fields(detail))
        if text is not None:
            held.update(_text_fields(text))
    above = run_span_id(run_id) if call is None else call_span_id(run_id, call)
    return Span(
        trace_id=trace_id(run_id, call),
        span_id=event_span_id(run_id, position),
        parent_id=under or above,
        name=_name(detail),
        kind=_kind(detail),
        start=event.at,
        end=event.at + timedelta(milliseconds=event.duration_ms or 0),
        failed=_failed(detail),
        attributes=held,
    )


def call_span(run_id: str, call_id: CallId, began: datetime, ended: datetime) -> Span:
    """Sent once, when the call is closed: Phoenix keeps the first copy of a span."""
    return Span(
        trace_id=trace_id(run_id, call_id),
        span_id=call_span_id(run_id, call_id),
        parent_id=None,
        name=call_id,
        kind=Kind.CHAIN,  # the agents are its blocks
        start=began,
        end=ended,
        failed=False,
        attributes={"desk.run_id": run_id, "desk.call_id": call_id},
    )


@dataclass(frozen=True)
class Block:
    """The events of one agent in a row, within one call."""

    call_id: CallId
    client: Agent
    first: int  # the place of its first event
    stretch: Stretch
    events: int

    def with_event(self, event: TraceEvent) -> "Block":
        return replace(self, stretch=Stretch.of(event, self.stretch), events=self.events + 1)

    def span(self, run_id: str) -> Span:
        return Span(
            trace_id=trace_id(run_id, self.call_id),
            span_id=block_span_id(run_id, self.first),
            parent_id=call_span_id(run_id, self.call_id),
            name=self.client.value,
            kind=Kind.AGENT,
            start=self.stretch.began,
            end=self.stretch.ended,
            failed=False,
            attributes={
                "desk.run_id": run_id,
                "desk.call_id": self.call_id,
                "desk.client": self.client.value,
                "desk.events": self.events,
            },
        )


def run_span(run_id: str, began: datetime, ended: datetime) -> Span:
    return Span(
        trace_id=trace_id(run_id, None),
        span_id=run_span_id(run_id),
        parent_id=None,
        name=OUTSIDE_CALLS,
        kind=Kind.CHAIN,
        start=began,
        end=ended,
        failed=False,
        attributes={"desk.run_id": run_id},
    )


class RunSpans:
    """Makes a run's spans from its events, taken in the order of the trace file.

    Sending while the run goes on and loading its folder both use this, so both give the same
    spans. A span is given out only when nothing can be added to it any more: Phoenix keeps the
    first copy, and a recovery may still add to a call that is open.
    """

    def __init__(self, run_id: str) -> None:
        self._run_id = run_id
        self._blocks: dict[CallId, Block] = {}  # the one each call is in now
        self._calls: dict[CallId, Stretch] = {}
        self._closed: set[CallId] = set()
        self._outside: Stretch | None = None

    def place(self, position: int, event: TraceEvent, text: ModelText | None = None) -> list[Span]:
        """The block this event ended, if another agent took over, and then the event's span."""
        call = event.call_id
        if call is None:
            self._outside = Stretch.of(event, self._outside)
            return [event_span(self._run_id, position, event, text=text)]
        self._calls[call] = Stretch.of(event, self._calls.get(call))
        before, ended = self._blocks.get(call), []
        if before is not None and before.client is event.client:
            block = before.with_event(event)
        else:
            ended = [] if before is None else [before.span(self._run_id)]
            block = Block(call, event.client, position, Stretch.of(event), 1)
        self._blocks[call] = block
        under = block_span_id(self._run_id, block.first)
        return [*ended, event_span(self._run_id, position, event, under=under, text=text)]

    def close(self, call_id: CallId) -> list[Span]:
        """The call's last block and its own span, once. Nothing for a call without events."""
        if call_id in self._closed or call_id not in self._calls:
            return []
        self._closed.add(call_id)
        whole = self._calls[call_id]
        return [
            self._blocks.pop(call_id).span(self._run_id),
            call_span(self._run_id, call_id, whole.began, whole.ended),
        ]

    def rest(self, *, complete: bool) -> list[Span]:
        """When the run ends: what closed calls did afterwards, and for a complete run the span
        above what happened outside any call."""
        late = [call for call in self._blocks if call in self._closed]
        spans = [self._blocks.pop(call).span(self._run_id) for call in late]
        if complete and self._outside is not None:
            spans.append(run_span(self._run_id, self._outside.began, self._outside.ended))
            self._outside = None
        return spans


def run_spans(
    run_id: str,
    placed: Iterable[tuple[int, TraceEvent]],
    closed: Collection[CallId],
    *,
    complete: bool,
    texts: Mapping[int, ModelText] | None = None,
) -> list[Span]:
    """Every span of a run, from its events and their places in the trace file.

    A call has a span of its own only once it is closed, and what happened outside any call only
    once the run is complete. `texts` holds the text of model requests by the place of their
    events. A run folder has none.
    """
    builder, spans, seen = RunSpans(run_id), [], dict[CallId, None]()
    for position, event in placed:
        spans += builder.place(position, event, (texts or {}).get(position))
        if event.call_id is not None:
            seen[event.call_id] = None
    for call_id in seen:
        if call_id in closed:
            spans += builder.close(call_id)
    return spans + builder.rest(complete=complete)


def checker_labels(
    run_id: str,
    call_id: CallId,
    *,
    passed: bool,
    checks: Mapping[str, bool],
    violations: Sequence[str],
) -> list[Label]:
    """The client's checker's verdict on one call, for the call's own span."""
    on = call_span_id(run_id, call_id)
    failed = [name for name, held in checks.items() if not held]
    why = f"failed: {', '.join(failed)}" if failed else ""
    return [
        Label(on, "checker", "passed" if passed else "failed", float(passed), why),
        *(
            Label(on, f"checker {name}", "pass" if held else "fail", float(held), "")
            for name, held in checks.items()
        ),
        Label(
            on,
            "checker violations",
            str(len(violations)) if violations else "none",
            float(len(violations)),
            ", ".join(violations),
        ),
    ]


def _id(size: int, *parts: str) -> bytes:
    return sha256("\n".join(parts).encode()).digest()[:size]


def _name(detail: TraceDetail) -> str:
    if isinstance(detail, ModelTrace):
        return f"model {detail.role.value}"
    if isinstance(detail, RequestTrace):
        return f"request {detail.operation}"
    if isinstance(detail, GraphTrace):
        return f"graph {detail.operation}"
    if isinstance(detail, GuardTrace):
        return f"guard {detail.guard}"
    if isinstance(detail, ResilienceTrace):
        return f"{detail.dependency} {detail.event.value}"
    if isinstance(detail, StepTrace):
        return f"step {detail.step.detail.kind.value}"
    if isinstance(detail, TurnTrace):
        return f"turn {detail.act}"
    if isinstance(detail, UnreadTrace):
        return f"unread {detail.record} {detail.part.value}"
    return "reply time"


def _kind(detail: TraceDetail) -> Kind:
    if isinstance(detail, ModelTrace):
        return Kind.LLM
    if isinstance(detail, RequestTrace | GraphTrace):
        return Kind.TOOL
    if isinstance(detail, GuardTrace):
        return Kind.GUARDRAIL
    return Kind.CHAIN


def _failed(detail: TraceDetail) -> bool:
    """A guard stop, a retry and a Critic "no" are the desk working, so they are not failures."""
    if isinstance(detail, RequestTrace):
        return detail.result == _NO_ANSWER or detail.result.startswith("5")
    if isinstance(detail, ModelTrace):
        return detail.model is None
    if isinstance(detail, ResilienceTrace):
        return detail.event is ResilienceEvent.OPENED
    return False


def _model_fields(detail: ModelTrace) -> dict[str, Attribute]:
    """The names Phoenix knows, so it shows the model and adds up the tokens itself."""
    named: dict[str, Attribute] = {
        "llm.prompt_template.version": detail.prompt_version,
        "llm.token_count.prompt": detail.input_tokens,
        "llm.token_count.completion": detail.output_tokens,
        "llm.token_count.total": detail.input_tokens + detail.output_tokens,
    }
    if detail.model is not None:
        named["llm.model_name"] = detail.model
    return named


def _text_fields(text: ModelText) -> dict[str, Attribute]:
    """As Phoenix expects them, so it shows the request as a conversation."""
    shown: dict[str, Attribute] = {
        "input.value": text.user,
        "input.mime_type": _JSON,
        "llm.input_messages.0.message.role": "system",
        "llm.input_messages.0.message.content": text.system,
        "llm.input_messages.1.message.role": "user",
        "llm.input_messages.1.message.content": text.user,
    }
    if text.answer is not None:
        shown["output.value"] = text.answer
        shown["output.mime_type"] = _JSON
        shown["llm.output_messages.0.message.role"] = "assistant"
        shown["llm.output_messages.0.message.content"] = text.answer
    return shown


def _fields(prefix: str, held: Mapping[str, Any]) -> dict[str, Attribute]:
    """Each field of an event under its own name. What is not known is left out."""
    fields: dict[str, Attribute] = {}
    for name, value in held.items():
        key = f"{prefix}.{name}"
        if isinstance(value, Mapping):
            fields.update(_fields(key, value))
        elif isinstance(value, list):
            if value:
                fields[key] = tuple(_listed(item) for item in value)
        elif value is not None:
            fields[key] = value if isinstance(value, bool | int) else str(value)
    return fields


def _listed(item: object) -> str:
    """A skipped model is two fields, and every other list holds single values."""
    if isinstance(item, Mapping):
        return ": ".join(str(part) for part in item.values())
    return str(item)
