"""What a model is asked about an answer no rule can read, and what code takes from it (VOI-36).

It gives one value: how many people, which of the listed services, or the caller's own words for
a person. It is only ever a proposal. Code checks it here, and the caller must agree to it when
it is read back.
"""

import re
from collections.abc import Iterator

from deskagent.contracts import Contract, HeardText, Slot
from deskagent.domain.conversation.details import in_doubt, own_request
from deskagent.domain.conversation.names import words
from deskagent.domain.conversation.numbers import pieces
from deskagent.domain.conversation.said import means_the_same_alone

UNCLEAR = "unclear"
# The details a model may give a value for.
ASKED_OF_A_MODEL = frozenset({Slot.SCOPE, Slot.SERVICE, Slot.PRINCIPAL})

_A_COUNT = re.compile(r"[1-9][0-9]{0,3}", re.ASCII)
# A no that starts the answer is about the question before it, not about the answer.
_OPENING_NO = re.compile(r"^(?:(?:um|uh|er|oh|well|sorry) )*(?:no|nope|nah) (?!wait\b)")
# These leave the answer as it is: "not just me", "not counting me", "or so". "Not just a trio"
# does not, because it is more than three.
_HARMLESS = re.compile(
    r"\b(?:not|isnt|wasnt) (?:just|only|counting|including) (?:me|my|mine|myself)\b"
    r"|\b(?:no one|nobody) else\b|\bor (?:so|something|whatever)\b"
    r"|^(?:(?:um|uh|er|oh|well|yes|yeah) )*sorry\b|\bsorry(?: (?:about|for|to)\b|$)"
)
_TAKEN_BACK = re.compile(
    r"\b(?:no|nope|nah|not|isnt|arent|wasnt|werent|never|neither|nor|or|except|wait|actually"
    r"|instead|rather|correction|sorry|oops|whoops|my mistake|(?:more|fewer|less) than"
    r"|perhaps|possibly|probably|presumably|(?:i|we) mean|(?:i|we) meant|make (?:that|it)"
    r"|(?:scratch|strike|forget) (?:that|it))\b"
)


class AnswerQuestion(Contract):
    asked: Slot
    question: str  # what the desk asked, as it said it
    said: tuple[tuple[HeardText, ...], ...]  # the guesses at each thing that was said
    services: tuple[str, ...] = ()  # to choose from, for a service only. Never names of people


class AnswerRead(Contract):
    value: str


def says_unclear(read: AnswerRead, asked: Slot) -> bool:
    """Whether the model found a head count the caller has not put a number on."""
    return asked is Slot.SCOPE and read.value.strip().casefold() == UNCLEAR


def settled(read: AnswerRead, question: AnswerQuestion, minimum: float = 0.5) -> str | None:
    """The value, if it passes the check for its detail and the caller did not take it back.

    `minimum` is how alike two guesses must be to be about the same words.
    """
    if any(_unsettled(guess.text) for guesses in question.said for guess in guesses):
        return None
    if question.asked is Slot.PRINCIPAL and any(_their_own(question)):
        return None  # theirs and somebody else's: the model does not choose
    value = read.value.strip()
    match question.asked:
        case Slot.SCOPE:
            return value if _A_COUNT.fullmatch(value) else None
        case Slot.SERVICE:
            listed = [name for name in question.services if name.casefold() == value.casefold()]
            return listed[0] if len(listed) == 1 else None
        case Slot.PRINCIPAL:
            return value if any(_said_whole(value, question, minimum)) else None
    return None


def _said_whole(value: str, question: AnswerQuestion, minimum: float) -> Iterator[bool]:
    """Whether the words were said, and are not cut out of a longer number."""
    if words(value):
        for guesses in question.said:
            yield means_the_same_alone(question.asked, value, guesses, minimum)


def _their_own(question: AnswerQuestion) -> Iterator[bool]:
    for guesses in question.said:
        for guess in guesses:
            yield own_request(guess.text) is not None


def _unsettled(text: str) -> bool:
    """Whether an answer corrects, denies or doubts itself."""
    said = _OPENING_NO.sub("", " ".join(pieces(text)))
    said = _HARMLESS.sub(" ", said)
    return in_doubt(said) or _TAKEN_BACK.search(said) is not None
