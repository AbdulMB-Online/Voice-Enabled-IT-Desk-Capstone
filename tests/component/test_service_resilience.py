"""Retries and the breaker, as the service adapter applies them to real requests."""

import asyncio
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler

import pytest
from support.broken_service import (
    READ_TIMEOUT,
    Behaviour,
    Broken,
    broken_service,
    hang_up,
    in_turn,
    reply,
    stall,
)
from support.resilience import OPEN_SECONDS, Heard
from support.service import resilience_for, service_settings
from support.timing import ManualTimer

from deskagent.adapters.clock import SystemClock, SystemTimer
from deskagent.adapters.memory import MemoryStores
from deskagent.adapters.mock_service import service_ports
from deskagent.bootstrap import open_backing
from deskagent.contracts import (
    Agent,
    CallContext,
    CallId,
    CloseTurn,
    EmployeeId,
    HandoffAction,
    InformTurn,
    NoteAction,
    QueueId,
    RedactedText,
    ResilienceEvent,
    ResilienceTrace,
    ResourceId,
    TicketRef,
)
from deskagent.observability.tracer import Tracer
from deskagent.ports import (
    ActionNotPermitted,
    AttemptLimitReached,
    CircuitOpen,
    IdentityUnavailable,
    NotAuthorized,
    NotFound,
    PortError,
    ServicePorts,
    ServiceUnreachable,
    Timer,
    UnexpectedReply,
    WriteAnswerLost,
    WriteOutcomeUnknown,
)
from deskagent.resilience.service import ServiceResilience
from deskagent.settings import load_settings

CTX = CallContext(call_id=CallId("CALL-1"), client=Agent.TICKET)
TEXT = RedactedText("The caller can now save files.")
RESOURCE = (
    '{"resource_id": "RES-1", "name": "Lark Spare", "service_id": "SVC-1", "owner_id": "EMP-1",'
    ' "access_levels": ["read-only"], "migration_wave": 2}'
)
ACCEPTED = '{"status": "accepted", "reference": "HO-1"}'
NO_EVENTS = '{"events": []}'

Request = Callable[[ServicePorts], Awaitable[object]]


def read(ports: ServicePorts) -> Awaitable[object]:
    return ports.catalog.resource(CTX, ResourceId("RES-1"))


def write(ports: ServicePorts) -> Awaitable[object]:
    return ports.ticket_writes.add_note(CTX, NoteAction(ticket_ref=TicketRef("IT-1")), TEXT)


def handoff(ports: ServicePorts) -> Awaitable[object]:
    return ports.handoffs.hand_off(CTX, HandoffAction(queue=QueueId("Q-1")), TEXT)


def verify(ports: ServicePorts) -> Awaitable[object]:
    return ports.identity.verify(CTX, EmployeeId("EMP-1"))


def turn(ports: ServicePorts) -> Awaitable[object]:
    return ports.caller.turn(CTX, InformTurn(say="I will note that."))


def close(ports: ServicePorts) -> Awaitable[object]:
    return ports.caller.turn(CTX, CloseTurn(say="Goodbye."))


def start(ports: ServicePorts) -> Awaitable[object]:
    return ports.caller.start(CTX)


@dataclass
class Desk:
    ports: ServicePorts
    resilience: ServiceResilience
    service: Broken
    timer: ManualTimer
    heard: Heard

    async def outcome(self, request: Request) -> object:
        """The answer, or the kind of error."""
        try:
            return await request(self.ports)
        except PortError as error:
            return type(error)

    async def lose_five_writes(self) -> None:
        for _ in range(5):
            await self.outcome(write)

    @property
    def sent(self) -> int:
        return len(self.service.paths)


@asynccontextmanager
async def desk(
    behaviour: Behaviour, timer: Timer | None = None, **changes: object
) -> AsyncIterator[Desk]:
    manual, heard = ManualTimer(), Heard()
    with broken_service(behaviour) as service:
        settings = service_settings(service.url, READ_TIMEOUT, **changes)
        resilience = resilience_for(settings, timer=timer or manual, listener=heard)
        tracer = Tracer(MemoryStores().ports().traces, SystemClock())
        async with service_ports(settings, resilience, tracer) as ports:
            yield Desk(ports, resilience, service, manual, heard)


async def test_read_with_no_answer_is_sent_three_times_and_no_more() -> None:
    async with desk(hang_up) as at:
        await at.outcome(read)

    assert at.sent == 3


async def test_read_with_no_answer_ends_as_unreachable() -> None:
    async with desk(hang_up) as at:
        assert await at.outcome(read) is ServiceUnreachable


@pytest.mark.parametrize("failure", [hang_up, reply(500, "<html>"), reply(503, "{}")])
async def test_read_answered_on_a_later_attempt_gives_the_record(failure: Behaviour) -> None:
    async with desk(in_turn(failure, reply(200, RESOURCE))) as at:
        found = await at.outcome(read)

    assert (getattr(found, "resource_id", found), at.sent) == ("RES-1", 2)


@pytest.mark.parametrize("request_", [write, handoff, verify, turn, close, start])
async def test_anything_but_a_read_is_sent_once(request_: Request) -> None:
    async with desk(hang_up) as at:
        await at.outcome(request_)

    assert at.sent == 1


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (reply(404, '{"error": "not_found"}'), NotFound),
        (reply(403, '{"error": "not_authorized_for_record"}'), NotAuthorized),
        (reply(200, "not json"), UnexpectedReply),
    ],
)
async def test_read_that_was_answered_is_not_sent_again(
    answer: Behaviour, error: type[PortError]
) -> None:
    async with desk(answer) as at:
        result = await at.outcome(read)

    assert (result, at.sent) == (error, 1)


async def test_read_retries_are_reported_with_their_attempt() -> None:
    async with desk(hang_up) as at:
        await at.outcome(read)

    assert [(event, attempt) for _, event, _, attempt in at.heard.reports] == [
        (ResilienceEvent.RETRY, 2),
        (ResilienceEvent.RETRY, 3),
    ]


async def test_read_waits_between_attempts() -> None:
    async with desk(hang_up) as at:
        await at.outcome(read)

    assert len(at.timer.waits) == 2


async def test_read_is_cut_off_at_its_deadline() -> None:
    reads = {
        "attempts": 3,
        "deadline_seconds": 0.1,
        "backoff": {"base_seconds": 1, "cap_seconds": 1},
    }
    timer = SystemTimer()
    async with desk(stall, timer, reads=reads) as at:
        before = timer.elapsed()
        result = await at.outcome(read)
        took = timer.elapsed() - before

    assert (result, at.sent, took < READ_TIMEOUT) == (ServiceUnreachable, 1, True)


@pytest.mark.parametrize(
    ("request_", "status", "code", "error"),
    [
        (read, 403, "not_authorized_for_record", NotAuthorized),
        (write, 403, "action_not_permitted", ActionNotPermitted),
        (verify, 429, "attempt_limit", AttemptLimitReached),
        (verify, 503, "identity_service_unavailable", IdentityUnavailable),
        (write, 504, "gateway_timeout", WriteOutcomeUnknown),
        (read, 404, "not_found", NotFound),
    ],
)
async def test_scripted_refusal_never_trips_the_breaker(
    request_: Request, status: int, code: str, error: type[PortError]
) -> None:
    async with desk(reply(status, f'{{"error": "{code}"}}')) as at:
        results = {await at.outcome(request_) for _ in range(30)}

    assert (results, at.sent) == ({error}, 30)


async def test_five_requests_with_no_answer_open_the_breaker() -> None:
    async with desk(hang_up) as at:
        await at.lose_five_writes()
        result = await at.outcome(write)

    assert (result, at.sent) == (CircuitOpen, 5)


async def test_read_counts_once_after_its_retries_run_out() -> None:
    """Two reads of one broken record are six requests, and must not stop everyone else."""
    answers = in_turn(*[reply(500, "<html>")] * 6, reply(200, RESOURCE))
    async with desk(answers) as at:
        for _ in range(2):
            await at.outcome(read)
        found = await at.outcome(read)

    assert (getattr(found, "resource_id", found), at.sent) == ("RES-1", 7)


async def test_five_reads_with_no_answer_open_the_breaker() -> None:
    async with desk(hang_up) as at:
        for _ in range(5):
            await at.outcome(read)
        result = await at.outcome(read)

    assert (result, at.sent) == (CircuitOpen, 15)


async def test_read_answered_on_a_retry_ends_a_run_of_failures() -> None:
    lost = [hang_up] * 4
    async with desk(in_turn(*lost, hang_up, reply(200, RESOURCE), hang_up)) as at:
        for _ in range(4):
            await at.outcome(write)
        await at.outcome(read)
        await at.outcome(write)
        result = await at.outcome(write)

    assert result is WriteAnswerLost


async def test_probe_that_is_answered_on_a_retry_closes_the_breaker() -> None:
    answers = in_turn(*[hang_up] * 6, reply(200, RESOURCE))
    async with desk(answers) as at:
        await at.lose_five_writes()
        at.timer.advance(OPEN_SECONDS)
        await at.outcome(read)

    assert at.heard.events[1:] == [
        ResilienceEvent.PROBING,
        ResilienceEvent.RETRY,
        ResilienceEvent.CLOSED,
    ]


@pytest.mark.parametrize("request_", [read, write, verify, turn, start])
async def test_open_breaker_sends_none_of(request_: Request) -> None:
    async with desk(hang_up) as at:
        await at.lose_five_writes()
        result = await at.outcome(request_)

    assert (result, at.sent) == (CircuitOpen, 5)


@pytest.mark.parametrize(
    ("request_", "answer"), [(handoff, reply(200, ACCEPTED)), (close, reply(200, NO_EVENTS))]
)
async def test_open_breaker_still_sends_a_handoff_and_a_closing_turn(
    request_: Request, answer: Behaviour
) -> None:
    async with desk(in_turn(*[hang_up] * 5, answer)) as at:
        await at.lose_five_writes()
        result = await at.outcome(request_)

    assert (isinstance(result, type), at.sent) == (False, 6)


async def test_handoff_that_is_answered_does_not_close_the_breaker() -> None:
    async with desk(in_turn(*[hang_up] * 5, reply(200, ACCEPTED))) as at:
        await at.lose_five_writes()
        await at.outcome(handoff)

        assert await at.outcome(write) is CircuitOpen


async def test_read_refused_by_the_breaker_is_not_tried_again() -> None:
    async with desk(hang_up) as at:
        await at.lose_five_writes()
        await at.outcome(read)

    assert at.heard.events == [ResilienceEvent.OPENED, ResilienceEvent.REFUSED]


async def test_read_answered_after_the_open_period_closes_the_breaker() -> None:
    answers = in_turn(*[hang_up] * 5, reply(200, RESOURCE), reply(200, ACCEPTED))
    async with desk(answers) as at:
        await at.lose_five_writes()
        at.timer.advance(OPEN_SECONDS)
        await at.outcome(read)
        result = await at.outcome(handoff)

    assert (isinstance(result, type), at.heard.events[-1]) == (False, ResilienceEvent.CLOSED)


async def test_write_is_still_refused_after_the_open_period_until_a_read_is_answered() -> None:
    async with desk(in_turn(*[hang_up] * 5, reply(200, ACCEPTED))) as at:
        await at.lose_five_writes()
        at.timer.advance(OPEN_SECONDS)

        assert await at.outcome(write) is CircuitOpen


async def test_calls_waiting_for_the_service_are_let_through_by_a_read_that_is_answered() -> None:
    async with desk(in_turn(*[hang_up] * 5, reply(200, RESOURCE))) as at:
        await at.lose_five_writes()
        over = await at.resilience.outage.over(lambda: read(at.ports))

    assert (over, at.timer.waits, at.sent) == (True, [OPEN_SECONDS], 6)


async def test_app_as_wired_traces_each_retry_of_a_read() -> None:
    with broken_service(hang_up) as service:
        settings = load_settings(mode="offline", service_url=service.url)
        async with open_backing(settings) as backing:
            with pytest.raises(ServiceUnreachable):
                await read(backing.service)
            events = await backing.stores.trace_reads.all_events()

    retries = [event for event in events if isinstance(event.detail, ResilienceTrace)]
    assert [(event.call_id, event.client, event.detail) for event in retries] == [
        (
            CTX.call_id,
            Agent.TICKET,
            ResilienceTrace(dependency="service", event=ResilienceEvent.RETRY, attempt=attempt),
        )
        for attempt in (2, 3)
    ]


async def test_requests_never_open_more_connections_than_the_limit() -> None:
    # The client's service queues five new connections and refuses the rest, so calls worked at
    # once must wait their turn here, where waiting is not a failure.
    open_now, most, lock = 0, 0, threading.Lock()

    def slow(handler: BaseHTTPRequestHandler) -> None:
        nonlocal open_now, most
        with lock:
            open_now += 1
            most = max(most, open_now)
        time.sleep(0.05)
        with lock:
            open_now -= 1
        reply(200, RESOURCE)(handler)

    async with desk(slow, connections=2) as at:
        await asyncio.gather(*(at.outcome(read) for _ in range(8)))

    assert most == 2


def slowly(body: str) -> Behaviour:
    """An answer that takes a third of the read timeout."""

    def answer(handler: BaseHTTPRequestHandler) -> None:
        time.sleep(READ_TIMEOUT / 3)
        reply(200, body)(handler)

    return answer


# Six requests through one connection: the last waits for it far longer than the read timeout.
async def test_read_that_waits_for_a_connection_is_answered_and_never_sent_again() -> None:
    async with desk(slowly(RESOURCE), connections=1) as at:
        found = await asyncio.gather(*(at.outcome(read) for _ in range(6)))

    assert ([getattr(each, "resource_id", each) for each in found], at.sent) == (["RES-1"] * 6, 6)


async def test_request_that_waits_for_a_connection_is_not_a_failure_to_reach_the_service() -> None:
    async with desk(slowly(ACCEPTED), connections=1) as at:
        found = await asyncio.gather(*(at.outcome(handoff) for _ in range(6)))

    assert [each for each in found if each is ServiceUnreachable] == []


async def test_requests_that_wait_for_a_connection_tell_the_breaker_nothing() -> None:
    async with desk(slowly(RESOURCE), connections=1) as at:
        await asyncio.gather(*(at.outcome(read) for _ in range(6)))

    assert at.heard.events == []


async def test_request_waiting_for_a_connection_is_refused_once_the_breaker_opens() -> None:
    # The five that fail open the breaker. The sixth waited behind them and is never sent.
    async with desk(hang_up, connections=1) as at:
        found = await asyncio.gather(*(at.outcome(write) for _ in range(6)))

    assert (found[-1], at.sent) == (CircuitOpen, 5)
