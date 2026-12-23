"""Builds the rule file from the policy text. Pure: the script that calls it does the file work."""

import re
from collections.abc import Iterable, Mapping, Sequence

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
    cited: Iterable[tuple[str, str]],
    handoff_queue: str,
) -> dict[str, object]:
    """One rule for each cited (policy, section), in a fixed order, so a rerun changes nothing."""
    sections = {policy_id: split_sections(text) for policy_id, text in texts.items()}
    members = [policy_id for family in families.values() for policy_id in family]
    ordered = sorted(set(cited), key=lambda pair: (pair[0], int(pair[1])))
    return {
        "handoff_queue": handoff_queue,
        "families": {name: list(family) for name, family in families.items()},
        "headers": {policy_id: section_hash(sections[policy_id][HEADER]) for policy_id in members},
        "rules": [
            {
                "rule_id": _rule_id(policy_id, section),
                "policy_id": policy_id,
                "section": section,
                "quote": _first_sentence(sections[policy_id][section]),
                "section_hash": section_hash(sections[policy_id][section]),
            }
            for policy_id, section in ordered
        ],
    }
