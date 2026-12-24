"""Holds the model to the caller's own words, and spots what a reply still says."""

from collections.abc import Collection, Mapping, Sequence

from deskagent.contracts import AccessLevel, HeardText, RedactedText, Slot
from deskagent.domain.conversation.details import affected_count
from deskagent.domain.conversation.names import closest_run, words
from deskagent.domain.conversation.numbers import NUMBER_WORDS, pieces
from deskagent.domain.conversation.wording import denied_from, undecided

# Words that belong to an answer about one detail. About any other detail they are news.
_PLACED = frozenset({"working", "office", "site", "floor"})
_COUNTED = NUMBER_WORDS | {
    *("people", "person", "others", "other", "else", "nobody", "noone", "everyone", "everybody"),
    *("anyone", "around", "beside", "next", "fine", "affected", "counting", "total", "both"),
    *("laptop", "computer", "pc", "machine", "phone", "screen"),
}
_ANSWER_WORDS: Mapping[Slot, frozenset[str]] = {
    Slot.EMPLOYEE_ID: NUMBER_WORDS | {"e", "employee", "number"},
    Slot.PRINCIPAL: NUMBER_WORDS | {"e", "employee", "number", "ticket", "request"},
    Slot.TICKET_REF: NUMBER_WORDS | {"it", "ticket", "number"},
    Slot.SCOPE: _COUNTED,
    Slot.LOCATION: _PLACED,
    Slot.DEADLINE: NUMBER_WORDS
    | {"am", "pm", "m", "p", "a", "noon", "midday", "half", "quarter", "past", "minutes"}
    | {"deadline", "rush", "hurry", "urgent"},
    Slot.WORKED_BEFORE: frozenset(
        {"worked", "working", "fine", "used", "before", "yesterday", "never", "new", "first"}
        | {"time", "ever", "havent", "didnt", "hasnt", "hadnt", "wasnt"}
    ),
    Slot.ACCESS_LEVEL: frozenset(
        word for level in AccessLevel for word in pieces(level.value.replace("-", " "))
    ),
}
# "Doesn't open" is not "open". For a name, "I can't open Larkspur Glen" still names it.
_DESCRIBED = frozenset({Slot.SYMPTOM, Slot.WORKED_BEFORE, Slot.SCOPE})
_NEGATIVE = frozenset(
    {"not", "never", "isnt", "wasnt", "arent", "hasnt", "havent", "hadnt", "didnt", "doesnt"}
    | {"dont", "cant", "cannot", "wont"}
)
_NOT_ONE_TIME = frozenset({"after", "between", "and", "past", "to"})
_REFERENCES = frozenset({Slot.EMPLOYEE_ID, Slot.PRINCIPAL, Slot.TICKET_REF})
_NUMERIC = frozenset({Slot.EMPLOYEE_ID, Slot.PRINCIPAL, Slot.TICKET_REF, Slot.SCOPE, Slot.DEADLINE})


def was_said(phrase: str, guesses: Sequence[HeardText]) -> bool:
    """Whether these words, in this order, are in one of the guesses."""
    wanted = words(phrase)
    return bool(wanted) and any(
        _position(wanted, words(guess.text)) is not None for guess in guesses
    )


def _position(wanted: tuple[str, ...], spoken: tuple[str, ...]) -> int | None:
    starts = range(len(spoken) - len(wanted) + 1)
    return next((at for at in starts if spoken[at : at + len(wanted)] == wanted), None)


def means_the_same_alone(slot: Slot, phrase: str, guesses: Sequence[HeardText]) -> bool:
    """Whether the words around a phrase leave its meaning as it is.

    The model may copy "three pm" out of "some time after three pm".
    """
    wanted = words(phrase)
    for guess in guesses:
        spoken = words(guess.text)
        start = _position(wanted, spoken)
        if start is not None:
            return _unchanged(slot, spoken, start, start + len(wanted))
    return False


def _unchanged(slot: Slot, spoken: tuple[str, ...], start: int, end: int) -> bool:
    before = spoken[start - 1] if start else ""
    if denied_from(spoken, start) is not None or (slot in _DESCRIBED and before in _NEGATIVE):
        return False
    if slot is not Slot.SYMPTOM and undecided(spoken, start, end):
        return False
    if slot is Slot.DEADLINE:
        return before not in _NOT_ONE_TIME
    if slot is Slot.SCOPE:
        return _same_count(spoken, start, end)
    return slot not in _REFERENCES or not _cut_short(spoken, start, end)


def _same_count(spoken: tuple[str, ...], start: int, end: int) -> bool:
    """ "Three" out of "me and three others" is not three people."""
    phrase = spoken[start:end]
    around = affected_count(" ".join(spoken[max(0, start - 2) : end + 2]))
    if around is None:
        return not all(_is_number(word) for word in phrase)
    return around == affected_count(" ".join(phrase))


def _cut_short(spoken: tuple[str, ...], start: int, end: int) -> bool:
    """Whether the phrase is only part of a longer number."""
    before = start > 0 and _is_number(spoken[start - 1]) and _is_number(spoken[start])
    after = end < len(spoken) and _is_number(spoken[end]) and _is_number(spoken[end - 1])
    return before or after


def _is_number(word: str) -> bool:
    return word.isdecimal() or word in NUMBER_WORDS - {"oh"}


def aligned(phrase: str, guesses: Sequence[HeardText], minimum: float) -> tuple[HeardText, ...]:
    """What each guess has in the place of the phrase, so a later guess can still be right."""
    fits = [(guess, *closest_run(guess.text, phrase)) for guess in guesses]
    return tuple(
        HeardText(text=RedactedText(" ".join(run)), confidence=guess.confidence)
        for guess, run, alike in fits
        if alike >= minimum
    )


def leftover(
    slot: Slot, text: str, used: Collection[str], filler: Collection[str]
) -> tuple[str, ...]:
    """The words that are neither the answer nor filler, so may be another detail."""
    known = {*used, *filler, *_ANSWER_WORDS.get(slot, ())}
    return tuple(
        piece
        for piece in pieces(text)
        if piece not in known and not (slot in _NUMERIC and piece.isdecimal())
    )
