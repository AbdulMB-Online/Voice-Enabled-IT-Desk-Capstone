"""Runs the client's mock service on a free local port."""

import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path

from deskagent.settings import ServiceSettings

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from runtime import VIOLATIONS, create_server

__all__ = ["VIOLATIONS", "mock_service", "running", "service_settings"]


WAITING_CONNECTIONS = 128


def service_settings(url: str, read_timeout: float = 10) -> ServiceSettings:
    return ServiceSettings.model_validate(
        {"url": url, "connect_timeout_seconds": 2, "read_timeout_seconds": read_timeout}
    )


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


@contextmanager
def mock_service(data_dir: Path, state: Path) -> Iterator[str]:
    server = create_server(data_dir, state, port=0)
    # It queues 5 connections by default and refuses the rest. Tests run many calls together.
    server.socket.listen(WAITING_CONNECTIONS)
    with running(server) as url:
        yield url
