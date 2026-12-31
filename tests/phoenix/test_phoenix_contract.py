"""What the desk relies on Phoenix to do, asked of the pretend Phoenix and of the real one.

Every other test uses the pretend one. These show that it keeps spans as the real one does:
`make check-phoenix` runs them against Arize Phoenix in Docker (docs/adr/phoenix-traces.md).
"""

import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import uuid4

import httpx
import pytest
from support.phoenix import PhoenixServer, phoenix_server, phoenix_settings
from support.resilience import Heard
from support.timing import ManualTimer

from deskagent.adapters.phoenix.client import Phoenix, open_phoenix
from deskagent.contracts import Agent, CallId, GuardTrace, ModelRole, ModelTrace, TraceEvent
from deskagent.observability.phoenix_spans import (
    Span,
    checker_labels,
    project_name,
    run_spans,
    trace_id,
)
from deskagent.ports import ModelText
from deskagent.resilience.breaker import Breaker

TEXT = ModelText(system="Name the fault.", user='{"said": "no sound"}', answer='{"code": "audio"}')
REAL_URL = os.environ.get("PHOENIX_TEST_URL", "http://127.0.0.1:56006")
CALL = CallId("CALL-B001")
PATIENCE = 20.0  # seconds: the real one stores a span a moment after it takes it

_QUERY = """
query ($project: String!, $trace: ID!) {
  getProjectByName(name: $project) {
    recordCount
    trace(traceId: $trace) {
      rootSpan {
        name parentId spanAnnotations { name }
        descendants(first: 100) { edges { node { spanId } } }
      }
    }
    spans(first: 10, filterCondition: "span_kind == 'LLM'") {
      edges { node { input { value } output { value } } }
    }
  }
}
"""


@dataclass(frozen=True)
class Held:
    """What Phoenix holds of one call of one project. All zero and empty when it holds nothing."""

    spans: int = 0  # in the whole project
    root: str = ""  # the name of the span at the top of the call's trace
    under_root: int = 0  # every span below it, at any depth
    labels: frozenset[str] = frozenset()
    model_text: tuple[str, str] | None = None  # what the model span shows as sent and answered


class View(Protocol):
    async def held(self, project: str, trace: bytes) -> Held: ...

    async def settled(self) -> None:
        """Returns once anything already sent would have been stored."""
        ...


class PretendView:
    def __init__(self, server: PhoenixServer) -> None:
        self._server = server

    async def held(self, project: str, trace: bytes) -> Held:
        spans = self._server.in_project(project)
        roots = [span for span in spans if span.trace_id == trace and span.parent_id is None]
        shown = [
            (span.attributes["input.value"], span.attributes["output.value"])
            for span in spans
            if "input.value" in span.attributes
        ]
        text = shown[0] if shown else None
        if not roots:
            return Held(spans=len(spans), model_text=text)
        return Held(
            spans=len(spans),
            root=roots[0].name,
            under_root=self._below(roots[0]),
            labels=frozenset(self._server.labels_of(roots[0])),
            model_text=text,
        )

    def _below(self, span: Any) -> int:
        under = self._server.children_of(span)
        return len(under) + sum(self._below(each) for each in under)

    async def settled(self) -> None:
        """It stores at once."""


class RealView:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def held(self, project: str, trace: bytes) -> Held:
        asked = {"query": _QUERY, "variables": {"project": project, "trace": trace.hex()}}
        answer = (await self._http.post("/graphql", json=asked)).json()
        found: dict[str, Any] | None = (answer.get("data") or {}).get("getProjectByName")
        if found is None:
            return Held()
        root = (found["trace"] or {}).get("rootSpan")
        shown = [edge["node"] for edge in found["spans"]["edges"] if edge["node"]["input"]]
        text = (shown[0]["input"]["value"], shown[0]["output"]["value"]) if shown else None
        if root is None or root["parentId"] is not None:
            # No span above the others yet: Phoenix lists the trace under its earliest event.
            return Held(spans=found["recordCount"], model_text=text)
        return Held(
            spans=found["recordCount"],
            root=root["name"],
            under_root=len(root["descendants"]["edges"]),
            labels=frozenset(label["name"] for label in root["spanAnnotations"]),
            model_text=text,
        )

    async def settled(self) -> None:
        await asyncio.sleep(2)


@dataclass(frozen=True)
class UnderTest:
    phoenix: Phoenix
    view: View
    run_id: str  # new for each test, so nothing an earlier test sent is in the way

    @property
    def project(self) -> str:
        return project_name("offline", self.run_id)

    @property
    def trace(self) -> bytes:
        return trace_id(self.run_id, CALL)

    def spans(self) -> list[Span]:
        """Five events of one call, the last a model request with its text. Then the block of
        the agent they belong to, and last the span of the call itself."""
        at = datetime(2026, 3, 2, 9, 30)
        asked = ModelTrace(
            role=ModelRole.TRIAGE, prompt="symptom", prompt_version="2", prompt_hash="abc"
        )
        events = [
            TraceEvent(
                call_id=CALL,
                client=Agent.TRIAGE,
                at=at + timedelta(seconds=place),
                detail=asked if place == 4 else GuardTrace(guard="confirmation", reason="no_yes"),
            )
            for place in range(5)
        ]
        return run_spans(self.run_id, enumerate(events), {CALL}, complete=False, texts={4: TEXT})

    async def holds(self, wanted: Callable[[Held], bool], project: str | None = None) -> Held:
        """What Phoenix holds once it is as wanted, or what it holds when patience runs out."""
        waited = 0.0
        while True:
            held = await self.view.held(project or self.project, self.trace)
            if wanted(held) or waited >= PATIENCE:
                return held
            await asyncio.sleep(0.25)
            waited += 0.25


def _breaker(settings: Any) -> Breaker:
    return Breaker("phoenix", settings.breaker, ManualTimer(), Heard())


@pytest.fixture(params=["pretend", pytest.param("real", marks=pytest.mark.phoenix)])
async def under_test(request: pytest.FixtureRequest) -> AsyncIterator[UnderTest]:
    run_id = uuid4().hex
    if request.param == "pretend":
        with phoenix_server() as server:
            settings = phoenix_settings(server.url)
            async with open_phoenix(settings, _breaker(settings)) as phoenix:
                yield UnderTest(phoenix, PretendView(server), run_id)
        return
    settings = phoenix_settings(REAL_URL, timeout_seconds=10)
    async with (
        httpx.AsyncClient(base_url=REAL_URL, timeout=10, trust_env=False) as http,
        open_phoenix(settings, _breaker(settings)) as phoenix,
    ):
        yield UnderTest(phoenix, RealView(http), run_id)


Send = Callable[[list[Span]], Awaitable[None]]


async def test_phoenix_keeps_every_span_it_is_sent(under_test: UnderTest) -> None:
    await under_test.phoenix.send(under_test.project, under_test.spans())

    assert (await under_test.holds(lambda held: held.spans == 7)).spans == 7


async def test_phoenix_keeps_one_copy_of_a_span_that_is_sent_again(under_test: UnderTest) -> None:
    for _ in range(3):
        await under_test.phoenix.send(under_test.project, under_test.spans())
    await under_test.holds(lambda held: held.spans >= 7)
    await under_test.view.settled()

    assert (await under_test.holds(lambda held: True)).spans == 7


async def test_phoenix_puts_spans_that_come_late_above_the_events_it_already_held(
    under_test: UnderTest,
) -> None:
    """The block of an agent and the span of the call are sent after the events under them."""
    *events, block, call = under_test.spans()
    await under_test.phoenix.send(under_test.project, events)
    await under_test.holds(lambda held: held.spans == 5)

    await under_test.phoenix.send(under_test.project, [block, call])

    held = await under_test.holds(lambda held: held.under_root == 6)
    assert (held.root, held.under_root) == (CALL, 6)


async def test_phoenix_has_no_span_above_the_events_of_a_call_that_is_still_open(
    under_test: UnderTest,
) -> None:
    *events, _, _ = under_test.spans()

    await under_test.phoenix.send(under_test.project, events)

    held = await under_test.holds(lambda held: held.spans == 5)
    assert (held.spans, held.root) == (5, "")


async def test_phoenix_keeps_no_second_copy_of_a_span_in_another_project(
    under_test: UnderTest,
) -> None:
    """Why the run is part of every span ID."""
    await under_test.phoenix.send(under_test.project, under_test.spans())
    await under_test.holds(lambda held: held.spans == 7)

    await under_test.phoenix.send(f"{under_test.project}-again", under_test.spans())
    await under_test.view.settled()

    assert (await under_test.holds(lambda held: True, f"{under_test.project}-again")).spans == 0


async def test_phoenix_puts_the_checker_results_on_the_span_of_the_call(
    under_test: UnderTest,
) -> None:
    labels = checker_labels(
        under_test.run_id, CALL, passed=True, checks={"outcome": True}, violations=()
    )
    await under_test.phoenix.send(under_test.project, under_test.spans())

    await under_test.phoenix.label(labels)

    held = await under_test.holds(lambda held: len(held.labels) == 3)
    assert held.labels == {"checker", "checker outcome", "checker violations"}


async def test_phoenix_keeps_one_label_of_a_name_when_it_is_sent_again(
    under_test: UnderTest,
) -> None:
    labels = checker_labels(
        under_test.run_id, CALL, passed=True, checks={"outcome": True}, violations=()
    )
    await under_test.phoenix.send(under_test.project, under_test.spans())
    await under_test.holds(lambda held: held.spans == 7)

    await under_test.phoenix.label(labels)
    await under_test.phoenix.label(labels)
    await under_test.holds(lambda held: len(held.labels) == 3)
    await under_test.view.settled()

    assert len((await under_test.holds(lambda held: True)).labels) == 3


async def test_phoenix_shows_what_a_model_was_sent_and_what_it_answered(
    under_test: UnderTest,
) -> None:
    await under_test.phoenix.send(under_test.project, under_test.spans())

    held = await under_test.holds(lambda held: held.model_text is not None)
    assert held.model_text == ('{"said": "no sound"}', '{"code": "audio"}')
