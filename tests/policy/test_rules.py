import copy

import pytest
from support.policies import NEW_ID, OLD_ID, OTHER_ID, rule_file_data

from deskagent.policy.rules import RuleFile


def refused(change: str) -> str:
    data = copy.deepcopy(rule_file_data())
    if change == "twice-in-families":
        data["families"] = {"a": [OLD_ID, NEW_ID], "b": [NEW_ID, OTHER_ID]}  # type: ignore[assignment]
    if change == "header-missing":
        data["headers"] = {OLD_ID: "x" * 64}
    if change == "rule-id-twice":
        data["rules"] = [data["rules"][0], data["rules"][0]]  # type: ignore[index]
    with pytest.raises(ValueError, match=r"policy|rule") as error:
        RuleFile.model_validate(data)
    return str(error.value)


def test_rule_file_policy_in_two_families_is_refused() -> None:
    assert "more than one family" in refused("twice-in-families")


def test_rule_file_policy_without_a_header_hash_is_refused() -> None:
    assert "header hash" in refused("header-missing")


def test_rule_file_repeated_rule_id_is_refused() -> None:
    assert "used twice" in refused("rule-id-twice")


def test_rule_file_unknown_field_is_refused() -> None:
    data = {**rule_file_data(), "extra": 1}

    with pytest.raises(ValueError, match="extra"):
        RuleFile.model_validate(data)


def test_rule_file_family_of_gives_the_whole_family() -> None:
    assert RuleFile.model_validate(rule_file_data()).family_of(NEW_ID) == (OLD_ID, NEW_ID)


def test_rule_file_rule_naming_a_policy_in_no_family_is_refused() -> None:
    data = copy.deepcopy(rule_file_data())
    data["rules"][0]["policy_id"] = "DESK-NOT-LISTED"  # type: ignore[index]

    with pytest.raises(ValueError, match="no family"):
        RuleFile.model_validate(data)


def test_rule_file_sections_for_a_policy_that_is_not_listed_is_refused() -> None:
    data = copy.deepcopy(rule_file_data())
    data["sections"] = {OLD_ID: ["1"]}

    with pytest.raises(ValueError, match="section numbers"):
        RuleFile.model_validate(data)


def test_rule_file_rule_for_a_section_that_is_not_pinned_is_refused() -> None:
    data = copy.deepcopy(rule_file_data())
    data["sections"][NEW_ID] = ["1"]  # type: ignore[index]

    with pytest.raises(ValueError, match="not pinned"):
        RuleFile.model_validate(data)
