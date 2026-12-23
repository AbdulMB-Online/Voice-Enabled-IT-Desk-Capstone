"""Turning what the service sent into what agents may see."""

import pytest
from pydantic import SecretStr
from support.gateway import speech

from deskagent.adapters.caller_text import screen_events
from deskagent.contracts import (
    CallerEvent,
    HangupEvent,
    HeardKeypad,
    HeardSpeech,
    HeardText,
    KeypadEvent,
    NoInputEvent,
    RedactedText,
    Slot,
)
from deskagent.guardrails.caller_screen import WITHHELD, CallerScreen


def heard(*texts: str, barge_in: bool = False) -> HeardSpeech:
    nbest = tuple(HeardText(text=RedactedText(text), confidence=0.9) for text in texts)
    return HeardSpeech(barge_in=barge_in, nbest=nbest)


def keypad(digits: str) -> KeypadEvent:
    return KeypadEvent(slot=Slot.EMPLOYEE_ID, digits=SecretStr(digits))


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        (
            speech("my laptop is slow", "my laptop is low"),
            heard("my laptop is slow", "my laptop is low"),
        ),
        (speech("stop", barge_in=True), heard("stop", barge_in=True)),
        (speech("my password is bluebird"), heard(f"my password is {WITHHELD}")),
        (keypad("10001"), HeardKeypad(slot=Slot.EMPLOYEE_ID, digits=RedactedText("10001"))),
        (NoInputEvent(), NoInputEvent()),
        (HangupEvent(), HangupEvent()),
    ],
)
def test_screen_events_keeps_everything_but_credentials(
    event: CallerEvent, expected: object
) -> None:
    assert screen_events([event], CallerScreen()).events == (expected,)


def test_screen_events_reports_the_number_it_withheld() -> None:
    screened = screen_events([speech("my code is 4 8 2 9")], CallerScreen())

    assert screened.numbers == ("4829",)


def test_screen_events_reports_the_word_it_withheld() -> None:
    screened = screen_events([speech("my password is bluebird")], CallerScreen())

    assert screened.words == ("bluebird",)


def test_screen_events_with_a_code_keyed_after_it_was_announced_withholds_it() -> None:
    screened = screen_events([speech("my password is"), keypad("4829")], CallerScreen())

    assert screened.events[1] == HeardKeypad(slot=Slot.EMPLOYEE_ID, digits=RedactedText(WITHHELD))


def test_screened_events_do_not_show_what_was_withheld() -> None:
    screened = screen_events([speech("my password is bluebird")], CallerScreen())

    assert "bluebird" not in repr(screened)
