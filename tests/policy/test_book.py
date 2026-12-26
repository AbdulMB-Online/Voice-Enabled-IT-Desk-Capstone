from datetime import datetime

import pytest
from support.policies import (
    AFTER,
    BEFORE,
    CUTOVER,
    NEW_ID,
    NEW_TEXT,
    OLD_ID,
    OTHER_ID,
    TEXTS,
    rule_file_data,
)

from deskagent.contracts import RuleRef
from deskagent.policy.book import BlockedBecause, BlockedRule, PolicyBook, PolicySnapshot
from deskagent.policy.rules import RuleFile
from deskagent.policy.sections import section_hash, split_sections


def book_for(
    started_at: datetime | None,
    texts: dict[str, str] | None = None,
    data: dict[str, object] | None = None,
) -> PolicyBook:
    rules = RuleFile.model_validate(data or rule_file_data())
    snapshot = PolicySnapshot.from_texts(TEXTS if texts is None else texts)
    return PolicyBook.for_call(snapshot, rules, started_at)


def test_rule_in_force_returns_the_rule_ref_with_the_real_hash() -> None:
    expected = RuleRef(
        rule_id="triage.match",
        policy_id=NEW_ID,
        section="1",
        section_hash=section_hash(split_sections(NEW_TEXT)["1"]),
    )

    assert book_for(AFTER).rule("triage.match") == expected


def test_rule_on_the_effective_date_is_in_force() -> None:
    assert isinstance(book_for(CUTOVER).rule("triage.match"), RuleRef)


def test_rule_the_second_before_the_effective_date_is_blocked_not_in_force() -> None:
    assert book_for(BEFORE).rule("triage.match") == BlockedRule(BlockedBecause.NOT_IN_FORCE)


def test_rule_with_no_start_date_is_blocked_not_in_force() -> None:
    assert book_for(None).rule("triage.match") == BlockedRule(BlockedBecause.NOT_IN_FORCE)


def test_rule_unknown_id_is_blocked_unknown_rule() -> None:
    assert book_for(AFTER).rule("nothing.here") == BlockedRule(BlockedBecause.UNKNOWN_RULE)


def test_rule_changed_section_blocks_that_rule() -> None:
    texts = {**TEXTS, NEW_ID: NEW_TEXT.replace("Match by component.", "Match by title.")}

    assert book_for(AFTER, texts).rule("triage.match") == BlockedRule(
        BlockedBecause.SECTION_CHANGED
    )


def test_rule_changed_section_leaves_the_other_sections_rules_working() -> None:
    texts = {**TEXTS, NEW_ID: NEW_TEXT.replace("Match by component.", "Match by title.")}

    assert isinstance(book_for(AFTER, texts).rule("triage.isolated"), RuleRef)


def test_rule_changed_section_leaves_other_policies_working() -> None:
    texts = {**TEXTS, NEW_ID: NEW_TEXT.replace("Match by component.", "Match by title.")}

    assert isinstance(book_for(AFTER, texts).rule("other.only"), RuleRef)


def test_rule_removed_section_is_blocked_section_changed() -> None:
    texts = {**TEXTS, NEW_ID: NEW_TEXT.split("## 2.")[0]}

    assert book_for(AFTER, texts).rule("triage.isolated") == BlockedRule(
        BlockedBecause.SECTION_CHANGED
    )


def test_rule_changed_header_blocks_every_rule_of_that_policy() -> None:
    texts = {**TEXTS, NEW_ID: NEW_TEXT.replace("Supersedes DESK-T-2025.", "Supersedes nothing.")}

    assert book_for(AFTER, texts).rule("triage.isolated") == BlockedRule(
        BlockedBecause.SECTION_CHANGED
    )


def test_rule_unreadable_header_is_blocked_header_unreadable() -> None:
    changed = NEW_TEXT.replace("Effective 2026-07-01.", "Effective soon.")
    data = rule_file_data({**TEXTS, NEW_ID: changed})

    assert book_for(AFTER, {**TEXTS, NEW_ID: changed}, data).rule("triage.match") == BlockedRule(
        BlockedBecause.HEADER_UNREADABLE
    )


def test_rule_missing_policy_text_is_blocked_policy_unavailable() -> None:
    texts = {key: text for key, text in TEXTS.items() if key != OTHER_ID}

    assert book_for(AFTER, texts).rule("other.only") == BlockedRule(
        BlockedBecause.POLICY_UNAVAILABLE
    )


def test_rule_unavailable_snapshot_blocks_every_rule() -> None:
    rules = RuleFile.model_validate(rule_file_data())
    book = PolicyBook.for_call(PolicySnapshot.unavailable(), rules, AFTER)

    assert book.rule("triage.match") == BlockedRule(BlockedBecause.POLICY_UNAVAILABLE)


def test_rule_later_policy_in_the_family_takes_over_on_its_own_date() -> None:
    newer = NEW_TEXT.replace("2026-07-01", "2027-01-01").replace("DESK-T-2026", "DESK-T-2027")
    texts = {**TEXTS, "DESK-T-2027": newer}
    data = rule_file_data(texts)
    data["families"] = {"triage": [OLD_ID, NEW_ID, "DESK-T-2027"], "other": [OTHER_ID]}

    assert book_for(datetime(2027, 2, 1), texts, data).rule("triage.match") == BlockedRule(
        BlockedBecause.NOT_IN_FORCE
    )


def test_rule_in_no_family_is_refused_when_the_rule_file_is_read() -> None:
    data = rule_file_data()
    data["families"] = {"triage": [OLD_ID, NEW_ID]}

    with pytest.raises(ValueError, match="family"):
        RuleFile.model_validate(data)


def test_book_hands_off_to_the_queue_in_the_rule_file() -> None:
    assert book_for(AFTER).handoff_queue == "Q-APP-FOLLOWUP"


def test_book_sends_a_compromise_to_the_security_queue_in_the_rule_file() -> None:
    assert book_for(AFTER).security_queue == "Q-SECOPS"


def test_rule_policy_with_a_repeated_section_number_is_blocked_policy_unavailable() -> None:
    texts = {**TEXTS, OTHER_ID: TEXTS[OTHER_ID] + "\n## 1. Again\nTwice.\n"}

    assert book_for(AFTER, texts).rule("other.only") == BlockedRule(
        BlockedBecause.POLICY_UNAVAILABLE
    )


def test_rule_new_section_in_the_policy_blocks_its_rules() -> None:
    texts = {**TEXTS, NEW_ID: NEW_TEXT + "\n## 3. Added later\nSomething new.\n"}

    assert book_for(AFTER, texts).rule("triage.match") == BlockedRule(
        BlockedBecause.SECTION_CHANGED
    )


def test_rule_new_section_leaves_other_policies_working() -> None:
    texts = {**TEXTS, NEW_ID: NEW_TEXT + "\n## 3. Added later\nSomething new.\n"}

    assert isinstance(book_for(AFTER, texts).rule("other.only"), RuleRef)


def test_book_sends_a_reset_to_the_recovery_queue_in_the_rule_file() -> None:
    assert book_for(AFTER).recovery_queue == "Q-IDENTITY-RECOVERY"


def test_text_of_a_rule_in_force_is_its_whole_section() -> None:
    assert book_for(AFTER).text_of("triage.match") == split_sections(NEW_TEXT)["1"]


def test_text_of_a_rule_not_in_force_is_blocked() -> None:
    assert book_for(BEFORE).text_of("triage.match") == BlockedRule(BlockedBecause.NOT_IN_FORCE)
