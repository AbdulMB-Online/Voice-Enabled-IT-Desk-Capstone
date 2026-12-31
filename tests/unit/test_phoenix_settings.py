"""The settings of the local Arize Phoenix (docs/adr/phoenix-traces.md)."""

import pytest
from support.models_config import KEYS, URL

from deskagent.settings import ConfigError, Mode, Settings, load_settings


def load(monkeypatch: pytest.MonkeyPatch, **changes: str) -> Settings:
    for name, value in changes.items():
        monkeypatch.setenv(name, value)
    return load_settings(mode=Mode.OFFLINE, service_url=URL)


@pytest.mark.parametrize("mode", list(Mode))
def test_phoenix_settings_ship_switched_off_in_every_mode(
    mode: Mode, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in KEYS.items():
        monkeypatch.setenv(name, value)

    assert not load_settings(mode=mode, service_url=URL).phoenix.enabled


def test_phoenix_settings_ship_with_an_address_on_this_machine() -> None:
    assert str(load_settings(mode=Mode.OFFLINE, service_url=URL).phoenix.url) == (
        "http://127.0.0.1:6006/"
    )


def test_phoenix_is_switched_on_by_a_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load(monkeypatch, DESK_PHOENIX__ENABLED="true").phoenix.enabled


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:6007", "http://localhost:6006", "http://[::1]:6006"]
)
def test_phoenix_url_on_this_machine_is_accepted(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    assert load(monkeypatch, DESK_PHOENIX__URL=url).phoenix.url.port in (6006, 6007)


@pytest.mark.parametrize(
    "url",
    [
        "http://phoenix.example.com:6006",
        "https://app.phoenix.arize.com",
        "http://10.0.0.5:6006",
        "http://0.0.0.0:6006",
        "http://127.0.0.1.example.com:6006",
    ],
)
def test_phoenix_url_on_another_machine_is_refused(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    with pytest.raises(ConfigError, match="this machine"):
        load(monkeypatch, DESK_PHOENIX__URL=url)


def test_phoenix_url_with_a_password_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ConfigError, match="username or password"):
        load(monkeypatch, DESK_PHOENIX__URL="http://someone:secret@127.0.0.1:6006")


def test_phoenix_url_that_is_refused_is_not_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ConfigError) as refused:
        load(monkeypatch, DESK_PHOENIX__URL="http://phoenix.example.com:6006")

    assert "phoenix.example.com" not in str(refused.value)


def test_phoenix_settings_ship_with_model_text_shown() -> None:
    assert load_settings(mode=Mode.OFFLINE, service_url=URL).phoenix.model_text


def test_model_text_is_switched_off_by_a_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    assert not load(monkeypatch, DESK_PHOENIX__MODEL_TEXT="false").phoenix.model_text
