"""What a refusal is about, which decides what is done next."""

from deskagent.contracts import CriticCode

# The words of the record. Any other refusal is about the records or the decision.
ABOUT_THE_TEXT = frozenset({CriticCode.SUMMARY_OVERCLAIMS, CriticCode.SECRET_IN_SUMMARY})
