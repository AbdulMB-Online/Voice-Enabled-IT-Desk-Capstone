"""The two approvals a write needs, and the proof that it happened."""

from typing import Self

from pydantic import Field, model_validator

from deskagent.contracts.base import Contract, Count, RedactedText, Token
from deskagent.contracts.enums import CriticCode, WriteKind
from deskagent.contracts.ids import CallId


class Confirmation(Contract):
    """The caller's answer to a read-back of one exact action."""

    action_fingerprint: Token
    facts_revision: Count
    agreed: bool
    turn: int = Field(ge=0)


class CriticVerdict(Contract):
    proposal_fingerprint: Token
    approved: bool
    codes: tuple[CriticCode, ...] = ()
    note: RedactedText | None = None  # for the trace only, never acted on

    @model_validator(mode="after")
    def _codes_explain_a_refusal(self) -> Self:
        if self.approved == bool(self.codes):
            raise ValueError("codes are given exactly when the write is refused")
        return self


class Receipt(Contract):
    """Proof of a committed write. A write with an unknown outcome has no receipt."""

    call_id: CallId
    kind: WriteKind
    reference: Token
    action_fingerprint: Token
