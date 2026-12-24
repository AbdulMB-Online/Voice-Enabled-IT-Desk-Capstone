import logging
import os
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

BASE_YAML = """\
logging:
  level: INFO
service:
  connect_timeout_seconds: 2
  read_timeout_seconds: 10
calls:
  at_once: 4
  tries_per_detail: 3
  turns: 30
  turns_to_finish: 3
  steps: 60
  rounds_without_progress: 3
identity:
  retry_wait_seconds: 2
  tries_when_unreachable: 3
  unreachable_wait_seconds: 0.5
"""


@pytest.fixture(autouse=True)
def clean_desk_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """A developer's own DESK_ variables must not change a test result."""
    for name in list(os.environ):
        if name.upper().startswith("DESK_"):
            monkeypatch.delenv(name)


@pytest.fixture
def config_dir(tmp_path: Path) -> Callable[..., Path]:
    """Write a config folder. Keyword arguments replace the text of one file."""

    def write(**files: str) -> Path:
        texts = {"base": BASE_YAML, "offline": "", "live": "", "deployed": "", **files}
        for name, text in texts.items():
            (tmp_path / f"{name}.yaml").write_text(text, encoding="utf-8")
        return tmp_path

    return write


@pytest.fixture
def restore_process_hooks() -> Iterator[None]:
    """Put the root logger and exception hooks back after a test that configures them."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    hook, thread_hook = sys.excepthook, threading.excepthook
    yield
    root.handlers[:] = handlers
    root.setLevel(level)
    sys.excepthook, threading.excepthook = hook, thread_hook
    logging.captureWarnings(False)
