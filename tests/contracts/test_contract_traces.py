"""A trace has nowhere to put a whole record, a raw utterance or an error message."""

from typing import Any

import pytest
from pydantic import ValidationError

from deskagent.contracts import ReplyTimeTrace, ResilienceEvent, ResilienceTrace, TraceEvent

DETAILS: dict[str, dict[str, Any]] = {
    "turn": {
        "kind": "turn",
        "act": "ask",
        "slot": "resource",
        "words": 2,
        "replies": ["interruption", "speech"],
    },
    "graph": {
        "kind": "graph",
        "operation": "catalog.dependencies",
        "record_id": "SVC-1",
        "reached": ["CMP-1", "CMP-2"],
    },
    "request": {"kind": "request", "operation": "tickets.ticket", "result": "ok"},
    "model": {
        "kind": "model",
        "role": "critic",
        "prompt": "review",
        "prompt_version": "1.0.0",
        "prompt_hash": "abc",
        "model": "second",
        "skipped": [{"model": "first", "reason": "timeout"}],
        "input_tokens": 900,
        "output_tokens": 40,
    },
    "guard": {"kind": "guard", "guard": "confirmation", "reason": "no_consent"},
    "resilience": {"kind": "resilience", "dependency": "service", "event": "retry", "attempt": 2},
    "reply_time": {"kind": "reply_time", "reply_ms": 2400, "holding_ms": 1000},
    "step": {
        "kind": "step",
        "step": {
            "seq": 1,
            "at": "2026-09-03T13:04:00",
            "actor": "identity",
            "detail": {"kind": "verify", "verification": "verified_push"},
            "result": "ok",
        },
    },
}


def trace(detail: dict[str, Any]) -> TraceEvent:
    return TraceEvent.model_validate(
        {"call_id": "C", "client": "triage", "at": "2026-09-03T13:04:00", "detail": detail}
    )


@pytest.mark.parametrize("kind", DETAILS)
def test_trace_event_survives_a_trip_through_json(kind: str) -> None:
    event = trace(DETAILS[kind])

    assert TraceEvent.model_validate_json(event.model_dump_json()) == event


@pytest.mark.parametrize("kind", DETAILS)
def test_trace_event_refuses_a_field_it_does_not_name(kind: str) -> None:
    with pytest.raises(ValidationError):
        trace({**DETAILS[kind], "record": {"summary": "a whole ticket"}})


@pytest.mark.parametrize(
    "changed",
    [
        {"say": "Which workspace?"},
        {"heard": ["my code is 1234"]},
        {"act": "E38763"},
        {"slot": "E38763"},
        {"replies": ["my code is 1234"]},
    ],
    ids=["what the desk said", "what it heard", "act", "slot", "reply"],
)
def test_turn_trace_has_no_place_for_words(changed: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        trace({**DETAILS["turn"], **changed})


def test_turn_trace_can_ask_for_a_yes_to_a_write() -> None:
    assert trace({**DETAILS["turn"], "act": "confirm", "slot": "action"}).detail.kind == "turn"


def test_graph_trace_refuses_a_sentence_as_a_record() -> None:
    with pytest.raises(ValidationError):
        trace({**DETAILS["graph"], "record_id": "the ticket of Ana"})


def test_trace_event_refuses_a_sentence_as_a_result() -> None:
    with pytest.raises(ValidationError):
        trace({**DETAILS["request"], "result": "ticket for Ana was refused"})


BREAKER_EVENTS = ["opened", "probing", "closed", "refused"]


def resilience(**fields: Any) -> TraceEvent:
    return trace({"kind": "resilience", "dependency": "service", **fields})


@pytest.mark.parametrize("event", BREAKER_EVENTS)
def test_resilience_trace_accepts_a_breaker_event_without_an_attempt(event: str) -> None:
    detail = resilience(event=event).detail

    assert detail == ResilienceTrace(dependency="service", event=ResilienceEvent(event))


def test_resilience_trace_refuses_a_retry_without_its_attempt() -> None:
    with pytest.raises(ValidationError):
        resilience(event="retry")


def test_resilience_trace_refuses_the_first_attempt_as_a_retry() -> None:
    with pytest.raises(ValidationError):
        resilience(event="retry", attempt=1)


@pytest.mark.parametrize("event", BREAKER_EVENTS)
def test_resilience_trace_refuses_an_attempt_on_a_breaker_event(event: str) -> None:
    with pytest.raises(ValidationError):
        resilience(event=event, attempt=2)


def test_resilience_trace_refuses_an_event_it_does_not_know() -> None:
    with pytest.raises(ValidationError):
        resilience(event="tripped")


@pytest.mark.parametrize(
    "dependency", ["http://127.0.0.1:8770", "127.0.0.1:8770", "tickets/IT-1289", "Service"]
)
def test_resilience_trace_refuses_a_dependency_that_is_not_a_plain_name(dependency: str) -> None:
    with pytest.raises(ValidationError):
        resilience(dependency=dependency, event="opened")


def test_resilience_trace_needs_no_call() -> None:
    event = TraceEvent.model_validate(
        {
            "client": "orchestrator",
            "at": "2026-09-03T13:04:00",
            "detail": {"kind": "resilience", "dependency": "service", "event": "probing"},
        }
    )

    assert event.call_id is None


def test_reply_time_trace_needs_no_holding_phrase() -> None:
    assert trace({"kind": "reply_time", "reply_ms": 600}).detail == ReplyTimeTrace(reply_ms=600)


@pytest.mark.parametrize(
    "times",
    [{"reply_ms": -1}, {"holding_ms": -1}, {"reply_ms": 900, "holding_ms": 1000}],
    ids=["negative", "negative holding phrase", "holding phrase after the reply"],
)
def test_reply_time_trace_refuses_times_that_cannot_be(times: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        trace({**DETAILS["reply_time"], **times})
