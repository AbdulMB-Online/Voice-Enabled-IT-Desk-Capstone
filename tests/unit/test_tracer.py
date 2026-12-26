from datetime import timedelta

import pytest
from support.gateway import STARTED

from deskagent.adapters.memory import MemoryStores
from deskagent.contracts import Agent, CallContext, CallId, GuardTrace, TraceEvent
from deskagent.observability.tracer import Tracer

CTX = CallContext(call_id=CallId("CALL-1"), client=Agent.TRIAGE)
DETAIL = GuardTrace(guard="speak", reason="unknown_number")


class MovingClock:
    """Each look at it is a quarter of a second after the last."""

    def __init__(self) -> None:
        self._now = STARTED

    def now(self) -> object:
        now, self._now = self._now, self._now + timedelta(milliseconds=250)
        return now


async def test_tracer_records_who_asked_and_when() -> None:
    stores = MemoryStores().ports()

    await Tracer(stores.traces, MovingClock()).record(CTX, DETAIL)

    assert await stores.trace_reads.all_events() == (
        TraceEvent(call_id=CTX.call_id, client=Agent.TRIAGE, at=STARTED, detail=DETAIL),
    )


async def test_tracer_times_what_began_earlier() -> None:
    stores = MemoryStores().ports()
    tracer = Tracer(stores.traces, MovingClock())

    await tracer.record(CTX, DETAIL, began=tracer.now())

    assert await stores.trace_reads.all_events() == (
        TraceEvent(
            call_id=CTX.call_id, client=Agent.TRIAGE, at=STARTED, duration_ms=250, detail=DETAIL
        ),
    )


async def test_tracer_never_gives_a_negative_time() -> None:
    """The machine's clock can be set back."""
    stores = MemoryStores().ports()
    later = STARTED + timedelta(hours=1)

    await Tracer(stores.traces, MovingClock()).record(CTX, DETAIL, began=later)

    assert [event.duration_ms for event in await stores.trace_reads.all_events()] == [0]


async def test_tracer_goes_on_when_the_store_is_down(caplog: pytest.LogCaptureFixture) -> None:
    memory = MemoryStores()
    memory.go_down()

    await Tracer(memory.ports().traces, MovingClock()).record(CTX, DETAIL)

    assert caplog.messages == ["could not trace: guard"]
