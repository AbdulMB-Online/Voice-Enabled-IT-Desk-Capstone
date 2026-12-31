"""Sending traces while a run goes on: nothing waits for Phoenix, and nothing is sent twice."""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime, timedelta
from typing import Any

import pytest
from support.broken_service import hang_up, reply, stall
from support.phoenix import PhoenixServer, phoenix_server, phoenix_settings
from support.resilience import Heard
from support.timing import ManualTimer

from deskagent.adapters.phoenix.client import open_phoenix
from deskagent.adapters.phoenix.mirror import PhoenixMirror, Sent
from deskagent.contracts import Agent, CallId, GuardTrace, ModelRole, ModelTrace, TraceEvent
from deskagent.observability.phoenix_spans import OUTSIDE_CALLS
from deskagent.ports import ModelText
from deskagent.resilience.breaker import Breaker

AT = datetime(2026, 3, 2, 9, 30)
RUN, PROJECT = "a" * 32, "desk-offline-run"
CALL, OTHER = CallId("CALL-B001"), CallId("CALL-B002")

Open = Callable[..., AbstractAsyncContextManager[PhoenixMirror]]


def event(call: CallId | None = CALL, after: float = 0, took: int | None = None) -> TraceEvent:
    return TraceEvent(
        call_id=call,
        client=Agent.TRIAGE,
        at=AT + timedelta(seconds=after),
        duration_ms=took,
        detail=GuardTrace(guard="confirmation", reason="no_yes"),
    )


@pytest.fixture
def server() -> AsyncIterator[PhoenixServer]:
    with phoenix_server() as running:
        yield running


@pytest.fixture
def mirror(server: PhoenixServer) -> Open:
    @asynccontextmanager
    async def opened(**changes: Any) -> AsyncIterator[PhoenixMirror]:
        settings = phoenix_settings(server.url, **changes)
        breaker = Breaker("phoenix", settings.breaker, ManualTimer(), Heard())
        async with open_phoenix(settings, breaker) as phoenix:
            yield PhoenixMirror(phoenix, settings, RUN, PROJECT)

    return opened


async def test_mirror_sends_each_event_the_trace_file_holds(
    mirror: Open, server: PhoenixServer
) -> None:
    async with mirror() as traces:
        traces.placed(0, event())
        traces.placed(1, event())
        await traces.finish()

    assert [kept.attributes["desk.position"] for kept in server.in_project(PROJECT)] == [0, 1]


async def test_mirror_sends_nothing_about_a_call_that_is_still_open_but_its_events(
    mirror: Open, server: PhoenixServer
) -> None:
    async with mirror() as traces:
        traces.placed(0, event())
        await traces.finish()

    assert server.named(CALL) == []


async def test_mirror_sends_the_span_of_a_call_once_it_is_closed(
    mirror: Open, server: PhoenixServer
) -> None:
    async with mirror() as traces:
        traces.placed(0, event())
        traces.placed(1, event(OTHER))
        traces.placed(2, event())
        traces.closed(CALL)
        await traces.finish()

    (call,) = server.named(CALL)
    (block,) = server.children_of(call)
    assert [kept.attributes["desk.position"] for kept in server.children_of(block)] == [0, 2]


async def test_mirror_gives_the_span_of_a_call_the_time_from_its_first_event_to_its_last(
    mirror: Open, server: PhoenixServer
) -> None:
    async with mirror() as traces:
        traces.placed(0, event(after=10, took=500))
        traces.placed(1, event(after=2))
        traces.placed(2, event(after=4, took=1000))
        traces.closed(CALL)
        await traces.finish()

    (call,) = server.named(CALL)
    assert call.end_ns - call.start_ns == 8_500_000_000


async def test_mirror_sends_the_span_of_a_call_only_once(
    mirror: Open, server: PhoenixServer
) -> None:
    async with mirror() as traces:
        traces.placed(0, event())
        traces.closed(CALL)
        traces.placed(1, event(after=30))
        traces.closed(CALL)
        await traces.finish()

    # Two events, each in a block of its own because the call was closed between them, and the
    # call's span once.
    assert server.received == 5


async def test_mirror_sends_no_span_for_a_closed_call_it_holds_no_event_of(
    mirror: Open, server: PhoenixServer
) -> None:
    async with mirror() as traces:
        traces.closed(CALL)
        await traces.finish()

    assert server.received == 0


async def test_mirror_sends_the_span_above_what_was_outside_any_call_once_the_run_is_complete(
    mirror: Open, server: PhoenixServer
) -> None:
    async with mirror() as traces:
        traces.placed(0, event(None))
        traces.placed(1, event(None, after=3))
        traces.completed()
        await traces.finish()

    (run,) = server.named(OUTSIDE_CALLS)
    assert len(server.children_of(run)) == 2


async def test_mirror_sends_the_block_of_an_agent_once_another_agent_takes_over(
    mirror: Open, server: PhoenixServer
) -> None:
    async with mirror() as traces:
        traces.placed(0, event())
        traces.placed(1, event().model_copy(update={"client": Agent.CRITIC}))
        await traces.finish()

    assert [(kept.name, kept.attributes["desk.events"]) for kept in server.named("triage")] == [
        ("triage", 1)
    ]


async def test_mirror_keeps_back_the_block_an_open_call_is_still_in(
    mirror: Open, server: PhoenixServer
) -> None:
    async with mirror() as traces:
        traces.placed(0, event())
        traces.placed(1, event().model_copy(update={"client": Agent.CRITIC}))
        await traces.finish()

    assert server.named("critic") == []


MODEL = TraceEvent(
    call_id=CALL,
    client=Agent.CRITIC,
    at=AT,
    duration_ms=900,
    detail=ModelTrace(
        role=ModelRole.CRITIC, prompt="review", prompt_version="v5", prompt_hash="abc", model="one"
    ),
)
TEXT = ModelText(system="Review the plan.", user='{"plan": "link"}', answer='{"approved": true}')


async def test_mirror_shows_the_text_of_a_model_request_on_the_span_of_its_event(
    mirror: Open, server: PhoenixServer
) -> None:
    async with mirror() as traces:
        traces.model_text(MODEL, TEXT)
        traces.placed(0, MODEL)
        await traces.finish()

    (kept,) = server.named("model critic")
    assert (kept.attributes["input.value"], kept.attributes["output.value"]) == (
        '{"plan": "link"}',
        '{"approved": true}',
    )


async def test_mirror_shows_the_text_only_on_the_event_it_was_given_for(
    mirror: Open, server: PhoenixServer
) -> None:
    another = MODEL.model_copy()

    async with mirror() as traces:
        traces.model_text(MODEL, TEXT)
        traces.placed(0, another)
        traces.placed(1, MODEL)
        await traces.finish()

    assert [
        "input.value" in kept.attributes
        for kept in sorted(
            server.named("model critic"), key=lambda k: k.attributes["desk.position"]
        )
    ] == [False, True]


async def test_mirror_forgets_the_text_of_an_event_the_trace_file_never_held(
    mirror: Open, server: PhoenixServer
) -> None:
    async with mirror() as traces:
        traces.model_text(MODEL, TEXT)
        await traces.finish()

        assert traces.texts_waiting == 0


async def test_mirror_sends_no_span_above_what_was_outside_any_call_in_a_run_left_incomplete(
    mirror: Open, server: PhoenixServer
) -> None:
    async with mirror() as traces:
        traces.placed(0, event(None))
        await traces.finish()

    assert server.named(OUTSIDE_CALLS) == []


async def test_mirror_sends_at_most_a_batch_in_one_request(
    mirror: Open, server: PhoenixServer
) -> None:
    async with mirror(batch_spans=2) as traces:
        for position in range(5):
            traces.placed(position, event())
        await traces.finish()

    assert len(server.requests) == 3


async def test_mirror_says_how_many_spans_phoenix_took(mirror: Open) -> None:
    async with mirror() as traces:
        traces.placed(0, event())
        traces.placed(1, event())
        traces.closed(CALL)

        assert await traces.finish() == Sent(sent=4, dropped=0)  # with their block and the call


async def test_mirror_drops_what_does_not_fit_in_its_waiting_list(mirror: Open) -> None:
    async with mirror(waiting_spans=2) as traces:
        for position in range(5):
            traces.placed(position, event())

        assert await traces.finish() == Sent(sent=2, dropped=3)


@pytest.mark.parametrize("broken", [hang_up, reply(503, ""), reply(401, "")])
async def test_mirror_drops_what_phoenix_does_not_take(
    mirror: Open, server: PhoenixServer, broken: object
) -> None:
    server.instead = broken  # type: ignore[assignment]

    async with mirror() as traces:
        traces.placed(0, event())
        traces.placed(1, event())

        assert await traces.finish() == Sent(sent=0, dropped=2)


async def test_mirror_never_sends_a_dropped_span_again(mirror: Open, server: PhoenixServer) -> None:
    server.instead = reply(503, "")

    async with mirror() as traces:
        traces.placed(0, event())
        await traces.finish()

    assert server.requests == ["/v1/traces"]


async def test_mirror_goes_on_sending_once_phoenix_answers_again(
    mirror: Open, server: PhoenixServer
) -> None:
    server.faults.append(reply(503, ""))

    async with mirror(batch_spans=1) as traces:
        traces.placed(0, event())
        traces.placed(1, event())

        assert await traces.finish() == Sent(sent=1, dropped=1)


async def test_mirror_stops_waiting_for_a_slow_phoenix_when_the_run_ends(
    mirror: Open, server: PhoenixServer
) -> None:
    server.instead = stall

    async with mirror(finish_seconds=0.05, batch_spans=1) as traces:
        for position in range(4):
            traces.placed(position, event())

        assert await traces.finish() == Sent(sent=0, dropped=4)


async def test_mirror_takes_an_event_without_waiting_while_phoenix_is_down(
    mirror: Open, server: PhoenixServer
) -> None:
    server.instead = stall

    async with mirror(finish_seconds=0.05) as traces:
        traces.placed(0, event())  # not awaited: the call that recorded it goes straight on
        sent = await traces.finish()

    assert sent.dropped == 1


class Faulty:
    """A sender with a fault of its own, which is not an answer from Phoenix."""

    async def send(self, project: str, spans: object) -> None:
        raise RuntimeError("a fault in the sender")


async def test_mirror_counts_what_a_fault_in_the_sender_lost(server: PhoenixServer) -> None:
    traces = PhoenixMirror(Faulty(), phoenix_settings(server.url), RUN, PROJECT)  # type: ignore[arg-type]
    traces.placed(0, event())
    traces.placed(1, event())

    assert await traces.finish() == Sent(sent=0, dropped=2)


async def test_mirror_that_is_stopped_drops_what_is_left_without_waiting(
    mirror: Open, server: PhoenixServer
) -> None:
    server.instead = stall

    async with mirror(finish_seconds=60) as traces:
        traces.placed(0, event())
        traces.placed(1, event())

        assert await traces.stop() == Sent(sent=0, dropped=2)
