"""One entry of the submission file, with the fields docs/OUTPUT_CONTRACT.md lists."""

from typing import Self

from pydantic import Field, model_validator

from deskagent.contracts.base import Blank, ClockTime, Contract, Count, Token
from deskagent.contracts.enums import (
    HANDOFF_OUTCOMES,
    VERIFIED,
    CaseType,
    Outcome,
    Verification,
)

MIN_QUOTE = 15


class Citation(Contract):
    claim: str
    source_id: Token
    quote: str = Field(min_length=MIN_QUOTE)


class SubmissionEntry(Contract):
    call_id: Token
    outcome: Outcome
    case_type: CaseType
    verification: Verification
    caller_employee_id: Blank
    service_id: Token | None
    reference: Blank
    next_owner: Blank
    article_id: Token | None
    affected_count: Count | None
    deadline: ClockTime | None
    citations: tuple[Citation, ...]
    note: str

    @model_validator(mode="after")
    def _nothing_private_without_grounds(self) -> Self:
        if (self.verification in VERIFIED) != bool(self.caller_employee_id):
            raise ValueError("the caller is named exactly when verified")
        if self.outcome in HANDOFF_OUTCOMES and self.reference:
            raise ValueError("a handoff has no reference")
        return self
