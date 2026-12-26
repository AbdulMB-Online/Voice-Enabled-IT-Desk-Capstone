"""Records what the desk did. Losing a trace is never a reason to fail a caller."""

import logging
from datetime import datetime

from deskagent.contracts import RequestContext, TraceDetail, TraceEvent
from deskagent.ports import Clock, PortError, TraceSink

_logger = logging.getLogger(__name__)


class Tracer:
    def __init__(self, traces: TraceSink, clock: Clock) -> None:
        self._traces = traces
        self._clock = clock

    def now(self) -> datetime:
        return self._clock.now()

    async def record(
        self, context: RequestContext, detail: TraceDetail, *, began: datetime | None = None
    ) -> None:
        """With `began`, the event is dated from then and says how long it took."""
        now = self._clock.now()
        took = None if began is None else max(0, round((now - began).total_seconds() * 1000))
        event = TraceEvent(
            call_id=context.call_id,
            client=context.client,
            at=began or now,
            duration_ms=took,
            detail=detail,
        )
        try:
            await self._traces.record(event)
        except PortError:
            _logger.warning("could not trace: %s", detail.kind, extra={"call_id": context.call_id})
