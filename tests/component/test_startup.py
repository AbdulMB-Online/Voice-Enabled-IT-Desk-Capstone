import io
import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import SecretStr

from deskagent.bootstrap import bootstrap
from deskagent.settings import Section, Settings, load_settings

ROOT = Path(__file__).resolve().parents[2]
URL = "http://127.0.0.1:8770"
PLANTED = "planted-secret-8c1f"


class ModelSettings(Section):
    api_key: SecretStr | None = None


class SettingsWithSecret(Settings):
    llm: ModelSettings = ModelSettings()


def check_config(*arguments: str, **environment: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "deskagent.cli", "check-config", *arguments],
        cwd=ROOT,
        env={**os.environ, **environment},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_check_config_good_config_exits_zero() -> None:
    assert check_config("--mode", "offline", "--service-url", URL).returncode == 0


def test_check_config_bad_config_exits_two() -> None:
    assert check_config("--mode", "offline").returncode == 2


def test_check_config_bad_config_names_the_problem_without_a_traceback() -> None:
    errors = check_config("--mode", "offline").stderr

    assert errors.startswith("config error:") and "Traceback" not in errors


@pytest.mark.parametrize("name", ["DESK_SERVCE_URL", "DESK_LOGGING__LEVEL", "DESK_SERVICE"])
def test_check_config_planted_secret_never_appears_in_output(name: str) -> None:
    result = check_config("--mode", "offline", "--service-url", URL, **{name: PLANTED})

    assert PLANTED not in result.stdout + result.stderr


def failing_adapter(api_key: str) -> None:
    raise ConnectionError(f"401: invalid x-api-key {api_key}")


def log_adapter_failure() -> None:
    try:
        failing_adapter(PLANTED)
    except ConnectionError:
        logging.getLogger("desk.adapter").exception("call failed for key %s", PLANTED)


def uncaught_error() -> None:
    try:
        failing_adapter(PLANTED)
    except ConnectionError as error:
        sys.excepthook(type(error), error, error.__traceback__)


def uncaught_error_in_a_thread() -> None:
    thread = threading.Thread(target=failing_adapter, args=(PLANTED,))
    thread.start()
    thread.join()


@pytest.mark.usefixtures("restore_process_hooks")
@pytest.mark.parametrize("fail", [log_adapter_failure, uncaught_error, uncaught_error_in_a_thread])
def test_bootstrap_adapter_failure_is_logged_without_the_secret(
    fail: Callable[[], None],
    config_dir: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DESK_LLM__API_KEY", PLANTED)
    stream = io.StringIO()
    settings = load_settings(
        config_dir=config_dir(), mode="offline", service_url=URL, settings_type=SettingsWithSecret
    )
    bootstrap(settings, stream=stream)

    fail()

    assert "invalid x-api-key [redacted]" in stream.getvalue() and PLANTED not in stream.getvalue()
