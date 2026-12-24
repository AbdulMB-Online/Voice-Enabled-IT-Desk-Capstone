"""Each retry and breaker change is written to the log and to the trace."""

import logging
from datetime import datetime

import pytest
from support.stores import MemoryHarness

from deskagent.adapters.clock import FixedClock
from deskagent.contracts import (
    Agent,
    CallContext,
    CallId,
    RequestContext,
    ResilienceEvent,
    ResilienceTrace,
    TraceEvent,
)
from deskagent.observability.resilience_report import ResilienceReport

AT = datetime(2026, 9, 3, 13, 4)
CALL = CallId("CALL-1")
CTX = CallContext(call_id=CALL, client=Agent.TRIAGE)


def reporting(stores: MemoryHarness) -> ResilienceReport:
    return ResilienceReport(stores.ports.traces, FixedClock(AT))


async def test_report_traces_a_retry_with_its_attempt_and_the_request_behind_it() -> None:
    stores = MemoryHarness()
    await reporting(stores).report("service", ResilienceEvent.RETRY, CTX, attempt=2)

    assert await stores.ports.trace_reads.all_events() == (
        TraceEvent(
            call_id=CALL,
            client=Agent.TRIAGE,
            at=AT,
            detail=ResilienceTrace(dependency="service", event=ResilienceEvent.RETRY, attempt=2),
        ),
    )


async def test_report_traces_a_breaker_change_made_outside_any_call() -> None:
    stores = MemoryHarness()
    asker = RequestContext(client=Agent.ORCHESTRATOR)
    await reporting(stores).report("service", ResilienceEvent.PROBING, asker)

    assert await stores.ports.trace_reads.all_events() == (
        TraceEvent(
            client=Agent.ORCHESTRATOR,
            at=AT,
            detail=ResilienceTrace(dependency="service", event=ResilienceEvent.PROBING),
        ),
    )


async def test_report_logs_a_retry_with_its_call(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    await reporting(MemoryHarness()).report("service", ResilienceEvent.RETRY, CTX, attempt=3)

    logged = [(r.levelname, r.getMessage(), r.__dict__["call_id"]) for r in caplog.records]
    assert logged == [("INFO", "service: retry, attempt 3", CALL)]


async def test_report_logs_an_opened_breaker_as_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    await reporting(MemoryHarness()).report("service", ResilienceEvent.OPENED, CTX)

    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
        ("WARNING", "service: opened")
    ]


async def test_report_still_logs_and_does_not_fail_when_the_trace_store_is_down(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    stores = MemoryHarness()
    stores.go_down()
    await reporting(stores).report("service", ResilienceEvent.CLOSED, CTX)

    assert [r.getMessage() for r in caplog.records] == [
        "service: closed",
        "could not trace: service: closed",
    ]
