"""Checks everything the desk is about to say or write, for one call."""

import re
from collections.abc import Iterable, Sequence
from itertools import permutations

from deskagent.contracts import BlockReason, Slot
from deskagent.domain.conversation.spoken import twelve_hour
from deskagent.guardrails.numbers import made_of, number_groups, plain
from deskagent.ports import Blocked

_LETTERS_OR_DIGITS = re.compile(r"[^\W\d_]+|\d+")
_CLOCK_TIME = re.compile(r"\d\d:\d\d", re.ASCII)


def _numbers_in(values: Iterable[str]) -> frozenset[str]:
    return frozenset(group.joined for value in values for group in number_groups(value))


def _as_spoken(values: Iterable[str]) -> frozenset[str]:
    """Also a time as people say it: 16:30 is "4:30 pm"."""
    written = tuple(values)
    times = [twelve_hour(value) for value in written if _CLOCK_TIME.fullmatch(value)]
    return _numbers_in((*written, *times))


class OutgoingText:
    """Knows where each allowed number came from. Its repr shows none of them."""

    def __init__(self) -> None:
        self._records: frozenset[str] = frozenset()
        self._facts: frozenset[str] = frozenset()
        self._read_backs: dict[Slot, frozenset[str]] = {}
        self._suspect_numbers: set[str] = set()
        self._suspect_words: set[str] = set()

    def learn_records(self, *values: str) -> None:
        """Values from records the service returned on this call."""
        self._records |= _numbers_in(values)

    def set_facts(self, *values: str) -> None:
        """Every confirmed fact. Replaces the last set, so a corrected value is forgotten."""
        self._facts = _as_spoken(values)

    def allow_read_back(self, slot: Slot, value: str) -> None:
        """A heard value that matched a record. Good only for reading back that detail."""
        self._read_backs[slot] = _as_spoken([value])

    def suspect(self, *, numbers: Iterable[str] = (), words: Iterable[str] = ()) -> None:
        self._suspect_numbers |= {number for number in numbers if number}
        self._suspect_words |= {word for word in words if word}

    def check(
        self, parts: Sequence[str], *, template: str = "", read_back: Slot | None = None
    ) -> None:
        """Pass every field that goes out together, not only the text.

        The template is the fixed wording the text was built from, before anything was filled
        in. Only the gateway's own approved templates belong there.
        """
        self.refuse_secrets(parts)
        known = self._records | self._facts | _numbers_in([template])
        if read_back is not None:
            known |= self._read_backs.get(read_back, frozenset())
        for part in parts:
            for group in number_groups(part):
                if not group.ordinary_word and not made_of(group.parts, known):
                    raise Blocked(BlockReason.UNKNOWN_NUMBER)

    def refuse_secrets(self, parts: Sequence[str]) -> None:
        """The half of check that needs no known numbers."""
        # The service joins the fields in its own order, so every pair is tried both ways.
        joined = [" ".join(parts), *(" ".join(pair) for pair in permutations(parts, 2))]
        if any(self._holds_a_suspect(text) for text in joined):
            raise Blocked(BlockReason.SUSPECTED_SECRET)

    def _holds_a_suspect(self, text: str) -> bool:
        runs = [group.joined for group in number_groups(text)]
        if any(number in run for number in self._suspect_numbers for run in runs):
            return True
        pieces = _LETTERS_OR_DIGITS.findall(plain(text))
        return any(_spells(pieces, word) for word in self._suspect_words)


def _spells(pieces: list[str], word: str) -> bool:
    """Whether neighbouring pieces join up to the word, as in "B-l-u-e harbor"."""
    for start in range(len(pieces)):
        rest = word
        for piece in pieces[start:]:
            if not rest.startswith(piece):
                break
            rest = rest[len(piece) :]
            if not rest:
                return True
    return False
