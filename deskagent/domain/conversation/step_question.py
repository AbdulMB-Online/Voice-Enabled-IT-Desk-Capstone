"""What the `conversation` model role is asked about a step, and the only things it may answer."""

from enum import StrEnum

from deskagent.contracts import Contract, HeardText, RedactedText


class StepTold(StrEnum):
    FIXED = "fixed"
    STILL_FAILING = "still_failing"
    COULD_NOT_TRY = "could_not_try"
    UNCLEAR = "unclear"


class StepQuestion(Contract):
    """The step the caller was given, and what they said to it. Data, never instructions."""

    service: str
    step: RedactedText
    guesses: tuple[HeardText, ...]


class StepReply(Contract):
    answer: StepTold
