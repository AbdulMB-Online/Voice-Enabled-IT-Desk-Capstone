"""Holds the model to the caller's own words, and spots what a reply still says."""

from collections.abc import Collection, Mapping, Sequence

from deskagent.contracts import AccessLevel, HeardText, RedactedText, Slot
from deskagent.domain.conversation.names import closest_run, words
from deskagent.domain.conversation.numbers import NUMBER_WORDS, pieces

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
_NUMERIC = frozenset({Slot.EMPLOYEE_ID, Slot.PRINCIPAL, Slot.TICKET_REF, Slot.SCOPE, Slot.DEADLINE})


def was_said(phrase: str, guesses: Sequence[HeardText]) -> bool:
    """Whether these words, in this order, are in one of the guesses."""
    wanted = words(phrase)
    return bool(wanted) and any(_position(wanted, words(guess.text)) for guess in guesses)


def _position(wanted: tuple[str, ...], spoken: tuple[str, ...]) -> bool:
    return any(
        spoken[start : start + len(wanted)] == wanted
        for start in range(len(spoken) - len(wanted) + 1)
    )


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
