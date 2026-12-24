"""Writes each retry and each breaker change to the log and to the trace."""

import logging

from deskagent.contracts import RequestContext, ResilienceEvent, ResilienceTrace, TraceEvent
from deskagent.ports import Clock, PortError, TraceSink

_logger = logging.getLogger(__name__)


class ResilienceReport:
    """What resilience/ reports to. A trace store that is down never fails a request."""

    def __init__(self, traces: TraceSink, clock: Clock) -> None:
        self._traces = traces
        self._clock = clock

    async def report(
        self,
        dependency: str,
        event: ResilienceEvent,
        context: RequestContext,
        *,
        attempt: int | None = None,
    ) -> None:
        what = f"{dependency}: {event.value}" + (f", attempt {attempt}" if attempt else "")
        level = logging.WARNING if event is ResilienceEvent.OPENED else logging.INFO
        _logger.log(level, "%s", what, extra={"call_id": context.call_id})
        trace = TraceEvent(
            call_id=context.call_id,
            client=context.client,
            at=self._clock.now(),
            detail=ResilienceTrace(dependency=dependency, event=event, attempt=attempt),
        )
        try:
            await self._traces.record(trace)
        except PortError:
            _logger.warning("could not trace: %s", what, extra={"call_id": context.call_id})
