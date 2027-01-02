"""Runs the client's mock service on a free local port."""

import sys
import threading
from collections.abc import Iterator
from contextlib import AbstractAsyncContextManager, contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

from deskagent.adapters.clock import SystemClock
from deskagent.adapters.memory import MemoryStores
from deskagent.adapters.mock_service import service_ports
from deskagent.observability.tracer import Tracer
from deskagent.ports import Chance, ServicePorts, Timer
from deskagent.resilience.events import ResilienceListener
from deskagent.resilience.service import ServiceResilience
from deskagent.settings import ServiceSettings
from support.resilience import Heard
from support.timing import ManualTimer, ScriptedChance

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from evaluate import contains_secret
from runtime import VIOLATIONS, create_server

__all__ = [
    "VIOLATIONS",
    "connected",
    "contains_secret",
    "mock_service",
    "resilience_for",
    "running",
    "service_settings",
]


WAITING_CONNECTIONS = 128


BREAKER = {
    "failures_in_a_row": 5,
    "window": 20,
    "failure_rate": 0.5,
    "open_seconds": 30,
    "wait_for_recovery_seconds": 300,
}
# The shipped attempts, with waits too short to slow a test down.
READS = {
    "attempts": 3,
    "deadline_seconds": 12,
    "backoff": {"base_seconds": 0.01, "cap_seconds": 0.01},
}
RESEND = {"base_seconds": 0.01, "cap_seconds": 0.01}


def service_settings(url: str, read_timeout: float = 10, **changes: object) -> ServiceSettings:
    return ServiceSettings.model_validate(
        {
            "url": url,
            "connect_timeout_seconds": 2,
            "connections": 5,
            "read_timeout_seconds": read_timeout,
            "reads": READS,
            "resend": RESEND,
            "breaker": BREAKER,
            **changes,
        }
    )


def resilience_for(
    settings: ServiceSettings,
    *,
    timer: Timer | None = None,
    chance: Chance | None = None,
    listener: ResilienceListener | None = None,
) -> ServiceResilience:
    """A breaker and retries of its own for one test. Waits take no time unless a timer is given."""
    return ServiceResilience.build(
        "service", settings, timer or ManualTimer(), chance or ScriptedChance(), listener or Heard()
    )


def connected(url: str, read_timeout: float = 10) -> AbstractAsyncContextManager[ServicePorts]:
    """The real adapters for a service at this address, with retries and a breaker of their own."""
    settings = service_settings(url, read_timeout)
    tracer = Tracer(MemoryStores().ports().traces, SystemClock())
    return service_ports(settings, resilience_for(settings), tracer)


@contextmanager
def running(server: ThreadingHTTPServer) -> Iterator[str]:
    """Serves until the block ends, and gives the address."""
    thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _hanging_up(handler: Any, dead_paths: tuple[str, ...]) -> Any:
    class HangsUp(handler):
        def do_GET(self) -> None:
            if not self.path.startswith(dead_paths):
                super().do_GET()

        def do_POST(self) -> None:
            if not self.path.startswith(dead_paths):
                super().do_POST()

    return HangsUp


@contextmanager
def mock_service(data_dir: Path, state: Path, *, dead_paths: tuple[str, ...] = ()) -> Iterator[str]:
    """Any request to a dead path loses its connection, and never reaches the service."""
    server = create_server(data_dir, state, port=0)
    if dead_paths:
        server.RequestHandlerClass = _hanging_up(server.RequestHandlerClass, dead_paths)
    # It queues 5 connections by default and refuses the rest. Tests run many calls together.
    server.socket.listen(WAITING_CONNECTIONS)
    with running(server) as url:
        yield url
