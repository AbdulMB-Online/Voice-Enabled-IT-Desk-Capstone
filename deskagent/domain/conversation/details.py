"""Counts, times, access levels and yes or no, from a caller's words.

Each returns None when the words could mean more than one thing. The caller is then asked
again, or the model reads the reply.
"""

import re

from deskagent.contracts import AccessLevel
from deskagent.domain.conversation.names import similarity
from deskagent.domain.conversation.numbers import pieces, whole_numbers, with_figures

_NOT_ONLY = r"(?<!not )(?<!isnt )"
_OWN_DEVICE = r"my (?:laptop|computer|pc|machine|phone|screen)"
_ALONE = re.compile(
    rf"{_NOT_ONLY}\b(?:just|only) (?:me|myself|{_OWN_DEVICE})\b|\bme only\b"
    r"|\b(?:nobody|noone|no one) else\b"
)
_ONE_AS_A_WORD = re.compile(r"\bone of (?:them|us)\b|\bno one\b")
_OTHERS = re.compile(
    r"\d+ (?:others?|more|colleagues?|coworkers?)\b"
    r"|\d+ (?:people )?(?:beside|next to|near|behind|around|with) me\b"
)
_OF_US = re.compile(r"(?<! or )(?<! to )\b(\d+) of us\b")  # not "two or three of us"
_CALLER = re.compile(r"\b(?:me|myself|i|im)\b")

# Minutes are two digits, so "one two pm" is not read as two minutes past one.
_TIME = re.compile(r"(?<!\d )\b(\d{1,2})(?: (0 \d|[0-5]\d))? (am|pm|a m|p m)\b")
_NOON = re.compile(r"\b(?:noon|midday)\b")
_NO_DEADLINE = re.compile(r"\bno (?:deadline|rush|hurry)\b|\bnot urgent\b")

_YES = frozenset({"yes", "yeah", "yep", "yup"})
_NO = frozenset({"no", "nope", "nah"})


def affected_count(text: str) -> int | None:
    """How many people are affected, counting the caller."""
    said = " ".join(pieces(text))
    alone = _ALONE.search(said) is not None
    figures = with_figures(_ONE_AS_A_WORD.sub("", said))
    if figures is None:
        return None
    numbers = whole_numbers(figures)
    if not numbers:
        return 1 if alone else None
    everyone = _OF_US.findall(figures)
    if len(everyone) == 1 and not alone and int(everyone[0]) > 0:
        return int(everyone[0])  # the whole group, whatever other numbers were said
    if len(numbers) > 1 or numbers[0] == 0 or alone:
        return None
    if not _OTHERS.search(figures):
        return numbers[0]
    return numbers[0] + 1 if _CALLER.search(figures) else None


def clock_time(text: str) -> str | None:
    """HH:MM. A time without morning or afternoon is unclear."""
    figures = with_figures(text)
    if figures is None:
        return None
    times = [_as_24_hour(*found) for found in _TIME.findall(figures)]
    times += ["12:00" for _ in _NOON.findall(figures)]
    return times[0] if len(times) == 1 else None


def _as_24_hour(hour: str, minutes: str, half: str) -> str | None:
    if not 1 <= int(hour) <= 12:
        return None
    afternoon = 12 if half.startswith("p") else 0
    return f"{int(hour) % 12 + afternoon:02}:{minutes.replace(' ', '') or '00'}"


def says_no_deadline(text: str) -> bool:
    return _NO_DEADLINE.search(" ".join(pieces(text))) is not None


def access_level(text: str, minimum: float) -> AccessLevel | None:
    if "not" in pieces(text):
        return None
    named = [level for level in AccessLevel if similarity(text, level.value) >= minimum]
    return named[0] if len(named) == 1 else None


def yes_or_no(text: str) -> bool | None:
    said = set(pieces(text))
    yes, no = bool(said & _YES), bool(said & _NO)
    return yes if yes != no else None
