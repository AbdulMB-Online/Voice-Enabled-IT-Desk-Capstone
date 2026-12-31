"""The OpenTelemetry message the desk builds itself, read back with OpenTelemetry's own classes."""

from datetime import datetime

import pytest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.trace.v1.trace_pb2 import Span as SentSpan
from opentelemetry.proto.trace.v1.trace_pb2 import Status

from deskagent.adapters.phoenix.otlp import encode
from deskagent.observability.phoenix_spans import Attribute, Kind, Span

AT = datetime(2026, 3, 2, 9, 30)
AT_NS = 1_772_443_800_000_000_000  # 2026-03-02T09:30:00Z
TRACE, SPAN, PARENT = b"t" * 16, b"s" * 8, b"p" * 8


def span(**changes: object) -> Span:
    held: dict[str, object] = {
        "trace_id": TRACE,
        "span_id": SPAN,
        "parent_id": PARENT,
        "name": "guard confirmation",
        "kind": Kind.GUARDRAIL,
        "start": AT,
        "end": AT.replace(second=2),
        "failed": False,
        "attributes": {},
    }
    return Span(**{**held, **changes})  # type: ignore[arg-type]


def sent(*spans: Span, project: str = "desk-offline-run") -> ExportTraceServiceRequest:
    return ExportTraceServiceRequest.FromString(encode(project, spans))


def only(made: Span) -> SentSpan:
    return sent(made).resource_spans[0].scope_spans[0].spans[0]


def attribute(made: Span, name: str) -> object:
    value = next(held.value for held in only(made).attributes if held.key == name)
    kind = value.WhichOneof("value")
    if kind == "array_value":
        return tuple(item.string_value for item in value.array_value.values)
    return getattr(value, kind)


def test_message_names_the_project_phoenix_files_the_spans_under() -> None:
    resource = sent(span(), project="desk-offline-abc").resource_spans[0].resource

    assert {held.key: held.value.string_value for held in resource.attributes} == {
        "openinference.project.name": "desk-offline-abc",
        "service.name": "deskagent",
    }


def test_message_holds_every_span_in_the_order_given() -> None:
    made = sent(span(name="one"), span(name="two"), span(name="three"))

    assert [each.name for each in made.resource_spans[0].scope_spans[0].spans] == [
        "one",
        "two",
        "three",
    ]


def test_span_is_sent_with_its_own_ids() -> None:
    made = only(span())

    assert (made.trace_id, made.span_id, made.parent_span_id) == (TRACE, SPAN, PARENT)


def test_span_at_the_root_is_sent_without_a_parent() -> None:
    assert only(span(parent_id=None)).parent_span_id == b""


def test_span_times_are_sent_as_utc() -> None:
    made = only(span())

    assert (made.start_time_unix_nano, made.end_time_unix_nano) == (
        AT_NS,
        AT_NS + 2_000_000_000,
    )


@pytest.mark.parametrize(
    ("failed", "code"), [(True, Status.STATUS_CODE_ERROR), (False, Status.STATUS_CODE_OK)]
)
def test_span_is_marked_as_an_error_only_when_it_failed(failed: bool, code: int) -> None:
    assert only(span(failed=failed)).status.code == code


def test_span_says_how_phoenix_should_draw_it() -> None:
    assert attribute(span(kind=Kind.LLM), "openinference.span.kind") == "LLM"


@pytest.mark.parametrize(
    ("value", "read_back"),
    [
        ("model-one", "model-one"),
        (150, 150),
        (True, True),
        (False, False),
        (("TRIAGE-3", "TRIAGE-4"), ("TRIAGE-3", "TRIAGE-4")),
    ],
)
def test_span_attribute_keeps_its_type(value: Attribute, read_back: object) -> None:
    assert attribute(span(attributes={"desk.held": value}), "desk.held") == read_back


def test_span_attribute_that_is_true_is_not_sent_as_a_number() -> None:
    held = only(span(attributes={"desk.held": True})).attributes

    assert next(each.value.WhichOneof("value") for each in held if each.key == "desk.held") == (
        "bool_value"
    )
