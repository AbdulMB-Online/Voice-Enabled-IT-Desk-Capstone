"""Which catalog name a caller meant, given what the recognizer thinks it heard.

A misheard name is often another real name, so a match is only ever a best guess: the caller
has to agree to it before anything uses it.
"""

import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import pairwise

from deskagent.contracts import HeardText, RedactedText
from deskagent.domain.conversation.config import NameSearch
from deskagent.domain.conversation.wording import denied_from, undecided, without_apostrophes

# The recognizer may split one word in two ("lark spur"), so look at a few words more than
# the name has.
_EXTRA_WORDS = 2
# No name is longer. Comparing a longer phrase with every run of words takes seconds.
_LONGEST_NAME = 8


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
    spans = _long_spans if len(wanted) > _LONGEST_NAME else _every_span
    # Spaces are ignored. With autojunk on, letters common in a long phrase would be too.
    matcher = SequenceMatcher(None, "", target, False)
    best = (0, 0, 0.0)
    for start, end in spans(spoken, wanted):
        matcher.set_seq1("".join(spoken[start:end]))
        # The quick ratio is never too low, so a run that cannot win is skipped.
        if matcher.real_quick_ratio() > best[2] and (alike := matcher.ratio()) > best[2]:
            best = (start, end, alike)
    return best


def _every_span(spoken: Sequence[str], wanted: Sequence[str]) -> Iterable[tuple[int, int]]:
    longest = len(wanted) + _EXTRA_WORDS
    return (
        (start, end)
        for start in range(len(spoken))
        for end in range(start + 1, min(len(spoken), start + longest) + 1)
    )


def _long_spans(spoken: Sequence[str], wanted: Sequence[str]) -> Iterable[tuple[int, int]]:
    """Where a long phrase can be, from the whole words that both have, in one pass.

    Either all the shared words belong to it, or only the longest run of them does.
    """
    shared = SequenceMatcher(None, spoken, wanted, False).get_matching_blocks()[:-1]
    if not shared:
        return ()
    longest = max(shared, key=lambda block: block.size)
    starts = {max(0, block.a - block.b) for block in (shared[0], longest)}
    ends = {min(len(spoken), block.a + len(wanted) - block.b) for block in (shared[-1], longest)}
    return ((start, end) for start in sorted(starts) for end in sorted(ends) if start < end)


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


def named_by_one_word(
    guesses: Sequence[HeardText], candidates: Iterable[Candidate], filler: frozenset[str]
) -> tuple[Match, ...]:
    """The one name that holds a word that was said: "the vpn" for Remote Access VPN.

    For an answer to "which service is it", where the words are about some service. A word in
    two names means neither, and so do words from two names. The name is read back in full.
    """
    listed = tuple(candidates)
    meant: dict[str, Match] = {}
    for guess in guesses:
        spoken = words(guess.text)
        for at, word in enumerate(spoken):
            holders = [each for each in listed if word in words(each.name)]
            if word in filler or len(holders) != 1:
                continue
            if undecided(spoken, at, at + 1) or denied_from(spoken, at) is not None:
                return ()  # ruled out, or one side of a choice
            known = meant.get(holders[0].key)
            if known is None or guess.confidence > known.score:
                meant[holders[0].key] = Match(holders[0].key, holders[0].name, guess.confidence)
    return tuple(meant.values()) if len(meant) == 1 else ()


def says_only(
    guesses: Sequence[HeardText], used: Collection[str], nothing: Collection[str]
) -> bool:
    """Whether every guess holds some of the words used and, besides them, only words that
    say nothing: "um hello the vpn" says only "vpn"."""
    spoken = [set(words(guess.text)) for guess in guesses]
    return bool(spoken) and all(said & set(used) and said <= {*used, *nothing} for said in spoken)


def sharing_a_word(
    guesses: Sequence[HeardText], candidates: Iterable[Candidate], search: NameSearch
) -> tuple[Match, ...]:
    """The names with a word that is, or is close to, a word that was said, in the order of
    their keys.

    Looser than `rank`, which compares whole names: "juniper" names no workspace, and is still
    about one. So it shows that a reply is about some name, never which name was meant.
    """
    said = {part for guess in guesses for part in _parts(guess.text, search.filler_words)}
    matches = []
    for candidate in candidates:
        named = words(candidate.name)
        alike = max((_alike(part, word) for part in said for word in named), default=0.0)
        if alike >= search.minimum_similarity:
            matches.append(Match(candidate.key, candidate.name, alike))
    return tuple(sorted(matches, key=lambda match: match.key))


def _parts(text: str, filler: frozenset[str]) -> set[str]:
    """Each word that says something, and each two in a row as one: "lark spur" is one word."""
    spoken = [word for word in words(text) if word not in filler]
    return {*spoken, *(first + second for first, second in pairwise(spoken))}


def _alike(word: str, other: str) -> float:
    return SequenceMatcher(None, word, other, False).ratio()


def meant(
    guesses: Sequence[HeardText], matches: Sequence[Match], search: NameSearch, *, place: bool
) -> tuple[Match, ...]:
    """The matches without the names the caller ruled out. None at all if the choice is open."""
    minimum = search.minimum_similarity
    left, ranked = list(guesses), tuple(matches)
    while ranked:
        top = ranked[0]
        likeliest = max(left, key=lambda guess: similarity(guess.text, top.name) * guess.confidence)
        spoken = words(likeliest.text)
        start, end, alike = closest_span(spoken, top.name)
        if undecided(spoken, start, end):
            return ()
        if denied_from(spoken, start, place=place) is None:
            shared = alike < 1 and _only_shared_words(left, top, ranked[1:], search)
            unclear = shared or _another_in_full(spoken, start, end, ranked[1:], place)
            return () if unclear else ranked
        # Words that were ruled out must not count towards a name that sounds like them.
        left = [_without(guess, top.name, minimum, place) for guess in left]
        ranked = rank(left, [Candidate(m.key, m.name) for m in ranked[1:]], minimum)
    return ()


def _only_shared_words(
    guesses: Sequence[HeardText], top: Match, others: Sequence[Match], search: NameSearch
) -> bool:
    """Whether every guess has only words that several names share: "the Aster one"."""
    for guess in guesses:
        run, alike = closest_run(guess.text, top.name)
        said = set(run) - search.filler_words
        if alike >= search.minimum_similarity and not any(
            said <= set(words(top.name)) & set(words(other.name)) for other in others
        ):
            return False
    return True


def _another_in_full(
    spoken: Sequence[str], start: int, end: int, others: Sequence[Match], place: bool
) -> bool:
    for other in others:
        first, last, alike = closest_span(spoken, other.name)
        apart = last <= start or first >= end
        if apart and alike == 1 and denied_from(spoken, first, place=place) is None:
            return True
    return False


def _without(guess: HeardText, name: str, minimum: float, place: bool) -> HeardText:
    spoken = words(guess.text)
    start, end, alike = closest_span(spoken, name)
    if alike < minimum:
        return guess
    denied = denied_from(spoken, start, place=place)
    kept = (*spoken[: start if denied is None else denied], *spoken[end:])
    return guess.model_copy(update={"text": RedactedText(" ".join(kept))})
