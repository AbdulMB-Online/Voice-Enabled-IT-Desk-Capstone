"""A service that takes a request and then does something wrong."""

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from support.service import running

READ_TIMEOUT = 0.5

Behaviour = Callable[[BaseHTTPRequestHandler], None]


def hang_up(request: BaseHTTPRequestHandler) -> None:
    """Drops the connection without an answer."""


def stall(request: BaseHTTPRequestHandler) -> None:
    time.sleep(READ_TIMEOUT * 2)


def reply(status: int, body: str, **headers: str) -> Behaviour:
    def answer(request: BaseHTTPRequestHandler) -> None:
        request.send_response(status)
        for name, value in headers.items():
            request.send_header(name.replace("_", "-"), value)
        request.send_header("Content-Length", str(len(body)))
        request.send_header("Location", "/elsewhere")
        request.end_headers()
        request.wfile.write(body.encode())

    return answer


def in_turn(*behaviours: Behaviour) -> Behaviour:
    """Each request gets the next behaviour, and the last one is kept for the rest."""
    left = list(behaviours)

    def next_one(request: BaseHTTPRequestHandler) -> None:
        behaviour = left.pop(0) if len(left) > 1 else left[0]
        behaviour(request)

    return next_one


@dataclass
class Broken:
    url: str = ""
    paths: list[str] = field(default_factory=list)
    headers: list[dict[str, str]] = field(default_factory=list)
    bodies: list[str] = field(default_factory=list)


@contextmanager
def broken_service(behaviour: Behaviour) -> Iterator[Broken]:
    seen = Broken()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            pass

        def do_GET(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            seen.bodies.append(body.decode("utf-8", "replace"))
            seen.paths.append(self.path)
            seen.headers.append({name.lower(): value for name, value in self.headers.items()})
            behaviour(self)

        do_POST = do_GET

    with running(ThreadingHTTPServer(("127.0.0.1", 0), Handler)) as url:
        seen.url = url
        yield seen
