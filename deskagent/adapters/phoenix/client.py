"""Sends to the Arize Phoenix on this machine: one request, a time limit and a breaker.

Nothing is sent a second time. A span that was not taken is in the run folder, and loading the
folder sends it again under the same ID. Phoenix says 200 once it has received spans, before it
stores them, so an answer is never proof that a span is there.
"""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager

import httpx

from deskagent.adapters.phoenix.otlp import CONTENT_TYPE, encode
from deskagent.contracts import Agent, RequestContext, ResilienceEvent
from deskagent.observability.phoenix_spans import Label, Span
from deskagent.ports import ServiceUnreachable, UnexpectedReply
from deskagent.resilience.breaker import Breaker, Request
from deskagent.resilience.deadline import DeadlinePassed, within
from deskagent.settings import PhoenixSettings

_logger = logging.getLogger(__name__)
_CONTEXT = RequestContext(client=Agent.ORCHESTRATOR)
_SPANS, _READY = "/v1/traces", "/readyz"
# Not at once: Phoenix stores a span a moment after it says 200, and looks again for the span.
_LABELS = "/v1/span_annotations?sync=false"
_BY_CODE = "CODE"  # who made a label: our code, from the checker's report


class BreakerLog:
    """Where Phoenix's breaker reports. Not the traces: a run's folder is the same with or
    without Phoenix, so each event keeps its place in the trace file."""

    async def report(
        self,
        dependency: str,
        event: ResilienceEvent,
        context: RequestContext,
        *,
        attempt: int | None = None,
    ) -> None:
        if event in (ResilienceEvent.OPENED, ResilienceEvent.CLOSED):
            _logger.warning("%s: its breaker %s", dependency, event.value)


class Phoenix:
    def __init__(
        self, http: httpx.AsyncClient, settings: PhoenixSettings, breaker: Breaker
    ) -> None:
        self._http = http
        self._settings = settings
        self._breaker = breaker

    async def send(self, project: str, spans: Sequence[Span]) -> None:
        """Raises ServiceUnreachable, UnexpectedReply or CircuitOpen. Never sends twice."""
        if not spans:
            return
        body, kind = encode(project, spans), {"Content-Type": CONTENT_TYPE}
        await self._guarded(lambda: self._http.post(_SPANS, content=body, headers=kind))

    async def label(self, labels: Sequence[Label]) -> None:
        """Raises what `send` raises. Phoenix drops a label whose span never arrives."""
        if not labels:
            return
        body = {"data": [_as_sent(label) for label in labels]}
        await self._guarded(lambda: self._http.post(_LABELS, json=body))

    async def answers(self) -> bool:
        """Asked once before a run, to warn. It is not a request the breaker counts."""
        try:
            return (await self._ask(lambda: self._http.get(_READY))).is_success
        except ServiceUnreachable:
            return False

    async def _guarded(self, post: Callable[[], Awaitable[httpx.Response]]) -> None:
        async def work() -> None:
            response = await self._ask(post)
            if response.is_server_error:
                raise ServiceUnreachable
            if not response.is_success:
                raise UnexpectedReply  # such as 401: this Phoenix asks for a key

        # A span that is sent again changes nothing, so any send may be the breaker's probe.
        await self._breaker.send(_CONTEXT, Request.READ, work)

    async def _ask(self, request: Callable[[], Awaitable[httpx.Response]]) -> httpx.Response:
        try:
            return await within(self._settings.timeout_seconds, request)
        except (httpx.RequestError, DeadlinePassed):
            raise ServiceUnreachable from None


def _as_sent(label: Label) -> dict[str, object]:
    return {
        "span_id": label.span_id.hex(),
        "name": label.name,
        "annotator_kind": _BY_CODE,
        "result": {
            "label": label.label,
            "score": label.score,
            "explanation": label.explanation,
        },
        "identifier": "",
    }


@asynccontextmanager
async def open_phoenix(settings: PhoenixSettings, breaker: Breaker) -> AsyncIterator[Phoenix]:
    """It follows no redirect and uses no proxy, so nothing goes anywhere but this machine."""
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    async with httpx.AsyncClient(
        base_url=str(settings.url),
        timeout=settings.timeout_seconds,
        follow_redirects=False,
        trust_env=False,
    ) as http:
        yield Phoenix(http, settings, breaker)
