from policy.conftest import NEW_ID, NEW_TEXT, OLD_ID, OTHER_ID, TEXTS

from deskagent.policy.rules import Rule, RuleFile
from deskagent.policy.sections import split_sections
from deskagent.policy.seed import seed_rule_file

FAMILIES = {"triage": (OLD_ID, NEW_ID), "other": (OTHER_ID,)}
CITED = [(NEW_ID, "2"), (NEW_ID, "1"), (OTHER_ID, "1"), (NEW_ID, "1")]


def seeded() -> RuleFile:
    return RuleFile.model_validate(seed_rule_file(TEXTS, FAMILIES, CITED, "Q-APP-FOLLOWUP"))


def rule_named(rule_id: str) -> Rule:
    return next(rule for rule in seeded().rules if rule.rule_id == rule_id)


def test_seed_rule_file_makes_one_rule_per_cited_section() -> None:
    assert [rule.rule_id for rule in seeded().rules] == ["o.1", "t.1", "t.2"]


def test_seed_rule_file_names_a_rule_from_the_policy_name_and_section() -> None:
    rule = rule_named("t.1")

    assert (rule.policy_id, rule.section) == (NEW_ID, "1")


def test_seed_rule_file_quote_is_found_word_for_word_in_the_section() -> None:
    rule = rule_named("t.2")

    assert rule.quote in split_sections(NEW_TEXT)["2"]


def test_seed_rule_file_quote_is_the_first_sentence_of_the_body() -> None:
    assert rule_named("t.2").quote == "Use the article."


def test_seed_rule_file_hashes_every_policy_header() -> None:
    assert set(seeded().headers) == {OLD_ID, NEW_ID, OTHER_ID}


def test_seed_rule_file_is_the_same_every_time() -> None:
    first = seed_rule_file(TEXTS, FAMILIES, CITED, "Q")

    assert first == seed_rule_file(TEXTS, FAMILIES, list(reversed(CITED)), "Q")
