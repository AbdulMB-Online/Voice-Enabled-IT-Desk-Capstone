from pathlib import Path

import pytest
import yaml
from support.models_config import KEYS

from deskagent.contracts import ModelRole
from deskagent.settings import CONFIG_DIR, Mode, Provider, accepted_variables, load_settings

URL = "http://127.0.0.1:8770"
ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("mode", list(Mode))
def test_shipped_config_loads_for_every_mode(mode: Mode, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in KEYS.items():
        monkeypatch.setenv(name, value)

    assert load_settings(mode=mode, service_url=URL).mode is mode


@pytest.mark.parametrize("path", sorted(CONFIG_DIR.glob("*.yaml")), ids=lambda p: p.name)
def test_shipped_config_sets_no_service_url(path: Path) -> None:
    held = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    assert "url" not in held.get("service", {})


def test_env_example_lists_every_accepted_variable_without_a_value() -> None:
    lines = (ROOT / "env.example").read_text(encoding="utf-8").splitlines()

    listed = [line for line in lines if line and not line.startswith("#")]

    assert listed == [f"{name}=" for name in accepted_variables()]


def test_shipped_config_needs_no_model_key_offline() -> None:
    assert load_settings(mode=Mode.OFFLINE, service_url=URL).azure.api_key is None


def test_shipped_config_gives_every_role_a_backup_on_another_cloud() -> None:
    roles = load_settings(mode=Mode.OFFLINE, service_url=URL).models.roles

    clouds = [{choice.provider for choice in roles.of(role).models} for role in ModelRole]

    assert clouds == [set(Provider)] * len(ModelRole)


def test_shipped_config_gives_the_critics_backup_half_of_its_time() -> None:
    critic = load_settings(mode=Mode.OFFLINE, service_url=URL).models.roles.critic

    assert critic.fallback_reserve_seconds == critic.deadline_seconds / 2


@pytest.mark.parametrize(("role", "seconds"), [("conversation", 3), ("triage", 2)])
def test_shipped_config_starts_the_backup_while_a_slow_model_is_still_going(
    role: str, seconds: float
) -> None:
    """Measured on 710 openings and 1,386 Triage requests (docs/components/llm.md)."""
    roles = load_settings(mode=Mode.OFFLINE, service_url=URL).models.roles

    assert roles.of(ModelRole(role)).next_model_after_seconds == seconds


def test_shipped_config_gives_the_first_critic_its_measured_time() -> None:
    """Every one of 348 timed reviews was answered within 5 seconds (docs/components/llm.md)."""
    critic = load_settings(mode=Mode.OFFLINE, service_url=URL).models.roles.critic

    assert critic.seconds_for(0) == 5


def test_shipped_config_stops_waiting_for_conversation_before_the_second_holding_phrase() -> None:
    settings = load_settings(mode=Mode.OFFLINE, service_url=URL)
    pace = settings.voice.pace

    waited = settings.models.roles.conversation.deadline_seconds

    assert waited < pace.holding_seconds + pace.still_holding_seconds
