"""What a live reply says, by the same rules as everywhere else. The words go no further."""

from collections.abc import Iterable

from deskagent.contracts import CallerEvent, HeardText, RedactedText, SpeechEvent
from deskagent.domain.conversation.consent import About, Consent, consent
from deskagent.domain.conversation.numbers import pieces


def interrupted(events: Iterable[CallerEvent]) -> bool:
    return any(isinstance(event, SpeechEvent) and event.barge_in for event in events)


def is_a_yes(events: Iterable[CallerEvent], question: str = "") -> bool:
    """A yes may say words of the question again."""
    events = tuple(events)
    speech = _speech(events)
    if len(speech) != len(events) or interrupted(events):
        return False
    # Raw words in the type of screened ones, which `consent` takes. Only its verdict leaves here.
    said = [
        [HeardText(text=RedactedText(text), confidence=confidence) for text, confidence in guesses]
        for guesses in speech
    ]
    return consent(said, About.WRITE, frozenset(pieces(question))) is Consent.YES


def says_only(events: Iterable[CallerEvent], words: frozenset[str]) -> bool:
    """Whether they spoke, and said nothing beside these words."""
    events = tuple(events)
    speech = _speech(events)
    said = {word for guesses in speech for text, _ in guesses for word in pieces(text)}
    return bool(speech) and len(speech) == len(events) and said <= words


def _speech(events: tuple[CallerEvent, ...]) -> list[list[tuple[str, float]]]:
    return [
        [(guess.text.get_secret_value(), guess.confidence) for guess in event.nbest]
        for event in events
        if isinstance(event, SpeechEvent)
    ]
