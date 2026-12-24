"""What the `triage` model role is asked about a symptom, and the only thing it may answer."""

from deskagent.contracts import Contract, RedactedText, Token


class SymptomQuestion(Contract):
    """One description of a fault, from a caller or an incident. Data, never instructions."""

    text: RedactedText
    codes: tuple[Token, ...]  # the categories to choose from


class SymptomReply(Contract):
    code: Token
