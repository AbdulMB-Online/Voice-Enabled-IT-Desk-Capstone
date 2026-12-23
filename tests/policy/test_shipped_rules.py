"""The rule file that ships, checked against the real policy text in data/policies/."""

from datetime import datetime
from pathlib import Path

import pytest
from support.policies import AFTER, BEFORE

from deskagent.contracts import RuleRef
from deskagent.policy.book import BlockedBecause, BlockedRule, PolicyBook, PolicySnapshot
from deskagent.policy.files import load_rule_file
from deskagent.policy.rules import Rule
from deskagent.policy.sections import split_sections

POLICIES = Path(__file__).resolve().parents[2] / "data" / "policies"
RULES = load_rule_file()
TEXTS = {path.stem: path.read_text(encoding="utf-8") for path in POLICIES.glob("*.md")}
RULE_IDS = [rule.rule_id for rule in RULES.rules]


def book(started_at: datetime | None) -> PolicyBook:
    return PolicyBook.for_call(PolicySnapshot.from_texts(TEXTS), RULES, started_at)


@pytest.mark.parametrize("rule_id", RULE_IDS)
def test_shipped_rule_on_a_build_set_date_matches_the_policy_text(rule_id: str) -> None:
    assert isinstance(book(AFTER).rule(rule_id), RuleRef)


@pytest.mark.parametrize("rule_id", RULE_IDS)
def test_shipped_rule_before_the_cutover_is_blocked(rule_id: str) -> None:
    assert book(BEFORE).rule(rule_id) == BlockedRule(BlockedBecause.NOT_IN_FORCE)


@pytest.mark.parametrize("rule", RULES.rules, ids=RULE_IDS)
def test_shipped_rule_quote_is_found_word_for_word_in_its_section(rule: Rule) -> None:
    section = split_sections(TEXTS[rule.policy_id])[rule.section]

    assert rule.quote in section


def test_shipped_rules_never_cite_the_superseded_triage_policy() -> None:
    assert "DESK-TRIAGE-2025" not in {rule.policy_id for rule in RULES.rules}


def test_shipped_rules_every_policy_in_the_data_folder_has_a_header_hash() -> None:
    assert set(RULES.headers) == set(TEXTS)


def test_shipped_rules_hand_off_to_the_follow_up_queue() -> None:
    assert RULES.handoff_queue == "Q-APP-FOLLOWUP"


def test_shipped_rules_cover_every_section_of_every_policy_in_force() -> None:
    covered = {(rule.policy_id, rule.section) for rule in RULES.rules}
    wanted = {
        (policy_id, number)
        for policy_id, numbers in RULES.sections.items()
        if policy_id != "DESK-TRIAGE-2025"
        for number in numbers
    }

    assert covered == wanted


def test_shipped_rules_pin_the_section_numbers_in_the_policy_text() -> None:
    pinned = {policy_id: tuple(numbers) for policy_id, numbers in RULES.sections.items()}
    actual = {
        policy_id: tuple(key for key in split_sections(text) if key != "0")
        for policy_id, text in TEXTS.items()
    }

    assert pinned == actual
