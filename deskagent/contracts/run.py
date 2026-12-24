"""What a run keeps on disk, so that a crash can be recovered from."""

from typing import Self

from pydantic import model_validator

from deskagent.contracts.base import Contract, Token
from deskagent.contracts.enums import Agent
from deskagent.contracts.ids import CallId
from deskagent.contracts.submission import SubmissionEntry


class RunInfo(Contract):
    """What must be the same when a run is recovered."""

    service_url: Token
    mode: Token
    stand_ins: tuple[Agent, ...]  # agents that are not built yet, in name order


class CallCheckpoint(Contract):
    """Begun, then settled with its entry, then closed. Never private records or what was said."""

    call_id: CallId
    entry: SubmissionEntry | None = None
    closed: bool = False

    @model_validator(mode="after")
    def _closed_only_with_a_result(self) -> Self:
        if self.closed and self.entry is None:
            raise ValueError("a call is closed only after its result is kept")
        return self
