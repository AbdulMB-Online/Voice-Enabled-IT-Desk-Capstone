"""A pretend Arize Phoenix on this computer, which keeps spans the way the real one does.

Checked against Phoenix 22.1.0 (docs/adr/phoenix-traces.md): it keeps the first copy of a
span for an ID, across every project, and says 200 whether or not it kept anything.
"""

import json
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.common.v1.common_pb2 import AnyValue
from opentelemetry.proto.trace.v1.trace_pb2 import Status

from deskagent.settings import BreakerRules, PhoenixSettings
from support.broken_service import Behaviour
from support.service import running

PROJECT = "openinference.project.name"


@dataclass(frozen=True)
class Kept:
    """One span as Phoenix holds it."""

    project: str
    trace_id: bytes
    span_id: bytes
    parent_id: bytes | None
    name: str
    start_ns: int
    end_ns: int
    failed: bool
    attributes: dict[str, Any]


@dataclass
class PhoenixServer:
    url: str = ""
    spans: dict[bytes, Kept] = field(default_factory=dict)  # by span ID, the first copy only
    labels: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    requests: list[str] = field(default_factory=list)  # the path of each, in order
    received: int = 0  # spans, kept or not
    instead: Behaviour | None = None  # for every request, in place of an answer
    faults: deque[Behaviour] = field(default_factory=deque)  # one for each request to come

    def in_project(self, project: str) -> list[Kept]:
        return [span for span in self.spans.values() if span.project == project]

    def projects(self) -> set[str]:
        return {span.project for span in self.spans.values()}

    def named(self, name: str) -> list[Kept]:
        return [span for span in self.spans.values() if span.name == name]

    def children_of(self, parent: Kept) -> list[Kept]:
        held = [span for span in self.spans.values() if span.parent_id == parent.span_id]
        return sorted(held, key=lambda span: span.start_ns)

    def labels_of(self, span: Kept) -> dict[str, dict[str, Any]]:
        mine = span.span_id.hex()
        return {name: held for (span_id, name), held in self.labels.items() if span_id == mine}

    def take_spans(self, body: bytes) -> None:
        for resource in ExportTraceServiceRequest.FromString(body).resource_spans:
            named = {held.key: held.value.string_value for held in resource.resource.attributes}
            for scope in resource.scope_spans:
                for span in scope.spans:
                    self.received += 1
                    self.spans.setdefault(
                        span.span_id,
                        Kept(
                            project=named.get(PROJECT, "default"),
                            trace_id=span.trace_id,
                            span_id=span.span_id,
                            parent_id=span.parent_span_id or None,
                            name=span.name,
                            start_ns=span.start_time_unix_nano,
                            end_ns=span.end_time_unix_nano,
                            failed=span.status.code == Status.STATUS_CODE_ERROR,
                            attributes={held.key: _plain(held.value) for held in span.attributes},
                        ),
                    )

    def take_labels(self, body: bytes) -> None:
        """A label with the same name on the same span replaces the one before it."""
        for label in json.loads(body)["data"]:
            self.labels[(label["span_id"], label["name"])] = label


def _plain(value: AnyValue) -> Any:
    kind = value.WhichOneof("value")
    if kind == "array_value":
        return tuple(item.string_value for item in value.array_value.values)
    return getattr(value, kind)


def _handler(server: PhoenixServer) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            """Says nothing."""

        def do_GET(self) -> None:
            self._answered() or self._reply(200 if self.path == "/readyz" else 404)

        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self._answered():
                return
            if self.path == "/v1/traces":
                if self.headers.get("Content-Type") != "application/x-protobuf":
                    return self._reply(415)
                server.take_spans(body)
                return self._reply(200)
            if self.path.split("?")[0] == "/v1/span_annotations":
                server.take_labels(body)
                return self._reply(200)
            self._reply(404)

        def _answered(self) -> bool:
            server.requests.append(self.path)
            broken = server.faults.popleft() if server.faults else server.instead
            if broken is None:
                return False
            broken(self)
            return True

        def _reply(self, status: int) -> None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

    return Handler


@contextmanager
def phoenix_server() -> Iterator[PhoenixServer]:
    server = PhoenixServer()
    with running(ThreadingHTTPServer(("127.0.0.1", 0), _handler(server))) as url:
        server.url = url
        yield server


def phoenix_settings(url: str, **changes: Any) -> PhoenixSettings:
    held: dict[str, Any] = {
        "enabled": True,
        "url": url,
        "model_text": True,
        "timeout_seconds": 0.5,
        "batch_spans": 50,
        "waiting_spans": 1000,
        "finish_seconds": 5,
        "breaker": BreakerRules(failures_in_a_row=3, window=10, failure_rate=0.5, open_seconds=30),
    }
    return PhoenixSettings(**{**held, **changes})
