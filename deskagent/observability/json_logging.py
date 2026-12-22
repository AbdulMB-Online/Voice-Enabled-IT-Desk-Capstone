"""One JSON object per log event, with every text value passed through a redactor."""

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TextIO

Redactor = Callable[[str], str]


class JsonFormatter(logging.Formatter):
    def __init__(self, redact: Redactor) -> None:
        super().__init__()
        self._redact = redact

    def format(self, record: logging.LogRecord) -> str:
        event = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": _message(record),
        }
        call_id = getattr(record, "call_id", None)
        if call_id is not None:
            event["call_id"] = str(call_id)
        if record.exc_info:
            event["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            event["stack"] = record.stack_info
        return json.dumps({key: self._redact(value) for key, value in event.items()})


def _message(record: logging.LogRecord) -> str:
    # Left to itself, logging prints the raw arguments to stderr when formatting fails.
    try:
        return record.getMessage()
    except (TypeError, ValueError, KeyError):
        return "a log event could not be formatted"


def configure_logging(*, level: str, redact: Redactor, stream: TextIO) -> None:
    """Make this the only log handler, so nothing is written without redaction."""
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter(redact))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    logging.captureWarnings(True)
