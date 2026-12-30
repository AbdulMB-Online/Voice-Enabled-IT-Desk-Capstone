"""A proxy between the app and the mock service that breaks requests to chosen paths.

The client's service is not changed: a lost or unrecorded write is made here, on the wire.
"""

import http.client
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from enum import Enum, auto
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

_UNKNOWN = b'{"error":"gateway_timeout","outcome":"unknown"}'


class Fault(Enum):
    NOT_SENT = auto()  # dropped with no answer, and the service never saw it
    REPLY_LOST = auto()  # the service acted, and the answer was dropped
    TIMEOUT_RECORDED = auto()  # the service acted, and a 504 came back
    TIMEOUT_UNRECORDED = auto()  # a 504 came back, and the service never saw it


_REACHES_SERVICE = (Fault.REPLY_LOST, Fault.TIMEOUT_RECORDED)
# What to do with a request to a broken path, from its method and path. None lets it through.
Choose = Callable[[str, str], Fault | None]


class Proxy:
    def __init__(self, paths: tuple[str, ...], choose: Choose) -> None:
        self._paths = paths
        self._choose = choose
        self._lock = threading.Lock()
        self.injected = 0

    def fault_for(self, method: str, path: str) -> Fault | None:
        if not path.startswith(self._paths):
            return None
        with self._lock:
            fault = self._choose(method, path)
            if fault is not None:
                self.injected += 1
        return fault


@contextmanager
def fault_proxy(upstream: str, proxy: Proxy) -> Iterator[str]:
    """The address the app is given in place of the service's."""
    service = urlsplit(upstream)
    assert service.hostname is not None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            pass

        def do_GET(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            fault = proxy.fault_for(self.command, self.path)
            answer = None
            if fault is None or fault in _REACHES_SERVICE:
                answer = self._forward(body)
            if fault is None and answer is not None:
                self._reply(*answer)
            elif fault in (Fault.TIMEOUT_RECORDED, Fault.TIMEOUT_UNRECORDED):
                self._reply(504, _UNKNOWN, "application/json")
            else:
                self.close_connection = True

        do_POST = do_GET

        def _forward(self, body: bytes) -> tuple[int, bytes, str]:
            assert service.hostname is not None
            sent = http.client.HTTPConnection(service.hostname, service.port, timeout=30)
            try:
                sent.request(self.command, self.path, body=body, headers=dict(self.headers))
                answer = sent.getresponse()
                kind = answer.getheader("Content-Type", "application/json")
                return answer.status, answer.read(), kind
            finally:
                sent.close()

        def _reply(self, status: int, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
