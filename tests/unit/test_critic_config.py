import json
from pathlib import Path

import pytest
from support.book import real_book

from deskagent.agents.critic_config import DEFAULT_FILE, CriticConfigError, load_critic_config
from deskagent.agents.triage_config import load_triage_config
from deskagent.contracts import RuleRef
from deskagent.domain.critic.case import WriteCase
from deskagent.guardrails.model_input import screen_model_input

GOOD = json.loads(DEFAULT_FILE.read_text(encoding="utf-8"))
SECTIONS = sorted({rule_id for listed in GOOD["sections"].values() for rule_id in listed})


def write(folder: Path, text: str) -> Path:
    path = folder / "critic.json"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_critic_config_reads_the_services_words_as_triage_does() -> None:
    critic, triage = load_critic_config(), load_triage_config()

    assert (
        critic.open_states,
        critic.no_decision_markers,
        critic.owner_decision_markers,
        critic.job_markers,
    ) == (
        triage.open_states,
        triage.no_decision_markers,
        triage.owner_decision_markers,
        triage.job_markers,
    )


@pytest.mark.parametrize("rule_id", SECTIONS)
def test_shipped_section_is_a_rule_in_force(rule_id: str) -> None:
    assert isinstance(real_book().rule(rule_id), RuleRef)


@pytest.mark.parametrize("rule_id", SECTIONS)
def test_shipped_section_reaches_a_model_whole(rule_id: str) -> None:
    """Some speak of passwords, and the screen could cut words out of the rule."""
    text = str(real_book().text_of(rule_id))

    assert screen_model_input(text) == text


@pytest.mark.parametrize(
    "change",
    [
        {"identity_group": ""},
        {"desk_group": "two words"},
        {"surprise": 1},
        {"sections": {}},
        {"sections": {**GOOD["sections"], "note": []}},
        {"sections": {k: v for k, v in GOOD["sections"].items() if k != WriteCase.REPORT}},
        {"sections": {**GOOD["sections"], "refund": ["access.1"]}},
    ],
    ids=[
        "no identity group",
        "group with a space",
        "unknown key",
        "no sections",
        "a write with none",
        "a write left out",
        "an unknown write",
    ],
)
def test_load_critic_config_refuses_a_bad_file(tmp_path: Path, change: dict[str, object]) -> None:
    with pytest.raises(CriticConfigError):
        load_critic_config(write(tmp_path, json.dumps({**GOOD, **change})))


@pytest.mark.parametrize("text", ["not json", "[]"], ids=["not json", "not an object"])
def test_load_critic_config_refuses_text_that_is_not_a_config(tmp_path: Path, text: str) -> None:
    with pytest.raises(CriticConfigError):
        load_critic_config(write(tmp_path, text))


def test_load_critic_config_refuses_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(CriticConfigError):
        load_critic_config(tmp_path / "missing.json")


def test_load_critic_config_error_does_not_echo_the_file(tmp_path: Path) -> None:
    with pytest.raises(CriticConfigError) as refused:
        load_critic_config(write(tmp_path, json.dumps({**GOOD, "desk_group": "Falcon 88"})))

    assert "Falcon" not in str(refused.value)
