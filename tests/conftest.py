import logging
import os
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from support.models_config import MODELS_YAML
from support.postgres import prepared

from deskagent.settings import DatabaseSettings

BASE_YAML = """\
logging:
  level: INFO
service:
  connect_timeout_seconds: 2
  read_timeout_seconds: 10
  connections: 5
  reads:
    attempts: 3
    deadline_seconds: 12
    backoff:
      base_seconds: 0.1
      cap_seconds: 1
  resend:
    base_seconds: 0.25
    cap_seconds: 2
  breaker:
    failures_in_a_row: 5
    window: 20
    failure_rate: 0.5
    open_seconds: 30
    wait_for_recovery_seconds: 300
calls:
  at_once: 4
  tries_per_detail: 3
  turns: 30
  turns_to_finish: 3
  steps: 60
  rounds_without_progress: 3
  quote_seconds: 3
  model_summary: false
  offer_deadline: true
signals:  # faults compared across calls, to advise the desk lead: docs/components/signals.md
  mode: "off"  # until a live run: its model request shares a rate limit and breaker with calls
  window_hours: 4
  minimum_calls: 2
database:
  connect_timeout_seconds: 2
  connections: 5
  operations:
    attempts: 3
    deadline_seconds: 2
    backoff:
      base_seconds: 0.05
      cap_seconds: 0.5
  breaker:
    failures_in_a_row: 5
    window: 20
    failure_rate: 0.5
    open_seconds: 30
voice:
  vendors: [deepgram, azure]
  vendors_approved: false
  page_port: 8790
  runs_folder: .state/live
  question_repeats: 2
  most_names: 80
  unsettled_confidence: 0.3
  unknown_confidence: 0.8
  pace:
    answer_seconds: 8
    step_seconds: 40
    pause_seconds: 0.3
    number_pause_seconds: 1.2
    holding_seconds: 1
    still_holding_seconds: 6
    first_sound_seconds: 5
    no_words_seconds: 1.5
    last_words_seconds: 6
    playout_seconds: 0.15
    recognizer_lag_seconds: 0.5
    longest_turn_seconds: 60
    joining_seconds: 15
    starting_seconds: 20
    quiet_seconds: 1
    browser_check_seconds: 0.5
  deepgram:
    listen_model: flux-general-en
    voice: aura-2-thalia-en
  azure:
    voice: en-US-AvaNeural
notifier:
  real_messages: false
  fewest_affected: 3
  tries_before_fallback: 3
  finish_seconds: 30
  look_after_seconds: 5
  backoff:
    base_seconds: 1
    cap_seconds: 300
  breaker:
    failures_in_a_row: 5
    window: 20
    failure_rate: 0.5
    open_seconds: 30
  clicksend:
    endpoint: https://rest.clicksend.com
    connect_timeout_seconds: 5
    read_timeout_seconds: 10
    history_pages: 10
phoenix:
  enabled: false
  url: http://127.0.0.1:6006
  model_text: true
  timeout_seconds: 2
  batch_spans: 200
  waiting_spans: 20000
  finish_seconds: 10
  breaker:
    failures_in_a_row: 3
    window: 10
    failure_rate: 0.5
    open_seconds: 30
"""


@pytest.fixture(autouse=True)
def clean_desk_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """A developer's own DESK_ variables must not change a test result."""
    for name in list(os.environ):
        if name.upper().startswith("DESK_"):
            monkeypatch.delenv(name)


@pytest.fixture(scope="session")
def database() -> DatabaseSettings:
    """The throwaway database of `make check-db`. Only for tests marked `database`."""
    return prepared()


@pytest.fixture
def config_dir(tmp_path: Path) -> Callable[..., Path]:
    """Write a config folder. Keyword arguments replace the text of one file."""

    def write(**files: str) -> Path:
        texts = {"base": BASE_YAML, "offline": "", "live": "", "deployed": "", **files}
        texts.setdefault("models", MODELS_YAML)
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
