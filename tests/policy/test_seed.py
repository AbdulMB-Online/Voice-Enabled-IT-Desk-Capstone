from support.policies import NEW_ID, NEW_TEXT, OLD_ID, OTHER_ID, TEXTS

from deskagent.policy.rules import Rule, RuleFile
from deskagent.policy.sections import split_sections
from deskagent.policy.seed import seed_rule_file

FAMILIES = {"triage": (OLD_ID, NEW_ID), "other": (OTHER_ID,)}


def seeded() -> RuleFile:
    return RuleFile.model_validate(
        seed_rule_file(TEXTS, FAMILIES, "Q-APP-FOLLOWUP", "Q-SECOPS", "Q-IDENTITY-RECOVERY")
    )


def rule_named(rule_id: str) -> Rule:
    return next(rule for rule in seeded().rules if rule.rule_id == rule_id)


def test_seed_rule_file_makes_one_rule_per_section_of_each_newest_policy() -> None:
    assert [rule.rule_id for rule in seeded().rules] == ["o.1", "t.1", "t.2"]


def test_seed_rule_file_makes_no_rule_for_a_superseded_policy() -> None:
    assert OLD_ID not in {rule.policy_id for rule in seeded().rules}


def test_seed_rule_file_names_a_rule_from_the_policy_name_and_section() -> None:
    rule = rule_named("t.1")

    assert (rule.policy_id, rule.section) == (NEW_ID, "1")


def test_seed_rule_file_quote_is_found_word_for_word_in_the_section() -> None:
    assert rule_named("t.2").quote in split_sections(NEW_TEXT)["2"]


def test_seed_rule_file_quote_is_the_first_sentence_of_the_body() -> None:
    assert rule_named("t.2").quote == "Use the article."


def test_seed_rule_file_hashes_every_policy_header() -> None:
    assert set(seeded().headers) == {OLD_ID, NEW_ID, OTHER_ID}


def test_seed_rule_file_pins_the_section_numbers_of_every_policy() -> None:
    assert dict(seeded().sections) == {OLD_ID: ("1",), NEW_ID: ("1", "2"), OTHER_ID: ("1",)}


def test_seed_rule_file_is_the_same_every_time() -> None:
    assert seed_rule_file(TEXTS, FAMILIES, "Q", "S", "R") == seed_rule_file(
        TEXTS, FAMILIES, "Q", "S", "R"
    )
