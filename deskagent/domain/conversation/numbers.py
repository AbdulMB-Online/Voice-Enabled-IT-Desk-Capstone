"""Numbers as callers say them. Anything unclear is None, so it is asked again, never guessed."""

import re
from types import MappingProxyType

from deskagent.domain.conversation.wording import denied_from, undecided, without_apostrophes

_ONES = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_TEENS = (
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_DIGIT = MappingProxyType({word: str(value) for value, word in enumerate(_ONES)} | {"oh": "0"})
_VALUE = MappingProxyType(
    {word: value for value, word in enumerate(_ONES + _TEENS)}
    | {word: 10 * value for value, word in enumerate(_TENS, start=2)}
    | {"oh": 0}
)
_REPEAT = MappingProxyType({"double": 2, "triple": 3})
_TOO_LARGE = frozenset({"hundred", "thousand", "million", "dozen"})
_NOT_A_DIGIT = frozenset(_TEENS + _TENS) | _TOO_LARGE
# "five one something", or a part the secret filter took out
MISSING_DIGIT = frozenset({"something", "somethings", "whatever", "withheld"})
NUMBER_WORDS = frozenset(_VALUE) | frozenset(_REPEAT) | _TOO_LARGE
_ORDINARY_ALONE = frozenset({"one", "oh"})  # "that one", "oh, I see"
# "Oh, four four seven one": an "oh" after nothing but these is not a zero.
_OPENERS = frozenset(
    {"oh", "ah", "um", "uh", "er", "well", "yes", "yeah", "no", "ok", "okay", "sorry"}
)
_ONE_NOT_A_DIGIT = re.compile(
    r"\b(?:this|that|which) one\b|\bone (?:more|last|second|sec|moment|minute)\b"
)
_LONGEST_SPOKEN_ONCE = 7  # "2310 2310" is one number said twice
_ORDINARY_ONE = re.compile(r"\b(?:this|that|which|no) one\b")


def pieces(text: str) -> list[str]:
    """Words and numbers, with apostrophes dropped and "E79510" split into its two parts."""
    return re.findall(r"[a-z]+|[0-9]+", without_apostrophes(text.lower()))


def digits_said(text: str) -> str | None:
    """The one number spelled out digit by digit. Two numbers, or part of one, is unclear.

    A number the caller ruled out, as in "not one two", does not count.
    """
    said = pieces(_ONE_NOT_A_DIGIT.sub(" that ", " ".join(pieces(text))))
    while "oh" in said and set(said[: said.index("oh")]) <= _OPENERS:
        said.remove("oh")
    if (_NOT_A_DIGIT | MISSING_DIGIT) & set(said):
        return None
    runs: list[str] = [""]
    ordinary: list[bool] = [False]
    ruled_out: list[bool] = [False]
    repeat = 1
    for position, piece in enumerate(said):
        digits = piece if piece.isdecimal() else _DIGIT.get(piece)
        if digits is None and repeat > 1:
            return None  # "double" with nothing to repeat
        if piece in _REPEAT:
            repeat = _REPEAT[piece]
        elif digits is None:
            runs.append("")
            ordinary.append(False)
            ruled_out.append(False)
        else:
            if not runs[-1]:
                ruled_out[-1] = denied_from(said, position) is not None
            ordinary[-1] = not runs[-1] and piece in _ORDINARY_ALONE
            runs[-1] += digits[0] * (repeat - 1) + digits
            repeat = 1
    numbers = [
        run
        for run, alone, denied in zip(runs, ordinary, ruled_out, strict=True)
        if run and not alone and not denied
    ]
    if len(numbers) != 1 or repeat > 1:
        return None
    number, half = numbers[0], len(numbers[0]) // 2
    said_twice = len(number) > _LONGEST_SPOKEN_ONCE and number[:half] == number[half:]
    return number[:half] if said_twice else number


def ticket_words(text: str) -> str | None:
    """The words "it four seven one two": a ticket number, as a recognizer writes its "IT".

    Fewer than two figures is ordinary speech, such as "it one". Two such numbers are unclear.
    """
    said = pieces(text)
    found = set()
    for at, piece in enumerate(said):
        end = at + 1
        while end < len(said) and (
            said[end].isdecimal() or said[end] in _DIGIT or said[end] in _REPEAT
        ):
            end += 1
        if piece == "it" and end > at + 1:
            found.add(" ".join(said[at:end]))
    longer = [words for words in found if len(digits_said(words) or "") > 1]
    return longer[0] if len(longer) == 1 else None


def rules_out_number(text: str) -> bool:
    """Whether the caller said it is not a number, or that it is one of two."""
    said = pieces(text)
    return any(
        (piece.isdecimal() or piece in _DIGIT)
        and (denied_from(said, at) is not None or undecided(said, at, at + 1))
        for at, piece in enumerate(said)
    )


def mentions_number(text: str) -> bool:
    said = pieces(_ORDINARY_ONE.sub("", " ".join(pieces(text))))
    return any(piece.isdecimal() or piece in NUMBER_WORDS - {"oh"} for piece in said)


def with_figures(text: str) -> str | None:
    """The text with number words written as figures. None if one is too large to read."""
    return None if _TOO_LARGE & set(pieces(text)) else written_out(text)


def written_out(text: str) -> str:
    """The same, with a number that is too large left as words."""
    written: list[str] = []
    tens_open = False
    for piece in pieces(text):
        if piece == "oh" and not (written and written[-1].isdecimal()):
            continue  # said in surprise, not as a zero
        value = _VALUE.get(piece)
        if value is not None and 0 < value < 10 and tens_open:
            written[-1] = str(int(written[-1]) + value)
        else:
            written.append(piece if value is None else str(value))
        tens_open = piece in _TENS
    return " ".join(written)


def whole_numbers(text: str) -> tuple[int, ...] | None:
    figures = with_figures(text)
    if figures is None:
        return None
    return tuple(int(piece) for piece in figures.split() if piece.isdecimal())
