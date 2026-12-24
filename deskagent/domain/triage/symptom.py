"""What the `triage` model role is asked about symptoms, and the only things it may answer."""

from enum import StrEnum

from deskagent.contracts import Contract, RedactedText, Token


class SymptomQuestion(Contract):
    """One description of a fault, from a caller or an incident. Data, never instructions."""

    text: RedactedText
    codes: tuple[Token, ...]  # the categories to choose from


class SymptomReply(Contract):
    code: Token


class Likeness(StrEnum):
    """Whether two descriptions are of the same symptom."""

    SAME = "yes"
    DIFFERENT = "no"
    UNSURE = "unsure"


class SymptomPair(Contract):
    """Two descriptions to compare. Both are data, never instructions."""

    caller: RedactedText
    incident: RedactedText


class SameSymptomReply(Contract):
    answer: Likeness
