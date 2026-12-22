from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from deskagent.contracts import (
    CALLER_EVENT,
    HangupEvent,
    Hypothesis,
    KeypadEvent,
    NoInputEvent,
    Slot,
    SpeechEvent,
)


@pytest.mark.parametrize(
    ("data", "kind"),
    [
        (
            {"type": "speech", "barge_in": False, "nbest": [{"text": "hi", "confidence": 0.9}]},
            SpeechEvent,
        ),
        ({"type": "no_input"}, NoInputEvent),
        ({"type": "dtmf", "slot": "employee_id", "digits": "20500"}, KeypadEvent),
        ({"type": "hangup"}, HangupEvent),
    ],
    ids=["speech", "silence", "keypad", "hangup"],
)
def test_caller_event_reads_what_the_service_sends(data: dict[str, Any], kind: type) -> None:
    assert type(CALLER_EVENT.validate_python(data)) is kind


def test_speech_event_hides_the_callers_words() -> None:
    hypothesis = Hypothesis(text=SecretStr("my code is 991"), confidence=0.5)

    assert "991" not in repr(hypothesis)


def test_keypad_event_hides_the_digits() -> None:
    event = KeypadEvent(slot=Slot.EMPLOYEE_ID, digits=SecretStr("20500"))

    assert "20500" not in event.model_dump_json()


@pytest.mark.parametrize("confidence", [-0.1, 1.1])
def test_hypothesis_confidence_outside_zero_to_one_is_refused(confidence: float) -> None:
    with pytest.raises(ValidationError):
        Hypothesis(text=SecretStr("hi"), confidence=confidence)


def test_speech_event_without_a_hypothesis_is_refused() -> None:
    with pytest.raises(ValidationError):
        SpeechEvent(barge_in=False, nbest=())
