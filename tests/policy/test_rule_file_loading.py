import json
from pathlib import Path

import pytest
from support.policies import rule_file_data

from deskagent.policy.files import RuleFileError, load_rule_file


def test_load_rule_file_reads_a_valid_file(tmp_path: Path) -> None:
    path = tmp_path / "rules.json"
    path.write_text(json.dumps(rule_file_data()), encoding="utf-8")

    assert load_rule_file(path).handoff_queue == "Q-APP-FOLLOWUP"


def test_load_rule_file_missing_file_is_refused_with_a_fixed_message(tmp_path: Path) -> None:
    with pytest.raises(RuleFileError, match="cannot be read"):
        load_rule_file(tmp_path / "nope.json")


def test_load_rule_file_bad_json_is_refused_with_a_fixed_message(tmp_path: Path) -> None:
    path = tmp_path / "rules.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(RuleFileError, match="not valid JSON"):
        load_rule_file(path)


def test_load_rule_file_invalid_content_does_not_echo_the_content(tmp_path: Path) -> None:
    path = tmp_path / "rules.json"
    path.write_text(json.dumps({**rule_file_data(), "handoff_queue": "SECRET VALUE"}), "utf-8")

    with pytest.raises(RuleFileError) as error:
        load_rule_file(path)

    assert "SECRET" not in str(error.value)


def test_load_rule_file_non_utf8_file_is_refused_with_a_fixed_message(tmp_path: Path) -> None:
    path = tmp_path / "rules.json"
    path.write_bytes(b"\xff\xfe\x00 not utf-8")

    with pytest.raises(RuleFileError, match="cannot be read"):
        load_rule_file(path)
