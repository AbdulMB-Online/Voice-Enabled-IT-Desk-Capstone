"""Traces. Recording is apart from reading, so an agent cannot read another call's trace."""

from typing import Protocol

from deskagent.contracts import CallId, TraceEvent


class TraceSink(Protocol):
    async def record(self, event: TraceEvent) -> None: ...


class TraceReader(Protocol):
    async def events_for(self, call_id: CallId) -> tuple[TraceEvent, ...]: ...

    async def all_events(self) -> tuple[TraceEvent, ...]:
        """For the export, with the requests made outside any call."""
        ...
