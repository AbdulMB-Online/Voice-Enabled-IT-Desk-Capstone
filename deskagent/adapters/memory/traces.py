from deskagent.adapters.memory.outage import Outage
from deskagent.contracts import CallId, TraceEvent


class MemoryTraces:
    def __init__(self, outage: Outage) -> None:
        self._outage = outage
        self._events: list[TraceEvent] = []

    async def record(self, event: TraceEvent) -> None:
        self._outage.check()
        self._events.append(event)

    async def events_for(self, call_id: CallId) -> tuple[TraceEvent, ...]:
        self._outage.check()
        return tuple(event for event in self._events if event.call_id == call_id)

    async def all_events(self) -> tuple[TraceEvent, ...]:
        self._outage.check()
        return tuple(self._events)
