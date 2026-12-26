from collections.abc import Callable
from pathlib import Path

import pytest
from support.models_config import KEYS

from deskagent.settings import Mode, load_settings

URL = "http://127.0.0.1:8770"


@pytest.fixture(autouse=True)
def model_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """Live mode does not start without them. These tests are about the layers."""
    for name, value in KEYS.items():
        monkeypatch.setenv(name, value)


def test_load_settings_value_only_in_base_is_used(config_dir: Callable[..., Path]) -> None:
    folder = config_dir()
    base = folder / "base.yaml"
    base.write_text(base.read_text(encoding="utf-8").replace("INFO", "WARNING"), encoding="utf-8")

    settings = load_settings(config_dir=folder, mode="offline", service_url=URL)

    assert settings.logging.level == "WARNING"


def test_load_settings_mode_file_overrides_base(config_dir: Callable[..., Path]) -> None:
    folder = config_dir(live="logging:\n  level: ERROR\n")

    settings = load_settings(config_dir=folder, mode="live", service_url=URL)

    assert settings.logging.level == "ERROR"


def test_load_settings_environment_overrides_mode_file(
    config_dir: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = config_dir(live="logging:\n  level: ERROR\n")
    monkeypatch.setenv("DESK_LOGGING__LEVEL", "DEBUG")

    settings = load_settings(config_dir=folder, mode="live", service_url=URL)

    assert settings.logging.level == "DEBUG"


def test_load_settings_flag_overrides_environment(
    config_dir: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESK_SERVICE__URL", "http://from-environment:1")

    settings = load_settings(config_dir=config_dir(), mode="offline", service_url=URL)

    assert settings.service.url.host == "127.0.0.1"


def test_load_settings_mode_named_in_environment_is_used(
    config_dir: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESK_MODE", "deployed")

    settings = load_settings(config_dir=config_dir(), service_url=URL)

    assert settings.mode is Mode.DEPLOYED


def test_load_settings_mode_flag_overrides_environment_mode(
    config_dir: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESK_MODE", "deployed")

    settings = load_settings(config_dir=config_dir(), mode="offline", service_url=URL)

    assert settings.mode is Mode.OFFLINE


def test_load_settings_url_named_in_environment_is_used(
    config_dir: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESK_SERVICE__URL", "http://desk.example:9000")

    settings = load_settings(config_dir=config_dir(), mode="offline")

    assert settings.service.url.host == "desk.example"
