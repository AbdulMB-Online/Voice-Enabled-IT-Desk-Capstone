import io
import json
import logging
import warnings
from collections.abc import Callable

import pytest

from deskagent.observability.json_logging import configure_logging

pytestmark = pytest.mark.usefixtures("restore_process_hooks")


def hide_word(text: str) -> str:
    return text.replace("hunter2", "[redacted]")


Lines = Callable[[], list[dict[str, str]]]


def start_logging() -> Lines:
    """Called inside each test: pytest adds its own log handlers after fixtures run."""
    stream = io.StringIO()
    configure_logging(level="INFO", redact=hide_word, stream=stream)
    return lambda: [json.loads(line) for line in stream.getvalue().splitlines()]


def without_time(line: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in line.items() if key != "time"}


def test_configure_logging_writes_one_json_object_per_event() -> None:
    written = start_logging()

    logging.getLogger("desk.test").info("ready after %d checks", 3)

    assert [without_time(line) for line in written()] == [
        {"level": "INFO", "logger": "desk.test", "message": "ready after 3 checks"}
    ]


def test_configure_logging_keeps_the_call_id() -> None:
    written = start_logging()

    logging.getLogger("desk.test").info("started", extra={"call_id": "CALL-B001"})

    assert written()[0]["call_id"] == "CALL-B001"


def test_configure_logging_drops_events_below_the_level() -> None:
    written = start_logging()

    logging.getLogger("desk.test").debug("detail")

    assert written() == []


@pytest.mark.parametrize(
    "emit",
    [
        lambda log: log.info("password hunter2"),
        lambda log: log.info("password %s", "hunter2"),
        lambda log: log.info("started", extra={"call_id": "hunter2"}),
        lambda log: log.info("trace", stack_info=bool("hunter2")),
        lambda log: log.info("%d", "hunter2"),
    ],
    ids=["message", "argument", "call_id", "stack", "bad-format"],
)
def test_configure_logging_never_writes_a_secret(
    emit: Callable[[logging.Logger], None],
    capsys: pytest.CaptureFixture[str],
) -> None:
    written = start_logging()

    emit(logging.getLogger("desk.test"))

    assert "hunter2" not in json.dumps(written()) + capsys.readouterr().err


def test_configure_logging_removes_a_secret_from_a_traceback() -> None:
    written = start_logging()

    try:
        raise ConnectionError("rejected key hunter2")
    except ConnectionError:
        logging.getLogger("desk.test").exception("adapter failed")

    assert "rejected key [redacted]" in written()[0]["exception"]


def test_configure_logging_reports_an_event_it_cannot_format() -> None:
    written = start_logging()

    logging.getLogger("desk.test").info("%d", "not a number")

    assert written()[0]["message"] == "a log event could not be formatted"


def test_configure_logging_routes_warnings_through_the_redactor() -> None:
    written = start_logging()

    with warnings.catch_warnings():
        warnings.simplefilter("always")
        logging.captureWarnings(True)
        warnings.warn("old key hunter2", stacklevel=1)

    assert "hunter2" not in written()[0]["message"]


def test_configure_logging_called_twice_writes_each_event_once() -> None:
    stream = io.StringIO()
    configure_logging(level="INFO", redact=hide_word, stream=io.StringIO())
    configure_logging(level="INFO", redact=hide_word, stream=stream)

    logging.getLogger("desk.test").info("once")

    assert len(stream.getvalue().splitlines()) == 1
