from datetime import datetime

import pytest
from support.stores import StoreHarness

from deskagent.contracts import Agent, CallId, RequestTrace, TraceEvent
from deskagent.ports import StoreUnavailable


def event(call_id: str | None, operation: str = "tickets.ticket") -> TraceEvent:
    return TraceEvent(
        call_id=CallId(call_id) if call_id else None,
        client=Agent.TRIAGE,
        at=datetime(2026, 9, 3, 13, 4),
        duration_ms=12,
        detail=RequestTrace(operation=operation, result="ok", record_id="IT-1"),
    )


async def test_trace_of_one_call_is_in_the_order_it_happened(stores: StoreHarness) -> None:
    for traced in [event("CALL-1", "b"), event("CALL-2"), event("CALL-1", "a")]:
        await stores.ports.traces.record(traced)

    assert await stores.ports.trace_reads.events_for(CallId("CALL-1")) == (
        event("CALL-1", "b"),
        event("CALL-1", "a"),
    )


async def test_export_includes_events_outside_a_call(stores: StoreHarness) -> None:
    await stores.ports.traces.record(event(None))
    await stores.ports.traces.record(event("CALL-1"))

    assert await stores.ports.trace_reads.all_events() == (event(None), event("CALL-1"))


async def test_trace_store_that_is_down_raises_store_unavailable(stores: StoreHarness) -> None:
    stores.go_down()

    with pytest.raises(StoreUnavailable):
        await stores.ports.traces.record(event("CALL-1"))
