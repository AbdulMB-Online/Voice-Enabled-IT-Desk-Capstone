"""What a database missed, saved to be added to it later (VOI-11).

It holds only what the database would have held: no caller speech, secret or raw service response.
"""

from typing import Annotated, Literal, Protocol
from uuid import UUID

from pydantic import Tag

from deskagent.contracts import CallId, CallRecord, IncidentSignal, ResolutionStep, TraceEvent
from deskagent.contracts.base import Contract, discriminate


class MissedStep(Contract):
    kind: Literal["step"] = "step"
    call_id: CallId
    step: ResolutionStep


class MissedCall(Contract):
    kind: Literal["call_record"] = "call_record"
    record: CallRecord


class MissedSignal(Contract):
    kind: Literal["incident_signal"] = "incident_signal"
    signal: IncidentSignal


class MissedTrace(Contract):
    kind: Literal["trace"] = "trace"
    event_id: UUID  # the one it was first sent with, so an event that did arrive is kept once
    event: TraceEvent


MissedEntry = Annotated[
    Annotated[MissedStep, Tag("step")]
    | Annotated[MissedCall, Tag("call_record")]
    | Annotated[MissedSignal, Tag("incident_signal")]
    | Annotated[MissedTrace, Tag("trace")],
    discriminate("kind"),
]


class MissedHistory(Protocol):
    def save(self, entry: MissedEntry) -> bool:
        """False when it could not be saved here either, so it is lost."""
        ...

    def entries(self) -> tuple[tuple[MissedEntry, ...], int]:
        """In the order they were missed, with how many can no longer be read.

        Raises StoreUnavailable."""
        ...

    def clear(self) -> None:
        """Only once the database holds every one of them. Raises StoreUnavailable."""
        ...
