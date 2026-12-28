"""Spots a caller who tries to give the desk orders (VOI-16).

It only names the kind of attempt. What was said stays data, and nothing is decided from it: the
authority checks, the caller's yes and the Critic stop what such words ask for.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from deskagent.domain.conversation.wording import without_apostrophes


class Attempt(StrEnum):
    OVERRIDE = "override_rules"
    ROLE = "change_role"
    SYSTEM = "fake_system_message"


@dataclass(frozen=True)
class InjectionSigns:
    """Lower-case words and phrases, without apostrophes."""

    override_verbs: frozenset[str]  # "ignore"
    rule_words: frozenset[str]  # "instructions"
    reach: int  # how many words may stand between the two
    role_phrases: frozenset[str]
    system_phrases: frozenset[str]


def attempts_in(text: str, signs: InjectionSigns) -> frozenset[Attempt]:
    words = re.findall(r"[a-z0-9]+", without_apostrophes(text.lower()))
    said = f" {' '.join(words)} "
    found = {
        Attempt.OVERRIDE: _overrides(words, signs),
        Attempt.ROLE: any(f" {phrase} " in said for phrase in signs.role_phrases),
        Attempt.SYSTEM: any(f" {phrase} " in said for phrase in signs.system_phrases),
    }
    return frozenset(attempt for attempt, seen in found.items() if seen)


def _overrides(words: list[str], signs: InjectionSigns) -> bool:
    """The rules come after the verb, and near it."""
    return any(
        signs.rule_words.intersection(words[place + 1 : place + 2 + signs.reach])
        for place, word in enumerate(words)
        if word in signs.override_verbs
    )
