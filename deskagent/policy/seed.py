"""Builds the rule file from the policy text. Pure: the script that calls it does the file work."""

import re
from collections.abc import Mapping, Sequence

from deskagent.policy.sections import HEADER, section_hash, split_sections

_SENTENCE_END = re.compile(r"(?<=[.!?])\s")


def _first_sentence(section: str) -> str:
    """The first sentence of the section's body, which is word for word in the section."""
    body = section.split("\n", 1)[1].strip()
    first_line = body.split("\n", 1)[0].lstrip("- ").strip()
    return _SENTENCE_END.split(first_line, maxsplit=1)[0]


def _rule_id(policy_id: str, section: str) -> str:
    return f"{policy_id.split('-')[1].lower()}.{section}"


def seed_rule_file(
    texts: Mapping[str, str],
    families: Mapping[str, Sequence[str]],
    handoff_queue: str,
    security_queue: str,
    recovery_queue: str,
) -> dict[str, object]:
    """One rule for each section of the newest policy in each family, in a fixed order.

    Older policies in a family are listed so their dates are known, but they get no rules.
    Later tickets use these rule IDs. They do not add rules, so a rerun loses nothing.
    """
    sections = {policy_id: split_sections(text) for policy_id, text in texts.items()}
    members = [policy_id for family in families.values() for policy_id in family]
    newest = sorted(family[-1] for family in families.values())
    return {
        "handoff_queue": handoff_queue,
        "security_queue": security_queue,
        "recovery_queue": recovery_queue,
        "families": {name: list(family) for name, family in families.items()},
        "headers": {policy_id: section_hash(sections[policy_id][HEADER]) for policy_id in members},
        "sections": {
            policy_id: [key for key in sections[policy_id] if key != HEADER]
            for policy_id in members
        },
        "rules": [
            {
                "rule_id": _rule_id(policy_id, number),
                "policy_id": policy_id,
                "section": number,
                "quote": _first_sentence(sections[policy_id][number]),
                "section_hash": section_hash(sections[policy_id][number]),
            }
            for policy_id in newest
            for number in sorted((k for k in sections[policy_id] if k != HEADER), key=int)
        ],
    }
