"""Each request sent to the service leaves one trace, so a trace lines up with its audit."""

import socket
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import datetime

import pytest
from support.broken_service import Behaviour, broken_service, hang_up, in_turn, reply
from support.service import resilience_for, service_settings

from deskagent.adapters.clock import FixedClock
from deskagent.adapters.memory import MemoryStores
from deskagent.adapters.mock_service import service_ports
from deskagent.contracts import (
    Agent,
    CallContext,
    CallId,
    EmployeeId,
    EmployeeNumber,
    HandoffAction,
    HoldTurn,
    IncidentRef,
    NoteAction,
    QueueId,
    RedactedText,
    RequestTrace,
    TicketRef,
    TraceEvent,
    UnreadPart,
    UnreadTrace,
)
from deskagent.observability.tracer import Tracer
from deskagent.ports import PortError, ServicePorts

CTX = CallContext(call_id=CallId("CALL-1"), client=Agent.TICKET)
NOW = datetime(2026, 9, 3, 13, 4)
TEXT = RedactedText("The caller needs this today.")
Request = Callable[[ServicePorts], Awaitable[object]]
NOT_FOUND = reply(404, '{"error": "not_found"}')


async def traced(url: str, request: Request) -> list[TraceEvent]:
    stores, settings = MemoryStores().ports(), service_settings(url, 0.3)
    tracer = Tracer(stores.traces, FixedClock(NOW))
    async with service_ports(settings, resilience_for(settings), tracer) as ports:
        with suppress(PortError):
            await request(ports)
    return list(await stores.trace_reads.all_events())


async def details(behaviour: Behaviour, request: Request) -> list[object]:
    with broken_service(behaviour) as service:
        return [event.detail for event in await traced(service.url, request)]


@pytest.mark.parametrize(
    ("request_", "operation", "record_id"),
    [
        (lambda p: p.tickets.ticket(CTX, TicketRef("IT-1")), "get:tickets/{id}", "IT-1"),
        (
            lambda p: p.tickets.routing(CTX, TicketRef("IT-1")),
            "get:tickets/{id}/routing",
            "IT-1",
        ),
        (
            lambda p: p.directory.find_by_number(CTX, EmployeeNumber("E10001")),
            "get:directory/employees",
            None,
        ),
        (
            lambda p: p.directory.employee(CTX, EmployeeId("EMP-1001")),
            "get:directory/employees/{id}",
            "EMP-1001",
        ),
        (lambda p: p.identity.verify(CTX, EmployeeId("EMP-1001")), "post:identity/verify", None),
        (
            lambda p: p.ticket_writes.add_note(CTX, NoteAction(ticket_ref=TicketRef("IT-1")), TEXT),
            "post:tickets/{id}/notes",
            "IT-1",
        ),
        (
            lambda p: p.handoffs.hand_off(CTX, HandoffAction(queue=QueueId("Q-1")), TEXT),
            "post:handoffs",
            None,
        ),
        (
            lambda p: p.caller.turn(CTX, HoldTurn(say="One moment.")),
            "post:calls/{id}/turns",
            "CALL-1",
        ),
        (lambda p: p.catalog.sites(CTX), "get:sites", None),
    ],
)
async def test_request_is_traced_by_its_route_and_record(
    request_: Request, operation: str, record_id: str | None
) -> None:
    assert await details(NOT_FOUND, request_) == [
        RequestTrace(operation=operation, result="404", record_id=record_id)
    ]


async def test_request_is_traced_with_who_asked_and_when() -> None:
    with broken_service(NOT_FOUND) as service:
        [event] = await traced(service.url, lambda p: p.tickets.ticket(CTX, TicketRef("IT-1")))

    assert (event.call_id, event.client, event.at) == ("CALL-1", Agent.TICKET, NOW)


async def test_request_that_is_sent_again_is_traced_again() -> None:
    sent = await details(
        in_turn(hang_up, reply(503, "{}"), NOT_FOUND),
        lambda p: p.tickets.ticket(CTX, TicketRef("IT-1")),
    )

    assert [detail.result for detail in sent if isinstance(detail, RequestTrace)] == [
        "no_answer",
        "503",
        "404",
    ]


@pytest.mark.parametrize("said", ["my name is Ana", "hunter2", "it-1", "IT-1\nmore", "IT-1/../x"])
async def test_request_for_what_is_not_a_record_id_is_traced_without_it(said: str) -> None:
    assert await details(NOT_FOUND, lambda p: p.tickets.ticket(CTX, TicketRef(said))) == [
        RequestTrace(operation="get:tickets/{id}", result="404")
    ]


async def test_request_that_never_connected_is_not_traced() -> None:
    with socket.socket() as closed_soon:
        closed_soon.bind(("127.0.0.1", 0))
        port = closed_soon.getsockname()[1]

    sent = await traced(
        f"http://127.0.0.1:{port}", lambda p: p.identity.verify(CTX, EmployeeId("EMP-1001"))
    )

    assert sent == []


@pytest.mark.parametrize(
    ("request_", "unread"),
    [
        (
            lambda p: p.incidents.incident(CTX, IncidentRef("INC-1")),
            UnreadTrace(record="incidents", part=UnreadPart.SHAPE, record_id="INC-1"),
        ),
        (
            lambda p: p.incidents.incidents(CTX),
            UnreadTrace(record="incidents", part=UnreadPart.SHAPE),
        ),
        (
            lambda p: p.personal.entitlements(CTX, EmployeeId("EMP-1")),
            UnreadTrace(record="entitlements", part=UnreadPart.SHAPE, record_id="EMP-1"),
        ),
    ],
    ids=["one", "a list", "someone's"],
)
async def test_a_record_that_does_not_fit_is_traced_as_unread(
    request_: Request, unread: UnreadTrace
) -> None:
    held = await details(reply(200, '{"incident_ref": 7}'), request_)

    assert [detail for detail in held if isinstance(detail, UnreadTrace)] == [unread]


async def test_a_refusal_is_not_traced_as_unread() -> None:
    held = await details(NOT_FOUND, lambda p: p.tickets.ticket(CTX, TicketRef("IT-1")))

    assert not [detail for detail in held if isinstance(detail, UnreadTrace)]
