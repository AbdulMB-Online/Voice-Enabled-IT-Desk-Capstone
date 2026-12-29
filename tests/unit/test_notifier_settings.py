"""The settings of the incident emails, and what real ones need (VOI-17)."""

from collections.abc import Callable

import pytest
from support.models_config import KEYS, MESSAGES_READY, URL

from deskagent.settings import ConfigError, Mode, Settings, load_settings, secret_values

Load = Callable[..., Settings]


@pytest.fixture
def load(monkeypatch: pytest.MonkeyPatch) -> Load:
    def start(mode: str = "live", without: str = "", **changes: str) -> Settings:
        for name, value in {**KEYS, **MESSAGES_READY, **changes}.items():
            if name != without:
                monkeypatch.setenv(name, value)
        return load_settings(mode=mode, service_url=URL)

    return start


def test_notifier_settings_ship_with_real_messages_off() -> None:
    assert not load_settings(mode=Mode.OFFLINE, service_url=URL).notifier.real_messages


def test_real_messages_with_everything_set_are_accepted(load: Load) -> None:
    assert load().notifier.real_messages


def test_real_messages_in_an_offline_run_are_refused(load: Load) -> None:
    with pytest.raises(ConfigError, match="offline"):
        load("offline")


@pytest.mark.parametrize("missing", [name for name in MESSAGES_READY if "REAL" not in name])
def test_real_messages_without_a_key_or_a_recipient_are_refused(load: Load, missing: str) -> None:
    with pytest.raises(ConfigError, match=missing):
        load(without=missing)


def test_real_messages_with_a_list_for_a_site_need_no_test_address(load: Load) -> None:
    lists = '{"SITE-1": "harbor@example.com"}'
    settings = load(without="DESK_NOTIFIER__TEST_ADDRESS", DESK_NOTIFIER__SITE_ADDRESSES=lists)

    assert list(settings.notifier.site_addresses) == ["SITE-1"]


def test_addresses_of_the_sites_are_secrets_for_the_log(load: Load) -> None:
    settings = load(DESK_NOTIFIER__SITE_ADDRESSES='{"SITE-1": "harbor@example.com"}')

    assert "harbor@example.com" in [s.get_secret_value() for s in secret_values(settings)]


def test_a_broken_list_of_addresses_is_refused_without_repeating_it(load: Load) -> None:
    with pytest.raises(ConfigError) as refused:
        load(DESK_NOTIFIER__SITE_ADDRESSES='{"SITE-1": harbor@example.com')

    assert "harbor" not in str(refused.value)
