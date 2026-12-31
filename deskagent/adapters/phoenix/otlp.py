"""Builds the OpenTelemetry message that Phoenix takes at /v1/traces.

The desk builds it itself: OpenTelemetry's own sender retries, and that cannot be switched off.
"""

from collections.abc import Sequence
from datetime import UTC, datetime

from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.common.v1.common_pb2 import (
    AnyValue,
    ArrayValue,
    InstrumentationScope,
    KeyValue,
)
from opentelemetry.proto.resource.v1.resource_pb2 import Resource
from opentelemetry.proto.trace.v1.trace_pb2 import ResourceSpans, ScopeSpans, Status
from opentelemetry.proto.trace.v1.trace_pb2 import Span as SentSpan

from deskagent.observability.phoenix_spans import Attribute, Span

CONTENT_TYPE = "application/x-protobuf"  # the only one Phoenix takes
_PROJECT = "openinference.project.name"  # Phoenix files a span under the project named here
_KIND = "openinference.span.kind"
_SERVICE = "deskagent"


def encode(project: str, spans: Sequence[Span]) -> bytes:
    resource = Resource(attributes=[_pair(_PROJECT, project), _pair("service.name", _SERVICE)])
    scope = ScopeSpans(
        scope=InstrumentationScope(name=_SERVICE), spans=[_sent(span) for span in spans]
    )
    held = ResourceSpans(resource=resource, scope_spans=[scope])
    return bytes(ExportTraceServiceRequest(resource_spans=[held]).SerializeToString())


def _sent(span: Span) -> SentSpan:
    code = Status.STATUS_CODE_ERROR if span.failed else Status.STATUS_CODE_OK
    return SentSpan(
        trace_id=span.trace_id,
        span_id=span.span_id,
        parent_span_id=span.parent_id or b"",
        name=span.name,
        kind=SentSpan.SPAN_KIND_INTERNAL,
        start_time_unix_nano=_nanoseconds(span.start),
        end_time_unix_nano=_nanoseconds(span.end),
        attributes=[
            _pair(_KIND, span.kind.value),
            *(_pair(name, value) for name, value in span.attributes.items()),
        ],
        status=Status(code=code),
    )


def _nanoseconds(at: datetime) -> int:
    """Whole microseconds first, so no rounding of a fraction can move a time."""
    since = at.replace(tzinfo=UTC) - datetime(1970, 1, 1, tzinfo=UTC)
    return (since.days * 86_400_000_000 + since.seconds * 1_000_000 + since.microseconds) * 1000


def _pair(name: str, value: Attribute) -> KeyValue:
    return KeyValue(key=name, value=_value(value))


def _value(value: Attribute) -> AnyValue:
    if isinstance(value, bool):  # before int: True is an int too
        return AnyValue(bool_value=value)
    if isinstance(value, int):
        return AnyValue(int_value=value)
    if isinstance(value, str):
        return AnyValue(string_value=value)
    return AnyValue(array_value=ArrayValue(values=[AnyValue(string_value=each) for each in value]))
