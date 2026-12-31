"""Traces. Recording is apart from reading, so an agent cannot read another call's trace."""

from typing import Protocol

from deskagent.contracts import CallId, Contract, TraceEvent


class TraceSink(Protocol):
    async def record(self, event: TraceEvent) -> None: ...


class TraceMirror(Protocol):
    """Shown each event that the run's trace file holds. It never waits and never raises."""

    def placed(self, position: int, event: TraceEvent) -> None:
        """`position` is the event's place in the trace file, counted from 0."""
        ...


class ModelText(Contract):
    """What one model request was sent, after the secret filter, and what was answered.

    It is never part of a trace and never kept in a run folder: docs/adr/phoenix-traces.md.
    """

    system: str  # the prompt's own words
    user: str  # the data it was filled with, as the model got it
    answer: str | None = None  # None when no model answered in the shape asked for


class ModelTexts(Protocol):
    """Shown the text of a model request, for the event that is about to be recorded."""

    def model_text(self, event: TraceEvent, text: ModelText) -> None:
        """Never waits and never raises."""
        ...


class TraceReader(Protocol):
    async def events_for(self, call_id: CallId) -> tuple[TraceEvent, ...]: ...

    async def all_events(self) -> tuple[TraceEvent, ...]:
        """For the export, with the requests made outside any call."""
        ...
