"""A pretend ClickSend on this computer: it takes messages, lists them, and fails when told to."""

import json
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum, auto
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from deskagent.settings import NotifierSettings
from support.broken_service import Behaviour, reply
from support.service import running

ADDRESS, PHONE = "test-list@example.com", "+15005550006"
USERNAME, KEY = "clicksend-user-for-tests", "clicksend-key-for-tests"


class Fault(Enum):
    """How one request goes wrong."""

    BUSY = auto()
    REFUSED = auto()
    BAD_KEY = auto()
    SERVER_ERROR = auto()
    LOST_UNSENT = auto()  # no answer, and nothing was sent
    LOST_SENT = auto()  # no answer, though it was sent
    UNREADABLE = auto()  # it was sent, and the answer makes no sense


STATUS = {Fault.BUSY: 429, Fault.REFUSED: 400, Fault.BAD_KEY: 401, Fault.SERVER_ERROR: 500}


@dataclass
class ClickSendServer:
    url: str = ""
    faults: deque[Fault] = field(default_factory=deque)  # one for each request to come
    always: Fault | None = None  # for every request once those are used up
    always_on: str = "/v3"  # only for the addresses that begin so
    emails: list[dict[str, Any]] = field(default_factory=list)
    texts: list[dict[str, Any]] = field(default_factory=list)
    requests: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    history: Behaviour | None = None  # in place of the real list
    text_status: str = "SUCCESS"
    email_answer: Behaviour | None = None  # in place of the usual one
    text_answer: Behaviour | None = None

    def next_fault(self, path: str) -> Fault | None:
        if self.faults:
            return self.faults.popleft()
        return self.always if path.startswith(self.always_on) else None


def answered(data: object, code: str = "SUCCESS", status: int = 200) -> Behaviour:
    held = {"http_code": status, "response_code": code, "response_msg": "", "data": data}
    return reply(status, json.dumps(held))


@contextmanager
def clicksend_server() -> Iterator[ClickSendServer]:
    server = ClickSendServer()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            pass

        def do_GET(self) -> None:
            self._answer(self._history)

        def do_POST(self) -> None:
            held = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            is_email = self.path == "/v3/email/send"
            self._answer(lambda: self._email(held) if is_email else self._text(held))

        def _answer(self, work: Any) -> None:
            headers = {name.lower(): value for name, value in self.headers.items()}
            server.requests.append((self.path, headers))
            fault = server.next_fault(self.path)
            if fault in STATUS:
                answered(None, fault.name, STATUS[fault])(self)
                return
            if fault is Fault.LOST_UNSENT:
                return
            behaviour = work()
            if fault is Fault.LOST_SENT:
                return
            (reply(200, "<html>") if fault is Fault.UNREADABLE else behaviour)(self)

        def _email(self, held: dict[str, Any]) -> Behaviour:
            server.emails.append(held)
            usual = answered({"message_id": "M", "status": "WaitApproval"})
            return server.email_answer or usual

        def _text(self, held: dict[str, Any]) -> Behaviour:
            if server.text_status == "SUCCESS":
                server.texts += held["messages"]
            usual = answered({"messages": [{"status": server.text_status}]})
            return server.text_answer or usual

        def _history(self) -> Behaviour:
            if server.history is not None:
                return server.history
            asked = parse_qs(urlsplit(self.path).query)
            page, limit = int(asked["page"][0]), int(asked["limit"][0])
            held = server.emails[(page - 1) * limit : page * limit]
            return answered([{"subject": email["subject"]} for email in held])

    with running(ThreadingHTTPServer(("127.0.0.1", 0), Handler)) as url:
        server.url = url
        yield server


def notifier_settings(url: str = "https://unused.example", **changes: Any) -> NotifierSettings:
    return NotifierSettings.model_validate(
        {
            "real_messages": True,
            "fewest_affected": 3,
            "tries_before_fallback": 3,
            "finish_seconds": 30,
            "look_after_seconds": 5,
            "backoff": {"base_seconds": 1, "cap_seconds": 300},
            "breaker": {
                "failures_in_a_row": 5,
                "window": 20,
                "failure_rate": 0.5,
                "open_seconds": 30,
            },
            "test_address": ADDRESS,
            "on_call_phone": PHONE,
            "clicksend": {
                "endpoint": url,
                "username": USERNAME,
                "api_key": KEY,
                "sender_id": 7,
                "connect_timeout_seconds": 2,
                "read_timeout_seconds": 0.5,
                "history_pages": 3,
            },
            **changes,
        }
    )
