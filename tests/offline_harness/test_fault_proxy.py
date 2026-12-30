"""The proxy a chaos run puts between the app and the service, to break one part of it (VOI-26)."""

import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from support.broken_service import Broken, broken_service, reply

from harness.fault_proxy import Fault, Proxy, fault_proxy

UPSTREAM_SAID = '{"ok":true}'


@dataclass(frozen=True)
class Sent:
    status: int | None  # None: the connection was dropped with no answer
    body: str


def send(url: str, *, post: bool = False) -> Sent:
    request = urllib.request.Request(url, data=b"{}" if post else None)
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return Sent(answer.status, answer.read().decode())
    except urllib.error.HTTPError as refused:
        return Sent(refused.code, refused.read().decode())
    except OSError:
        return Sent(None, "")


@pytest.fixture
def upstream() -> Iterator[Broken]:
    with broken_service(reply(200, UPSTREAM_SAID)) as seen:
        yield seen


def only(fault: Fault) -> Proxy:
    return Proxy(("/v1/tickets",), lambda _method, _path: fault)


def test_proxy_with_an_unbroken_path_passes_the_answer_back(upstream: Broken) -> None:
    with fault_proxy(upstream.url, only(Fault.NOT_SENT)) as url:
        assert send(f"{url}/v1/calls") == Sent(200, UPSTREAM_SAID)


@pytest.mark.parametrize(
    ("fault", "status"),
    [
        (Fault.NOT_SENT, None),
        (Fault.REPLY_LOST, None),
        (Fault.TIMEOUT_RECORDED, 504),
        (Fault.TIMEOUT_UNRECORDED, 504),
    ],
)
def test_proxy_fault_answers_as_that_fault_would(
    upstream: Broken, fault: Fault, status: int | None
) -> None:
    with fault_proxy(upstream.url, only(fault)) as url:
        assert send(f"{url}/v1/tickets", post=True).status == status


@pytest.mark.parametrize(
    ("fault", "reached"),
    [
        (Fault.NOT_SENT, []),
        (Fault.REPLY_LOST, ["/v1/tickets"]),
        (Fault.TIMEOUT_RECORDED, ["/v1/tickets"]),
        (Fault.TIMEOUT_UNRECORDED, []),
    ],
)
def test_proxy_fault_reaches_the_service_only_when_it_would_have(
    upstream: Broken, fault: Fault, reached: list[str]
) -> None:
    with fault_proxy(upstream.url, only(fault)) as url:
        send(f"{url}/v1/tickets", post=True)

    assert upstream.paths == reached


def test_proxy_counts_the_faults_it_injected(upstream: Broken) -> None:
    proxy = only(Fault.NOT_SENT)
    with fault_proxy(upstream.url, proxy) as url:
        send(f"{url}/v1/tickets/IT-1")
        send(f"{url}/v1/calls")

    assert proxy.injected == 1
