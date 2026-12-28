"""Opens what the caller said, screens it, and passes on what is left.

An adapter, because it has to unwrap the raw text. Nothing else sees it.
"""

from collections.abc import Iterable

from deskagent.contracts import (
    CallerEvent,
    HeardEvent,
    HeardKeypad,
    HeardSpeech,
    HeardText,
    KeypadEvent,
    RedactedText,
    SpeechEvent,
)
from deskagent.guardrails.caller_screen import CallerScreen, ScreenedEvents
from deskagent.guardrails.injection import Attempt


def screen_events(events: Iterable[CallerEvent], screen: CallerScreen) -> ScreenedEvents:
    heard: list[HeardEvent] = []
    numbers: list[str] = []
    words: list[str] = []
    attempts: set[Attempt] = set()
    for event in events:
        if isinstance(event, SpeechEvent):
            screened = screen.screen([said.text.get_secret_value() for said in event.nbest])
            nbest = tuple(
                HeardText(text=RedactedText(text), confidence=said.confidence)
                for text, said in zip(screened.texts, event.nbest, strict=True)
            )
            heard.append(HeardSpeech(barge_in=event.barge_in, nbest=nbest))
        elif isinstance(event, KeypadEvent):
            screened = screen.screen([event.digits.get_secret_value()])
            digits = RedactedText(screened.texts[0])
            heard.append(HeardKeypad(slot=event.slot, digits=digits))
        else:
            heard.append(event)
            continue
        numbers += screened.numbers
        words += screened.words
        attempts |= screened.attempts
    return ScreenedEvents(tuple(heard), tuple(numbers), tuple(words), frozenset(attempts))
