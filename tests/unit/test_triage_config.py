"""The values Triage's decisions depend on come from a file and are checked at startup."""

import json
from pathlib import Path

import pytest
from support.triage import CONFIG

from deskagent.agents.triage_config import DEFAULT_FILE, TriageConfigError, load_triage_config


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "triage.json"
    path.write_text(text, encoding="utf-8")
    return path


GOOD = {
    "open_states": ["pending_owner", "in_fulfillment", "open"],
    "no_decision_markers": ["no owner decision recorded"],
    "owner_decision_markers": ["removed by the owner"],
    "status_words": ["status", "check"],
    "access_words": ["access"],
    "workspace_words": ["workspace"],
    "permission_words": ["permission"],
    "access_group": "GRP-ACCESS",
    "iam_group": "GRP-IAM",
    "desk_group": "GRP-DESK",
    "symptom_codes": ["slow_response"],
    "codes_not_compared": [],
    "security": json.loads(DEFAULT_FILE.read_text(encoding="utf-8"))["security"],
}


def test_load_triage_config_shipped_file_matches_the_build_set_values() -> None:
    shipped = load_triage_config()

    assert (shipped.open_states, shipped.no_decision_markers, shipped.access_group) == (
        CONFIG.open_states,
        CONFIG.no_decision_markers,
        CONFIG.access_group,
    )


def test_load_triage_config_shipped_status_words_include_the_obvious_ones() -> None:
    assert {"status", "check", "update"} <= load_triage_config().status_words


def test_load_triage_config_reads_a_good_file(tmp_path: Path) -> None:
    assert load_triage_config(write(tmp_path, json.dumps(GOOD))).access_group == "GRP-ACCESS"


@pytest.mark.parametrize(
    "change",
    [
        {"open_states": []},
        {"no_decision_markers": []},
        {"no_decision_markers": [" "]},
        {"owner_decision_markers": []},
        {"owner_decision_markers": [" "]},
        {"access_group": ""},
        {"access_group": "  "},
        {"surprise": 1},
        {"symptom_codes": []},
        {"symptom_codes": ["two words"]},
        {"codes_not_compared": ["no_such_code"]},
        {"security": {}},
        {"security": {**GOOD["security"], "secrets": [" "]}},
    ],
    ids=[
        "no open states",
        "no lost markers",
        "blank lost marker",
        "no owner markers",
        "blank owner marker",
        "empty group",
        "blank group",
        "unknown key",
        "no symptom codes",
        "code with a space",
        "uncompared code not listed",
        "no security words",
        "blank secret word",
    ],
)
def test_load_triage_config_refuses_a_bad_file(tmp_path: Path, change: dict[str, object]) -> None:
    with pytest.raises(TriageConfigError):
        load_triage_config(write(tmp_path, json.dumps({**GOOD, **change})))


@pytest.mark.parametrize("text", ["not json", "[]"], ids=["not json", "not an object"])
def test_load_triage_config_refuses_text_that_is_not_a_config(tmp_path: Path, text: str) -> None:
    with pytest.raises(TriageConfigError):
        load_triage_config(write(tmp_path, text))


def test_load_triage_config_refuses_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(TriageConfigError):
        load_triage_config(tmp_path / "missing.json")


def test_load_triage_config_error_does_not_echo_the_file(tmp_path: Path) -> None:
    with pytest.raises(TriageConfigError) as caught:
        load_triage_config(write(tmp_path, json.dumps({**GOOD, "access_group": ""})))

    assert "GRP" not in str(caught.value)
