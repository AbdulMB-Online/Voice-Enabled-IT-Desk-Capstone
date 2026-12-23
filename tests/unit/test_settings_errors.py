from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import Field, SecretStr

from deskagent.settings import ConfigError, Section, Settings, load_settings

URL = "http://127.0.0.1:8770"
PLANTED = "planted-secret-8c1f"


class DatabaseSettings(Section):
    password: SecretStr | None = None


class SettingsWithSecret(Settings):
    """Stands in for a later ticket's section that holds a secret."""

    database: DatabaseSettings = DatabaseSettings()
    replicas: list[DatabaseSettings] = Field(default_factory=list)
    regions: dict[str, DatabaseSettings] = Field(default_factory=dict)


def error_from(folder: Path, **arguments: object) -> str:
    options: dict[str, object] = {"mode": "offline", "service_url": URL, **arguments}
    with pytest.raises(ConfigError) as caught:
        load_settings(config_dir=folder, **options)  # type: ignore[arg-type]
    return str(caught.value)


def test_load_settings_no_mode_named_is_refused(config_dir: Callable[..., Path]) -> None:
    assert "DESK_MODE" in error_from(config_dir(), mode=None)


def test_load_settings_unknown_mode_is_refused(config_dir: Callable[..., Path]) -> None:
    assert "offline, live, deployed" in error_from(config_dir(), mode="production")


def test_load_settings_no_service_url_is_refused(config_dir: Callable[..., Path]) -> None:
    assert "DESK_SERVICE__URL" in error_from(config_dir(), service_url=None)


@pytest.mark.parametrize("url", ["not a url", "ftp://desk.example", ""])
def test_load_settings_invalid_service_url_is_refused(
    config_dir: Callable[..., Path], url: str
) -> None:
    assert "service.url" in error_from(config_dir(), service_url=url)


def test_load_settings_url_with_password_is_refused_without_showing_it(
    config_dir: Callable[..., Path],
) -> None:
    message = error_from(config_dir(), service_url=f"http://desk:{PLANTED}@desk.example")

    assert PLANTED not in message


@pytest.mark.parametrize(
    ("text", "key"),
    [("colour: blue\n", "colour"), ("logging:\n  levle: INFO\n", "logging.levle")],
)
def test_load_settings_unknown_key_in_a_file_is_refused(
    config_dir: Callable[..., Path], text: str, key: str
) -> None:
    assert key in error_from(config_dir(offline=text))


def test_load_settings_mode_set_in_a_file_is_refused(config_dir: Callable[..., Path]) -> None:
    assert "mode" in error_from(config_dir(offline="mode: live\n"))


@pytest.mark.parametrize("name", ["base", "offline"])
def test_load_settings_missing_file_is_named(config_dir: Callable[..., Path], name: str) -> None:
    folder = config_dir()
    (folder / f"{name}.yaml").unlink()

    assert f"{name}.yaml" in error_from(folder)


@pytest.mark.parametrize("text", ["- one\n- two\n", "just text\n", "1: one\n"])
def test_load_settings_file_that_is_not_a_set_of_named_values_is_refused(
    config_dir: Callable[..., Path], text: str
) -> None:
    assert "offline.yaml" in error_from(config_dir(offline=text))


def test_load_settings_broken_yaml_reports_the_line(config_dir: Callable[..., Path]) -> None:
    assert "line 2" in error_from(config_dir(offline="logging:\n  level: INFO: x\n"))


def test_load_settings_broken_yaml_does_not_quote_the_file(
    config_dir: Callable[..., Path],
) -> None:
    message = error_from(config_dir(offline=f"token: {PLANTED}: oops\n"))

    assert PLANTED not in message


@pytest.mark.parametrize("name", ["DESK_SERVCE_URL", "DESK_SERVICE__URLL", "desk_colour"])
def test_load_settings_unknown_variable_is_named(
    config_dir: Callable[..., Path], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv(name, "x")

    assert name in error_from(config_dir())


def test_load_settings_unknown_variable_value_is_not_shown(
    config_dir: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESK_SERVCE_URL", PLANTED)

    assert PLANTED not in error_from(config_dir())


@pytest.mark.parametrize(
    "name", ["DESK_LOGGING__LEVEL", "DESK_LOGGING", "DESK_MODE", "DESK_SERVICE__URL"]
)
def test_load_settings_invalid_value_in_a_variable_is_not_shown(
    config_dir: Callable[..., Path], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv(name, PLANTED)

    assert PLANTED not in error_from(
        config_dir(),
        mode=None if name == "DESK_MODE" else "offline",
        service_url=None if name == "DESK_SERVICE__URL" else URL,
    )


def test_load_settings_secret_written_in_a_file_is_refused(
    config_dir: Callable[..., Path],
) -> None:
    folder = config_dir(offline=f"database:\n  password: {PLANTED}\n")

    message = error_from(folder, settings_type=SettingsWithSecret)

    assert "database.password" in message and PLANTED not in message


def test_load_settings_secret_from_the_environment_is_accepted(
    config_dir: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DESK_DATABASE__PASSWORD", PLANTED)

    settings = load_settings(
        config_dir=config_dir(), mode="offline", service_url=URL, settings_type=SettingsWithSecret
    )

    assert settings.database.password == SecretStr(PLANTED)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("replicas:\n  - password: {}\n", "replicas.password"),
        ("regions:\n  eu:\n    password: {}\n", "regions.eu.password"),
    ],
    ids=["list", "mapping"],
)
def test_load_settings_secret_nested_in_a_file_is_refused(
    config_dir: Callable[..., Path], text: str, key: str
) -> None:
    folder = config_dir(offline=text.format(PLANTED))

    message = error_from(folder, settings_type=SettingsWithSecret)

    assert key in message and PLANTED not in message


@pytest.mark.parametrize("name", ["CONNECT_TIMEOUT_SECONDS", "READ_TIMEOUT_SECONDS"])
def test_load_settings_timeout_of_zero_is_refused(
    config_dir: Callable[..., Path], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv(f"DESK_SERVICE__{name}", "0")

    assert f"service.{name.lower()}" in error_from(config_dir())
