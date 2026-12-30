"""What a model is asked about a reply that no rule can read, and what it may answer (VOI-34)."""

from enum import StrEnum

from deskagent.contracts import Contract, HeardText


class ReplyMeaning(StrEnum):
    AGREES = "agrees"
    REFUSES = "refuses"
    NEITHER = "neither"


class ReplyQuestion(Contract):
    question: str  # what the desk asked, as it said it
    said: tuple[tuple[HeardText, ...], ...]  # the guesses at each thing that was said


class ReplyRead(Contract):
    answer: ReplyMeaning
