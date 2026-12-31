"""The desk's own sender to Phoenix: one request, a time limit, a breaker and no retries."""

from collections.abc import AsyncIterator
from datetime import datetime

import pytest
from support.broken_service import hang_up, reply, stall
from support.phoenix import PhoenixServer, phoenix_server, phoenix_settings
from support.resilience import Heard
from support.timing import ManualTimer

from deskagent.adapters.phoenix.client import Phoenix, open_phoenix
from deskagent.contracts import ResilienceEvent
from deskagent.observability.phoenix_spans import Kind, Label, Span
from deskagent.ports import CircuitOpen, PortError, ServiceUnreachable, UnexpectedReply
from deskagent.resilience.breaker import Breaker

AT = datetime(2026, 3, 2, 9, 30)
PROJECT = "desk-offline-run"


def span(number: int = 1) -> Span:
    return Span(
        trace_id=b"t" * 16,
        span_id=number.to_bytes(8, "big"),
        parent_id=None,
        name=f"span {number}",
        kind=Kind.CHAIN,
        start=AT,
        end=AT,
        failed=False,
        attributes={},
    )


@pytest.fixture
def server() -> AsyncIterator[PhoenixServer]:
    with phoenix_server() as running:
        yield running


@pytest.fixture
def heard() -> Heard:
    return Heard()


@pytest.fixture
async def phoenix(server: PhoenixServer, heard: Heard) -> AsyncIterator[Phoenix]:
    settings = phoenix_settings(server.url)
    breaker = Breaker("phoenix", settings.breaker, ManualTimer(), heard)
    async with open_phoenix(settings, breaker) as opened:
        yield opened


async def test_send_gives_phoenix_the_spans_under_the_project(
    phoenix: Phoenix, server: PhoenixServer
) -> None:
    await phoenix.send(PROJECT, [span(1), span(2)])

    assert [kept.name for kept in server.in_project(PROJECT)] == ["span 1", "span 2"]


async def test_send_of_no_spans_asks_phoenix_nothing(
    phoenix: Phoenix, server: PhoenixServer
) -> None:
    await phoenix.send(PROJECT, [])

    assert server.requests == []


@pytest.mark.parametrize("broken", [hang_up, stall, reply(503, ""), reply(500, "")])
async def test_send_to_a_phoenix_that_does_not_answer_says_it_is_unreachable(
    phoenix: Phoenix, server: PhoenixServer, broken: object
) -> None:
    server.instead = broken  # type: ignore[assignment]

    with pytest.raises(ServiceUnreachable):
        await phoenix.send(PROJECT, [span()])


@pytest.mark.parametrize("status", [401, 415, 422])
async def test_send_that_phoenix_refuses_says_the_answer_was_not_expected(
    phoenix: Phoenix, server: PhoenixServer, status: int
) -> None:
    server.instead = reply(status, "")

    with pytest.raises(UnexpectedReply):
        await phoenix.send(PROJECT, [span()])


async def test_send_that_failed_is_not_sent_again(phoenix: Phoenix, server: PhoenixServer) -> None:
    server.instead = reply(503, "")

    with pytest.raises(PortError):
        await phoenix.send(PROJECT, [span()])

    assert server.requests == ["/v1/traces"]


async def test_send_is_stopped_by_the_breaker_once_phoenix_keeps_failing(
    phoenix: Phoenix, server: PhoenixServer
) -> None:
    server.instead = hang_up
    for _ in range(3):
        with pytest.raises(ServiceUnreachable):
            await phoenix.send(PROJECT, [span()])

    with pytest.raises(CircuitOpen):
        await phoenix.send(PROJECT, [span()])


async def test_send_stopped_by_the_breaker_never_reaches_phoenix(
    phoenix: Phoenix, server: PhoenixServer
) -> None:
    server.instead = hang_up
    for _ in range(4):
        with pytest.raises(PortError):
            await phoenix.send(PROJECT, [span()])

    assert len(server.requests) == 3


async def test_send_that_phoenix_refuses_does_not_count_towards_the_breaker(
    phoenix: Phoenix, server: PhoenixServer, heard: Heard
) -> None:
    server.instead = reply(401, "")
    for _ in range(5):
        with pytest.raises(UnexpectedReply):
            await phoenix.send(PROJECT, [span()])

    assert ResilienceEvent.OPENED not in heard.events


async def test_label_gives_phoenix_a_label_for_the_span(
    phoenix: Phoenix, server: PhoenixServer
) -> None:
    await phoenix.label([Label(span(7).span_id, "outcome", "pass", 1.0, "as labelled")])

    assert server.labels == {
        ("0000000000000007", "outcome"): {
            "span_id": "0000000000000007",
            "name": "outcome",
            "annotator_kind": "CODE",
            "result": {"label": "pass", "score": 1.0, "explanation": "as labelled"},
            "identifier": "",
        }
    }


async def test_label_asks_phoenix_to_wait_for_a_span_it_has_not_stored_yet(
    phoenix: Phoenix, server: PhoenixServer
) -> None:
    await phoenix.label([Label(span().span_id, "outcome", "pass", 1.0, "")])

    assert server.requests == ["/v1/span_annotations?sync=false"]


async def test_label_that_phoenix_does_not_take_says_it_is_unreachable(
    phoenix: Phoenix, server: PhoenixServer
) -> None:
    server.instead = hang_up

    with pytest.raises(ServiceUnreachable):
        await phoenix.label([Label(span().span_id, "outcome", "pass", 1.0, "")])


async def test_answers_is_true_for_a_phoenix_that_is_ready(phoenix: Phoenix) -> None:
    assert await phoenix.answers()


@pytest.mark.parametrize("broken", [hang_up, stall, reply(503, ""), reply(401, "")])
async def test_answers_is_false_for_a_phoenix_that_is_not_ready(
    phoenix: Phoenix, server: PhoenixServer, broken: object
) -> None:
    server.instead = broken  # type: ignore[assignment]

    assert not await phoenix.answers()
