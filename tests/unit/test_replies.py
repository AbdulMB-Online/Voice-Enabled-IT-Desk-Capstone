"""What one reply says, before anything is read from it (VOI-14)."""

from deskagent.agents.replies import consent_in, digits_in
from deskagent.contracts import HeardKeypad, HeardReply, HeardSpeech, Slot
from deskagent.domain.conversation.consent import About, Consent


def test_consent_in_yes_with_part_of_the_number_is_not_a_yes() -> None:
    guess = {"text": "yes thirty", "confidence": 0.9}
    speech = HeardSpeech.model_validate({"barge_in": False, "nbest": [guess]})

    said = consent_in(
        HeardReply(turn=1, events=(speech,)), About.WRITE, "Needed by four thirty. Shall I do that?"
    )

    assert said is not Consent.YES


def test_digits_in_keyed_for_another_number_are_not_used() -> None:
    keyed = HeardKeypad.model_validate({"slot": Slot.EMPLOYEE_ID, "digits": "1001"})

    assert digits_in(HeardReply(turn=1, events=(keyed,)), Slot.TICKET_REF) is None
