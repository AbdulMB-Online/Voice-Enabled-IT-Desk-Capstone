"""Whether the words around an answer change it: "not Larkspur Glen", "this one or that one"."""

from collections.abc import Sequence
from types import MappingProxyType

# Words that may stand between "not" or "or" and what it applies to. "Its" may not: in
# "it's not, it's Larkspur Glen" it starts the answer.
_BETWEEN = frozenset({"the", "a", "for", "by", "my", "called", "ticket", "number", "e"})
# Only for a place: "I'm not in the Larkspur Glen workspace" is about missing access to it.
_PLACING = frozenset({"in", "on", "at"})
_NOT = frozenset({"not", "isnt", "wasnt", "arent"})
_DO_NOT = frozenset({"dont", "didnt", "doesnt"})
_WISH = frozenset({"need", "want", "mean", "meant"})
_IN_PLACE_OF = MappingProxyType({"of": "instead", "than": "rather"})
_NO_CHOICE = frozenset({"something", "so", "whatever", "anything", "what", "not"})  # "or so"


def without_apostrophes(text: str) -> str:
    return text.replace("'", "").replace("\u2019", "")


def denied_from(spoken: Sequence[str], start: int, *, place: bool = False) -> int | None:
    """Where the denial of the words at `start` begins, if the caller ruled them out.

    "I don't have it" and "I can't open it" are not denials: that is what the caller is missing.
    """
    at = _before(spoken, start, _BETWEEN | _PLACING if place else _BETWEEN)
    if at < 0:
        return None
    if spoken[at] in _NOT:
        return at
    earlier = spoken[at - 1] if at else ""
    if spoken[at] in _WISH and earlier in _DO_NOT | {"not"}:
        return at - 1
    return at - 1 if earlier and _IN_PLACE_OF.get(spoken[at]) == earlier else None


def undecided(spoken: Sequence[str], start: int, end: int) -> bool:
    """Whether the words are one side of an "or"."""
    at = _before(spoken, start, _BETWEEN | _PLACING)
    after = list(spoken[end : end + 2])
    follows = len(after) == 2 and after[0] == "or" and after[1] not in _NO_CHOICE
    return follows or (at >= 0 and spoken[at] == "or")


def _before(spoken: Sequence[str], start: int, between: frozenset[str]) -> int:
    """The nearest earlier word that means something, or -1."""
    at = start - 1
    while at >= 0 and spoken[at] in between:
        at -= 1
    return at
