"""The database is optional, and half an address is a mistake, not a run without one."""

import pytest
from support.models_config import KEYS

from deskagent.settings import ConfigError, DatabaseSettings, load_settings

URL = "http://127.0.0.1:8770"
APP = "postgresql://app:hunter2@127.0.0.1/desk"
READER = "postgresql://reader:hunter2@127.0.0.1/desk"


def database(monkeypatch: pytest.MonkeyPatch, **given: str) -> DatabaseSettings:
    for name, value in given.items():
        monkeypatch.setenv(f"DESK_DATABASE__{name.upper()}", value)
    return load_settings(mode="offline", service_url=URL).database


def test_database_with_no_address_is_not_used(monkeypatch: pytest.MonkeyPatch) -> None:
    assert database(monkeypatch).in_use is False


def test_database_with_both_logins_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    assert database(monkeypatch, url=APP, trace_reader_url=READER).in_use is True


@pytest.mark.parametrize("given", [{"url": APP}, {"trace_reader_url": READER}])
def test_database_with_one_login_is_refused(
    given: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ConfigError, match="needs both"):
        database(monkeypatch, **given)


def test_database_password_never_shows(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "hunter2" not in repr(database(monkeypatch, url=APP, trace_reader_url=READER))


def test_database_password_is_not_in_the_error(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ConfigError) as refused:
        database(monkeypatch, url=APP)

    assert "hunter2" not in str(refused.value)


@pytest.mark.parametrize("mode", ["live", "deployed"])
def test_database_is_optional_in_a_real_run(mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in KEYS.items():
        monkeypatch.setenv(name, value)

    assert load_settings(mode=mode, service_url=URL).database.in_use is False
