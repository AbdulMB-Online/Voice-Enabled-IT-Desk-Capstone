"""Which catalog name a caller meant, given what the recognizer thinks it heard.

A misheard name is often another real name, so a match is only ever a best guess: the caller
has to agree to it before anything uses it.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

from deskagent.contracts import HeardText, RedactedText
from deskagent.domain.conversation.wording import denied_from, undecided, without_apostrophes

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
    return tuple(re.findall(r"[a-z0-9]+", without_apostrophes(text.lower())))


def closest_span(spoken: Sequence[str], name: str) -> tuple[int, int, float]:
    """Where the run of spoken words that fits the name best starts and ends, and how well."""
    wanted = words(name)
    target = "".join(wanted)
    if not target:
        return 0, 0, 0.0
    longest = len(wanted) + _EXTRA_WORDS
    spans = (
        (start, end)
        for start in range(len(spoken))
        for end in range(start + 1, min(len(spoken), start + longest) + 1)
    )
    # Spaces are ignored. With autojunk on, letters common in a long phrase would be too.
    fits = (
        (start, end, SequenceMatcher(None, "".join(spoken[start:end]), target, False).ratio())
        for start, end in spans
    )
    return max(fits, key=lambda fit: fit[2], default=(0, 0, 0.0))


def closest_run(text: str, name: str) -> tuple[tuple[str, ...], float]:
    """The run of spoken words that fits the name best, and how well."""
    spoken = words(text)
    start, end, alike = closest_span(spoken, name)
    return spoken[start:end], alike


def similarity(text: str, name: str) -> float:
    """From 0 to 1."""
    return closest_run(text, name)[1]


def rank(
    guesses: Sequence[HeardText], candidates: Iterable[Candidate], minimum: float
) -> tuple[Match, ...]:
    """Best first. The minimum is on how alike the names are, before confidence is applied.

    Of two names that fit equally, the longer explains more of what was said.
    """
    matches = []
    for candidate in candidates:
        fits = [(similarity(guess.text, candidate.name), guess.confidence) for guess in guesses]
        scores = [alike * confidence for alike, confidence in fits if alike >= minimum]
        if scores:
            matches.append(Match(candidate.key, candidate.name, max(scores)))
    return tuple(sorted(matches, key=lambda match: (-match.score, -len(match.name), match.key)))


def meant(
    guesses: Sequence[HeardText], matches: Sequence[Match], minimum: float
) -> tuple[Match, ...]:
    """The matches without the names the caller ruled out. None at all if the choice is open."""
    left, ranked = list(guesses), tuple(matches)
    while ranked:
        top = ranked[0]
        likeliest = max(left, key=lambda guess: similarity(guess.text, top.name) * guess.confidence)
        spoken = words(likeliest.text)
        start, end, _ = closest_span(spoken, top.name)
        if undecided(spoken, start, end):
            return ()
        if denied_from(spoken, start) is None:
            return () if _another_in_full(spoken, start, end, ranked[1:]) else ranked
        # Words that were ruled out must not count towards a name that sounds like them.
        left = [_without(guess, top.name, minimum) for guess in left]
        ranked = rank(left, [Candidate(m.key, m.name) for m in ranked[1:]], minimum)
    return ()


def _another_in_full(spoken: Sequence[str], start: int, end: int, others: Sequence[Match]) -> bool:
    for other in others:
        first, last, alike = closest_span(spoken, other.name)
        apart = last <= start or first >= end
        if apart and alike == 1 and denied_from(spoken, first) is None:
            return True
    return False


def _without(guess: HeardText, name: str, minimum: float) -> HeardText:
    spoken = words(guess.text)
    start, end, alike = closest_span(spoken, name)
    if alike < minimum:
        return guess
    denied = denied_from(spoken, start)
    kept = (*spoken[: start if denied is None else denied], *spoken[end:])
    return guess.model_copy(update={"text": RedactedText(" ".join(kept))})
