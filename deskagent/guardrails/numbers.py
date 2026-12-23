"""Finds the numbers in a text, however they are written.

It joins digits across any punctuation, where the mock service joins them across spaces,
hyphens, commas and full stops only. So it finds everything the service would.
"""

import re
import unicodedata
from dataclasses import dataclass

DIGIT_WORDS = {
    "zero": "0",
    "oh": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
}
# Not turned into digits, but still numbers that need a source.
LARGER_WORDS = frozenset(
    [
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
        "twenty",
        "thirty",
        "forty",
        "fifty",
        "sixty",
        "seventy",
        "eighty",
        "ninety",
        "hundred",
        "thousand",
        "million",
        "dozen",
    ]
)
# On their own these are ordinary words: "one moment", "oh, I see".
ORDINARY_ALONE = frozenset({"one", "oh"})
_PIECES = re.compile(r"[a-z]+|\d+|.", re.DOTALL)


@dataclass(frozen=True)
class NumberGroup:
    """Numbers with only punctuation or spaces between them, such as 28-69-51."""

    parts: tuple[str, ...]
    ordinary_word: bool = False

    @property
    def joined(self) -> str:
        return "".join(self.parts)


def plain(text: str) -> str:
    """Lower case, with full-width and other look-alike characters made ordinary."""
    return unicodedata.normalize("NFKC", text).lower()


def number_groups(text: str) -> list[NumberGroup]:
    groups: list[NumberGroup] = []
    written: list[str] = []

    def close() -> None:
        if written:
            parts = tuple(DIGIT_WORDS.get(piece, piece) for piece in written)
            alone = len(written) == 1 and written[0] in ORDINARY_ALONE
            groups.append(NumberGroup(parts, alone))
            written.clear()

    for piece in _PIECES.findall(plain(text)):
        if piece.isdecimal():
            written.append("".join(str(int(digit)) for digit in piece))
        elif piece in DIGIT_WORDS or piece in LARGER_WORDS:
            written.append(piece)
        elif piece.isalpha():
            close()
    close()
    return groups


def made_of(parts: tuple[str, ...], known: frozenset[str]) -> bool:
    """Whether the parts, joined up in order, are one or more known numbers."""
    reachable = {0}
    for end in range(1, len(parts) + 1):
        if any(start in reachable and "".join(parts[start:end]) in known for start in range(end)):
            reachable.add(end)
    return len(parts) in reachable
