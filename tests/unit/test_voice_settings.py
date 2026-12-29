"""The settings of a live call, and what must be set before one may start (VOI-12)."""

from collections.abc import Callable
from pathlib import Path

import pytest
from support.models_config import URL, VOICE_READY

from deskagent.settings import (
    ConfigError,
    Mode,
    Settings,
    SpeechVendor,
    load_settings,
    ready_for_live_calls,
)

Load = Callable[..., Settings]


@pytest.fixture
def load(monkeypatch: pytest.MonkeyPatch) -> Load:
    def start(mode: str = "live", without: str = "", **changes: str) -> Settings:
        for name, value in {**VOICE_READY, **changes}.items():
            if name != without:
                monkeypatch.setenv(name, value)
        return load_settings(mode=mode, service_url=URL)

    return start


def refusal(settings: Settings) -> str:
    with pytest.raises(ConfigError) as caught:
        ready_for_live_calls(settings)
    return str(caught.value)


def test_voice_settings_ask_deepgram_first_and_azure_when_it_fails() -> None:
    settings = load_settings(mode=Mode.OFFLINE, service_url=URL)

    assert settings.voice.vendors == (SpeechVendor.DEEPGRAM, SpeechVendor.AZURE)


def test_voice_settings_ship_with_no_vendor_approved() -> None:
    assert not load_settings(mode=Mode.OFFLINE, service_url=URL).voice.vendors_approved


def test_live_call_with_everything_set_may_start(load: Load) -> None:
    assert ready_for_live_calls(load()) is None


def test_live_call_before_the_vendors_are_approved_is_refused(load: Load) -> None:
    assert "DESK_VOICE__VENDORS_APPROVED" in refusal(load(DESK_VOICE__VENDORS_APPROVED="false"))


@pytest.mark.parametrize("mode", ["offline", "deployed"])
def test_live_call_in_another_mode_is_refused(load: Load, mode: str) -> None:
    assert "--mode live" in refusal(load(mode))


@pytest.mark.parametrize(
    "missing",
    [
        "DESK_VOICE__DEEPGRAM__API_KEY",
        "DESK_VOICE__AZURE__API_KEY",
        "DESK_VOICE__AZURE__REGION",
    ],
)
def test_live_call_without_a_vendors_sign_in_is_refused(load: Load, missing: str) -> None:
    assert missing in refusal(load(without=missing))


@pytest.mark.parametrize("vendors", ['["deepgram"]', '["azure", "azure"]'])
def test_voice_settings_without_a_second_vendor_are_refused(load: Load, vendors: str) -> None:
    with pytest.raises(ConfigError):
        load(DESK_VOICE__VENDORS=vendors)


def test_voice_settings_that_leave_the_fallback_no_question_are_refused(load: Load) -> None:
    with pytest.raises(ConfigError):
        load(DESK_VOICE__QUESTION_REPEATS="0")


def test_voice_settings_need_nothing_for_a_scored_run(config_dir: Callable[..., Path]) -> None:
    settings = load_settings(config_dir=config_dir(), mode="offline", service_url=URL)

    assert settings.voice.deepgram.api_key is None
