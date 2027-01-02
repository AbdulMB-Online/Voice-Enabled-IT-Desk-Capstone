"""The models of each role, the clouds they run on, and how the desk signs in."""

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import SecretStr
from support.models_config import KEYS, MODELS, URL

from deskagent.contracts import ModelRole
from deskagent.settings import ConfigError, Mode, RoleSettings, Settings, load_settings

PLANTED = "planted-secret-8c1f"
Load = Callable[..., Settings]


@pytest.fixture
def load(config_dir: Callable[..., Path], monkeypatch: pytest.MonkeyPatch) -> Load:
    """Loads the test config with one change to its models file and the variables given."""

    def start(
        mode: str = "live", change: Callable[[dict[str, Any]], object] = len, **variables: str
    ) -> Settings:
        held = copy.deepcopy(MODELS)
        change(held)
        for name, value in variables.items():
            monkeypatch.setenv(name, value)
        folder = config_dir(models=yaml.safe_dump(held))
        return load_settings(config_dir=folder, mode=mode, service_url=URL)

    return start


def error_from(load: Load, *arguments: Any, **variables: str) -> str:
    with pytest.raises(ConfigError) as caught:
        load(*arguments, **variables)
    return str(caught.value)


def critic(held: dict[str, Any]) -> dict[str, Any]:
    role: dict[str, Any] = copy.deepcopy(held["models"]["roles"]["critic"])
    held["models"]["roles"]["critic"] = role
    return role


def test_model_settings_role_with_one_model_is_refused(load: Load) -> None:
    message = error_from(load, "offline", lambda held: critic(held)["models"].pop())

    assert "models.roles.critic.models" in message


def test_model_settings_role_with_the_same_model_twice_is_refused(load: Load) -> None:
    def repeat(held: dict[str, Any]) -> None:
        models = critic(held)["models"]
        models[1] = models[0]

    assert "same model twice" in error_from(load, "offline", repeat)


def test_model_settings_missing_role_is_refused(load: Load) -> None:
    message = error_from(load, "offline", lambda held: held["models"]["roles"].pop("critic"))

    assert "models.roles.critic" in message


def test_model_settings_reserve_that_leaves_the_first_model_no_time_is_refused(load: Load) -> None:
    message = error_from(
        load, "offline", lambda held: critic(held).update({"deadline_seconds": 2.6})
    )

    assert "leave the first model" in message


def test_model_settings_next_model_that_starts_too_late_is_refused(load: Load) -> None:
    def late(held: dict[str, Any]) -> None:
        held["models"]["roles"]["triage"] = {**critic(held), "next_model_after_seconds": 5.6}

    assert "roles.triage: next_model_after_seconds" in error_from(load, "offline", late)


def test_model_settings_two_critics_at_once_are_refused(load: Load) -> None:
    """The quicker answer would be used, so a yes could overtake a no."""
    message = error_from(
        load, "offline", lambda held: critic(held).update({"next_model_after_seconds": 3})
    )

    assert "roles.critic: next_model_after_seconds" in message


def test_model_settings_unknown_azure_deployment_is_refused(load: Load) -> None:
    def rename(held: dict[str, Any]) -> None:
        critic(held)["models"][0]["model"] = "huge"

    assert "small, medium, large" in error_from(load, "offline", rename)


def test_model_settings_offline_needs_no_key(load: Load) -> None:
    assert load("offline").mode is Mode.OFFLINE


@pytest.mark.parametrize("mode", ["live", "deployed"])
@pytest.mark.parametrize("name", sorted(KEYS))
def test_model_settings_missing_key_is_named(load: Load, mode: str, name: str) -> None:
    given = {key: value for key, value in KEYS.items() if key != name}

    assert name in error_from(load, mode, **given)


def test_model_settings_deployment_with_its_own_endpoint_and_key_needs_no_shared_one(
    load: Load,
) -> None:
    settings = load(
        DESK_BEDROCK__API_KEY="b",
        DESK_AZURE__SMALL__ENDPOINT="https://own.example",
        DESK_AZURE__SMALL__API_KEY="own",
    )

    assert settings.azure.key_for("small") == SecretStr("own")


def test_model_settings_deployment_uses_the_shared_key_by_default(load: Load) -> None:
    assert load(**KEYS).azure.key_for("small") == SecretStr(KEYS["DESK_AZURE__API_KEY"])


def test_model_settings_deployment_name_can_come_from_the_environment(load: Load) -> None:
    settings = load(**KEYS, DESK_AZURE__SMALL__DEPLOYMENT="our-luna")

    assert settings.azure.small.deployment == "our-luna"


def test_model_settings_aws_credentials_need_no_bedrock_key(load: Load) -> None:
    given = {name: value for name, value in KEYS.items() if "BEDROCK" not in name}

    settings = load(**given, DESK_BEDROCK__SIGN_IN="aws_credentials")

    assert settings.bedrock.api_key is None


@pytest.mark.parametrize(
    "endpoint", ["http://desk.example", "https://user:pass@desk.example", "desk.example"]
)
def test_model_settings_endpoint_that_would_expose_the_key_is_refused(
    load: Load, endpoint: str
) -> None:
    assert "azure.endpoint" in error_from(load, **{**KEYS, "DESK_AZURE__ENDPOINT": endpoint})


@pytest.mark.parametrize(
    "name", ["DESK_AZURE__API_KEY", "DESK_AZURE__SMALL__API_KEY", "DESK_BEDROCK__API_KEY"]
)
def test_model_settings_misspelled_key_is_not_shown(load: Load, name: str) -> None:
    assert PLANTED not in error_from(load, **KEYS, **{f"{name}S": PLANTED})


def test_model_settings_key_in_a_file_is_refused_without_showing_it(load: Load) -> None:
    message = error_from(
        load, "offline", lambda held: held["azure"]["small"].update({"api_key": PLANTED})
    )

    assert ("DESK_AZURE__SMALL__API_KEY" in message, PLANTED in message) == (True, False)


def test_model_settings_role_deadline_can_come_from_the_environment(load: Load) -> None:
    settings = load("offline", DESK_MODELS__ROLES__CRITIC__DEADLINE_SECONDS="9")

    assert settings.models.roles.of(ModelRole.CRITIC).deadline_seconds == 9


def test_model_settings_reserve_is_set_for_one_role_alone(load: Load) -> None:
    roles = load("offline", DESK_MODELS__ROLES__CRITIC__FALLBACK_RESERVE_SECONDS="3").models.roles

    assert (roles.critic.fallback_reserve_seconds, roles.triage.fallback_reserve_seconds) == (
        3,
        2.5,
    )


def test_model_settings_models_of_a_role_can_come_from_the_environment(load: Load) -> None:
    listed = (
        '[{"provider": "bedrock", "model": "anthropic.a", "effort": "low"},'
        ' {"provider": "azure", "model": "large", "effort": "high"}]'
    )

    settings = load("offline", DESK_MODELS__ROLES__CRITIC__MODELS=listed)

    assert [choice.model for choice in settings.models.roles.critic.models] == [
        "anthropic.a",
        "large",
    ]


@pytest.mark.parametrize(("place", "seconds"), [(0, 3.5), (1, 2.5)])
def test_role_settings_say_how_long_each_model_has(place: int, seconds: float) -> None:
    role = RoleSettings.model_validate(MODELS["models"]["roles"]["conversation"])

    assert role.seconds_for(place) == seconds


@pytest.mark.parametrize(("place", "seconds"), [(0, 6), (1, 4)])
def test_role_settings_overlapping_models_each_have_until_the_deadline(
    place: int, seconds: float
) -> None:
    held = {**MODELS["models"]["roles"]["conversation"], "next_model_after_seconds": 2}

    assert RoleSettings.model_validate(held).seconds_for(place) == seconds
