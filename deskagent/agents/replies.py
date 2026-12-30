"""What one reply says, before anything is read from it."""

from deskagent.contracts import (
    CallFacts,
    GoalEnd,
    HangupEvent,
    HeardEvent,
    HeardKeypad,
    HeardReply,
    HeardSpeech,
    HeardText,
    RedactedText,
    Slot,
)
from deskagent.domain.conversation.consent import About, Consent, consent
from deskagent.domain.conversation.filling import revised
from deskagent.domain.conversation.numbers import mentions_number, pieces


def consent_in(reply: HeardReply, about: About, question: str, *, numbers: bool = False) -> Consent:
    """A yes said over the question is not one: the caller had not heard all of it.

    A yes may say words of the question again, but not numbers: "yes, five thirty" to "four
    thirty" is a correction. Allow `numbers` only when the reply was read as the same value.
    """
    speech = [event for event in reply.events if isinstance(event, HeardSpeech)]
    words = {word for word in pieces(question) if not mentions_number(word)}
    if numbers:
        said = {word for e in speech for guess in e.nbest for word in pieces(guess.text)}
        words |= {word for word in said if mentions_number(word)}
    answer = consent([event.nbest for event in speech], about, frozenset(words))
    return Consent.UNCLEAR if answer is Consent.YES and not heard_it_all(reply) else answer


def heard_it_all(reply: HeardReply) -> bool:
    """Whether all they did was speak, after the question had ended."""
    speech = [event for event in reply.events if isinstance(event, HeardSpeech)]
    return len(speech) == len(reply.events) and not any(e.barge_in for e in speech)


def digits_in(reply: HeardReply, slot: Slot) -> RedactedText | None:
    """What was keyed in for this number, if the keypad was used."""
    keyed = [e for e in reply.events if isinstance(e, HeardKeypad) and e.slot is slot]
    return keyed[-1].digits if keyed else None


def gone(reply: HeardReply) -> GoalEnd | None:
    """How the call ends if the caller hung up or said nothing at all."""
    if any(isinstance(event, HangupEvent) for event in reply.events):
        return GoalEnd.HUNG_UP
    return None if any(_says_something(event) for event in reply.events) else GoalEnd.SILENT


def _says_something(event: HeardEvent) -> bool:
    if isinstance(event, HeardSpeech):
        return any(guess.text.strip() for guess in event.nbest)
    return isinstance(event, HeardKeypad)


def as_one_change(before: CallFacts, after: CallFacts) -> CallFacts:
    """A goal takes several turns, and its facts change once or, in the end, not at all."""
    return revised(before, after.model_copy(update={"revision": before.revision}))


def interrupted(reply: HeardReply) -> bool:
    return any(isinstance(event, HeardSpeech) and event.barge_in for event in reply.events)


def guesses_in(reply: HeardReply) -> list[tuple[HeardText, ...]]:
    """What the recognizer made of each thing that was said."""
    return [event.nbest for event in reply.events if isinstance(event, HeardSpeech)]


def words_in(reply: HeardReply) -> frozenset[str]:
    """The words of the likeliest guess at each thing that was said."""
    speech = [event.nbest for event in reply.events if isinstance(event, HeardSpeech)]
    likeliest = [max(guesses, key=lambda guess: guess.confidence).text for guesses in speech]
    return frozenset(word for text in likeliest for word in pieces(text))
