"""Holds the model to the caller's own words, and spots what a reply still says."""

from collections.abc import Collection, Mapping, Sequence
from datetime import date
from types import MappingProxyType

from deskagent.contracts import AccessLevel, HeardText, RedactedText, Slot
from deskagent.domain.conversation.details import (
    affected_count,
    count_denied,
    doubts_the_answer,
    in_doubt,
    one_time_today,
    own_request,
)
from deskagent.domain.conversation.names import closest_span, words
from deskagent.domain.conversation.numbers import MISSING_DIGIT, NUMBER_WORDS, pieces, written_out
from deskagent.domain.conversation.wording import denied_from, undecided

# Words that belong to an answer about one detail. About any other detail they are news.
_PLACED = frozenset({"working", "office", "site", "floor"})
_COUNTED = NUMBER_WORDS | {
    *("people", "person", "others", "other", "else", "nobody", "noone", "everyone", "everybody"),
    *("anyone", "around", "beside", "next", "fine", "affected", "counting", "total", "both"),
    *("laptop", "computer", "pc", "machine", "phone", "screen"),
}
_ANSWER_WORDS: Mapping[Slot, frozenset[str]] = MappingProxyType(
    {
        Slot.EMPLOYEE_ID: NUMBER_WORDS | {"e", "employee", "number"},
        Slot.PRINCIPAL: NUMBER_WORDS | {"e", "employee", "number", "ticket", "request"},
        Slot.TICKET_REF: NUMBER_WORDS | {"it", "ticket", "number"},
        Slot.SCOPE: _COUNTED,
        Slot.LOCATION: _PLACED,
        Slot.DEADLINE: NUMBER_WORDS
        | {"am", "pm", "m", "p", "a", "noon", "midday", "half", "quarter", "past", "minutes"}
        | {"deadline", "rush", "hurry", "urgent", "this"}
        | {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"},
        Slot.WORKED_BEFORE: frozenset(
            {"worked", "working", "fine", "used", "before", "yesterday", "never", "new", "first"}
            | {"time", "ever", "havent", "didnt", "hasnt", "hadnt", "wasnt"}
        ),
        Slot.ACCESS_LEVEL: frozenset(
            word for level in AccessLevel for word in pieces(level.value.replace("-", " "))
        ),
    }
)
# "Doesn't open" is not "open". For a name, "I can't open Larkspur Glen" still names it.
_DESCRIBED = frozenset({Slot.SYMPTOM, Slot.WORKED_BEFORE, Slot.SCOPE})
_NEGATIVE = frozenset(
    {"not", "never", "isnt", "wasnt", "arent", "hasnt", "havent", "hadnt", "didnt", "doesnt"}
    | {"dont", "cant", "cannot", "wont"}
)
# "No sound" has none, but "no, it freezes" answers something else first.
_STARTS_AGAIN = frozenset(
    {"it", "its", "the", "my", "i", "im", "ive", "they", "that", "thats", "this", "we", "there"}
    | {"theres", "just"}
)
_WITHHELD = "withheld"  # the caller screen's marker, as `words` reads it
_REFERENCES = frozenset({Slot.EMPLOYEE_ID, Slot.PRINCIPAL, Slot.TICKET_REF})
_NUMERIC = frozenset({Slot.EMPLOYEE_ID, Slot.PRINCIPAL, Slot.TICKET_REF, Slot.SCOPE, Slot.DEADLINE})


def was_said(phrase: str, guesses: Sequence[HeardText]) -> bool:
    """Whether these words, in this order, are in one of the guesses."""
    wanted = words(phrase)
    return bool(wanted) and any(
        _position(wanted, words(guess.text)) is not None for guess in guesses
    )


def was_stated(phrase: str, guesses: Sequence[HeardText]) -> bool:
    """Whether a statement is the caller's own words, for a need a model told apart.

    The caller screen takes words out and leaves a marker. A model copies around the marker, so
    its statement is what was said with those words missing, and nothing else may be missing.
    """
    wanted = tuple(word for word in words(phrase) if word != _WITHHELD)
    return bool(wanted) and any(
        _position(wanted, tuple(word for word in words(guess.text) if word != _WITHHELD))
        is not None
        for guess in guesses
    )


def said_after(phrase: str, text: str) -> str | None:
    """The words of a text that follow a phrase said in it. None when none do."""
    wanted, spoken = words(phrase), words(text)
    at = _position(wanted, spoken) if wanted else None
    rest = spoken[at + len(wanted) :] if at is not None else ()
    return " ".join(rest) or None


def _position(wanted: tuple[str, ...], spoken: tuple[str, ...]) -> int | None:
    starts = range(len(spoken) - len(wanted) + 1)
    return next((at for at in starts if spoken[at : at + len(wanted)] == wanted), None)


def means_the_same_alone(
    slot: Slot,
    phrase: str,
    guesses: Sequence[HeardText],
    minimum: float,
    today: date | None = None,
) -> bool:
    """Whether the words around a phrase leave its meaning as it is.

    The model may copy "three pm" out of "some time after three pm", or copy from a guess that
    lacks the "not" a likelier one has.
    """
    wanted = words(phrase)
    holder = next((g for g in guesses if _position(wanted, words(g.text)) is not None), None)
    if holder is None:
        return False
    for guess in guesses:
        spoken = words(guess.text)
        start, end, alike = closest_span(spoken, phrase)
        likelier = guess.confidence >= holder.confidence and alike >= minimum
        if guess is not holder and likelier and _ruled_out(slot, spoken, start, end, today):
            return False
    spoken = words(holder.text)
    start = _position(wanted, spoken) or 0
    end = start + len(wanted)
    if _ruled_out(slot, spoken, start, end, today):
        return False
    if slot is Slot.PRINCIPAL and own_request(phrase) and not own_request(holder.text):
        return False
    if slot is Slot.SCOPE:
        return _same_count(spoken, start, end)
    return slot not in _REFERENCES or not _cut_short(spoken, start, end)


def _ruled_out(
    slot: Slot, spoken: tuple[str, ...], start: int, end: int, today: date | None
) -> bool:
    """Whether the caller denied the words, left them open, or gave no exact time."""
    before = spoken[start - 1] if start else ""
    if denied_from(spoken, start, place=slot is Slot.LOCATION) is not None or (
        slot in _DESCRIBED and before in _NEGATIVE
    ):
        return True
    if slot in {Slot.SCOPE, Slot.WORKED_BEFORE} and in_doubt(" ".join(spoken[:start])):
        return True
    if slot is Slot.WORKED_BEFORE and doubts_the_answer(" ".join(spoken[start:])):
        return True  # "no" out of "no idea"
    if slot is Slot.SCOPE and count_denied(f"{written_out(' '.join(spoken[:start]))} "):
        return True
    if slot is Slot.SYMPTOM:
        return before in {"no", "without"} and spoken[start] not in _STARTS_AGAIN
    if slot is Slot.DEADLINE and not one_time_today(
        " ".join((*spoken[:start], "")), " ".join(("", *spoken[end:])), today
    ):
        return True
    return undecided(spoken, start, end)


def _same_count(spoken: tuple[str, ...], start: int, end: int) -> bool:
    """ "Three" out of "me and three others" is not three people."""
    phrase = spoken[start:end]
    around = affected_count(" ".join(spoken[max(0, start - 2) : end + 2]))
    if around is None:
        return not all(_is_number(word) for word in phrase)
    return around == affected_count(" ".join(phrase))


def _cut_short(spoken: tuple[str, ...], start: int, end: int) -> bool:
    """Whether the phrase is only part of a longer number, or a digit beside it is missing."""
    if MISSING_DIGIT & {*spoken[max(0, start - 1) : start], *spoken[end : end + 1]}:
        return True
    before = start > 0 and _is_number(spoken[start - 1]) and _is_number(spoken[start])
    after = end < len(spoken) and _is_number(spoken[end]) and _is_number(spoken[end - 1])
    return before or after


def _is_number(word: str) -> bool:
    return word.isdecimal() or word in NUMBER_WORDS - {"oh"}


def aligned(phrase: str, guesses: Sequence[HeardText], minimum: float) -> tuple[HeardText, ...]:
    """What each guess has in the place of the phrase, so a later guess can still be right."""
    places = [(guess, *_place(phrase, words(guess.text))) for guess in guesses]
    return tuple(
        HeardText(text=RedactedText(" ".join(run)), confidence=guess.confidence)
        for guess, run, alike in places
        if alike >= minimum
    )


def _place(phrase: str, spoken: tuple[str, ...]) -> tuple[tuple[str, ...], float]:
    """If only the first or last words of the phrase match, the rest was heard otherwise."""
    wanted = words(phrase)
    start, end, alike = closest_span(spoken, phrase)
    run, missing = spoken[start:end], len(wanted) - (end - start)
    if missing > 0 and run == wanted[: len(run)]:
        end += missing
    elif missing > 0 and run == wanted[-len(run) :]:
        start = max(0, start - missing)
    return spoken[start:end], alike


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
