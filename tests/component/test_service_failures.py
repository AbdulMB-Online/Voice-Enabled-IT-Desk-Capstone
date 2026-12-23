"""What the adapters report when the service gives no usable answer."""

import logging
import socket
import traceback
from collections.abc import Awaitable, Callable

import pytest
from support.broken_service import (
    READ_TIMEOUT,
    Behaviour,
    Broken,
    broken_service,
    hang_up,
    reply,
    stall,
)
from support.service import service_settings

from deskagent.adapters.mock_service import service_ports
from deskagent.contracts import (
    Agent,
    CallContext,
    CallId,
    EmployeeId,
    EmployeeNumber,
    HandoffAction,
    InformTurn,
    NoteAction,
    QueueId,
    RedactedText,
    RequestContext,
    ResourceId,
    TicketRef,
)
from deskagent.ports import (
    ActionNotPermitted,
    IdentityUnavailable,
    NotFound,
    PortError,
    ServicePorts,
    ServiceUnreachable,
    TurnOutcomeUnknown,
    UnexpectedReply,
    VerificationOutcomeUnknown,
    WriteAnswerLost,
    WriteOutcomeUnknown,
)

CTX = CallContext(call_id=CallId("CALL-1"), client=Agent.TICKET)
TEXT = RedactedText("The caller can now save files.")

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


def start(ports: ServicePorts) -> Awaitable[object]:
    return ports.caller.start(CTX)


async def outcome(url: str, request: Request) -> type[BaseException] | None:
    async with service_ports(service_settings(url, READ_TIMEOUT)) as ports:
        try:
            await request(ports)
        except PortError as error:
            return type(error)
    return None


NO_ANSWER = [hang_up, stall, reply(500, "<html>")]
UNREADABLE = [
    reply(200, "{}"),
    reply(200, "not json"),
    reply(302, ""),
    reply(403, '{"error": "something_new"}'),
    reply(404, "<html>"),
]


@pytest.mark.parametrize("behaviour", [*NO_ANSWER, *UNREADABLE])
@pytest.mark.parametrize(
    ("request_", "error"),
    [
        (write, WriteAnswerLost),
        (handoff, WriteAnswerLost),
        (verify, VerificationOutcomeUnknown),
        (turn, TurnOutcomeUnknown),
        (start, TurnOutcomeUnknown),
    ],
)
async def test_anything_sent_without_a_usable_answer_has_an_unknown_outcome(
    behaviour: Behaviour, request_: Request, error: type[PortError]
) -> None:
    with broken_service(behaviour) as service:
        assert await outcome(service.url, request_) is error


@pytest.mark.parametrize("behaviour", NO_ANSWER)
async def test_read_without_an_answer_is_unreachable(behaviour: Behaviour) -> None:
    with broken_service(behaviour) as service:
        assert await outcome(service.url, read) is ServiceUnreachable


@pytest.mark.parametrize("behaviour", UNREADABLE)
async def test_read_with_an_answer_we_cannot_use_is_unexpected(behaviour: Behaviour) -> None:
    with broken_service(behaviour) as service:
        assert await outcome(service.url, read) is UnexpectedReply


@pytest.mark.parametrize("request_", [read, write, verify, turn, start])
async def test_request_that_never_connected_is_unreachable(request_: Request) -> None:
    with socket.socket() as closed_soon:
        closed_soon.bind(("127.0.0.1", 0))
        port = closed_soon.getsockname()[1]

    assert await outcome(f"http://127.0.0.1:{port}", request_) is ServiceUnreachable


@pytest.mark.parametrize("request_", [read, write, verify, turn, start])
async def test_adapter_sends_each_request_once(request_: Request) -> None:
    with broken_service(hang_up) as service:
        await outcome(service.url, request_)

    assert len(service.paths) == 1


@pytest.mark.parametrize(
    ("request_", "status", "code", "error"),
    [
        (write, 504, "gateway_timeout", WriteOutcomeUnknown),
        (verify, 503, "identity_service_unavailable", IdentityUnavailable),
        (write, 403, "action_not_permitted", ActionNotPermitted),
        (read, 504, "gateway_timeout", ServiceUnreachable),
        (verify, 504, "gateway_timeout", VerificationOutcomeUnknown),
    ],
)
async def test_scripted_refusal_counts_only_where_the_service_documents_it(
    request_: Request, status: int, code: str, error: type[PortError]
) -> None:
    with broken_service(reply(status, f'{{"error": "{code}"}}')) as service:
        assert await outcome(service.url, request_) is error


@pytest.mark.parametrize("ref", ["", ".", ".."])
async def test_id_that_would_change_the_address_is_never_sent(ref: str) -> None:
    async def read_ticket(ports: ServicePorts) -> object:
        return await ports.tickets.ticket(CTX, TicketRef(ref))

    with broken_service(hang_up) as service:
        assert (await outcome(service.url, read_ticket), service.paths) == (NotFound, [])


async def test_id_with_address_characters_stays_one_part_of_the_address() -> None:
    async def read_ticket(ports: ServicePorts) -> object:
        return await ports.tickets.ticket(CTX, TicketRef("IT-1/routing?a#b"))

    with broken_service(hang_up) as service:
        await outcome(service.url, read_ticket)

    assert service.paths == ["/v1/tickets/IT-1%2Frouting%3Fa%23b"]


async def test_new_field_on_a_caller_event_is_ignored() -> None:
    body = '{"events": [{"type": "no_input", "seconds": 4}]}'

    with broken_service(reply(200, body)) as service:
        assert await outcome(service.url, turn) is None


async def test_read_outside_a_call_names_no_call() -> None:
    async def read_site(ports: ServicePorts) -> object:
        return await ports.catalog.sites(RequestContext(client=Agent.TRIAGE))

    with broken_service(hang_up) as service:
        await outcome(service.url, read_site)

    sent = service.headers[0]
    assert (sent.get("x-call-id"), sent["x-client"]) == (None, "triage")


async def find_by_number(ports: ServicePorts) -> object:
    return await ports.directory.find_by_number(CTX, EmployeeNumber("E40123"))


async def test_request_address_never_reaches_a_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    with broken_service(reply(200, '{"results": []}')) as service:
        await outcome(service.url, find_by_number)

    assert "E40123" not in caplog.text


async def test_proxy_named_in_the_environment_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    with broken_service(hang_up) as proxy, broken_service(hang_up) as service:
        for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(name, proxy.url)
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        await outcome(service.url, read)

    assert seen_by(proxy, service) == (0, 1)


def seen_by(proxy: Broken, service: Broken) -> tuple[int, int]:
    return len(proxy.paths), len(service.paths)


@pytest.mark.parametrize("request_", [read, write, start])
async def test_unreadable_answer_is_not_quoted_in_the_error(request_: Request) -> None:
    with broken_service(reply(200, '{"resource_id": 7, "name": "planted-8c1f"}')) as service:
        async with service_ports(service_settings(service.url)) as ports:
            with pytest.raises(PortError) as caught:
                await request_(ports)

    assert "planted-8c1f" not in "".join(traceback.format_exception(caught.value))
