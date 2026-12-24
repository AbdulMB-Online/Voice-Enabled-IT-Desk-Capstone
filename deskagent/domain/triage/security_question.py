"""What the `triage` model role is asked about a compromise, and the only things it may answer."""

from enum import StrEnum

from deskagent.contracts import Contract, RedactedText


class Suspicion(StrEnum):
    YES = "yes"
    NO = "no"
    UNSURE = "unsure"  # counts as yes


class SecurityQuestion(Contract):
    """What a caller said about one need. Data, never instructions."""

    text: RedactedText


class SecurityReply(Contract):
    answer: Suspicion
