"""Which catalog name a caller meant, given what the recognizer thinks it heard.

A misheard name is often another real name, so a match is only ever a best guess: the caller
has to agree to it before anything uses it.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

from deskagent.contracts import HeardText

# The recognizer may split one word in two ("lark spur"), so look at a few words more than
# the name has.
_EXTRA_WORDS = 2


@dataclass(frozen=True)
class Candidate:
    key: str
    name: str


@dataclass(frozen=True)
class Match:
    key: str
    name: str
    score: float


def words(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[a-z0-9]+", text.lower().replace("'", "")))


def similarity(text: str, name: str) -> float:
    """How well the closest run of spoken words fits the name, from 0 to 1, ignoring spaces."""
    spoken, wanted = words(text), words(name)
    target = "".join(wanted)
    if not target:
        return 0.0
    longest = len(wanted) + _EXTRA_WORDS
    runs = (
        "".join(spoken[start:end])
        for start in range(len(spoken))
        for end in range(start + 1, min(len(spoken), start + longest) + 1)
    )
    return max((SequenceMatcher(None, run, target).ratio() for run in runs), default=0.0)


def rank(
    guesses: Sequence[HeardText], candidates: Iterable[Candidate], minimum: float
) -> tuple[Match, ...]:
    """Best first. The minimum is on how alike the names are, before confidence is applied."""
    matches = []
    for candidate in candidates:
        fits = [(similarity(guess.text, candidate.name), guess.confidence) for guess in guesses]
        scores = [alike * confidence for alike, confidence in fits if alike >= minimum]
        if scores:
            matches.append(Match(candidate.key, candidate.name, max(scores)))
    return tuple(sorted(matches, key=lambda match: (-match.score, match.key)))
