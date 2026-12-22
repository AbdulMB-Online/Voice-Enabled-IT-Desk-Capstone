"""The composition root: the one place that wires adapters to the rest of the app."""

import logging
import sys
import threading
from types import TracebackType
from typing import TextIO

from deskagent.adapters.redaction import make_redactor
from deskagent.observability.json_logging import configure_logging
from deskagent.settings import Settings, secret_values


def bootstrap(settings: Settings, *, stream: TextIO) -> None:
    redact = make_redactor(secret_values(settings))
    configure_logging(level=settings.logging.level, redact=redact, stream=stream)
    _log_uncaught_errors()


def _log_uncaught_errors() -> None:
    """Python prints an uncaught error straight to stderr, which would skip redaction."""
    logger = logging.getLogger("deskagent")

    def on_error(
        kind: type[BaseException], error: BaseException, trace: TracebackType | None
    ) -> None:
        logger.critical("uncaught error", exc_info=(kind, error, trace))

    def on_thread_error(args: threading.ExceptHookArgs) -> None:
        if args.exc_value is not None:
            on_error(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = on_error
    threading.excepthook = on_thread_error
