from support.gateway import STARTED

from deskagent.adapters.clock import FixedClock
from deskagent.adapters.memory import MemoryStores
from deskagent.contracts import (
    Agent,
    CallId,
    HandoffStep,
    QueueId,
    ResolutionStep,
    StepKind,
    StepResult,
    StepTrace,
)
from deskagent.observability.tracer import Tracer
from deskagent.orchestration.step_log import StepLog

CALL = CallId("CALL-1")
STEP = HandoffStep(kind=StepKind.HANDOFF, queue=QueueId("Q-1"))


async def test_step_log_saves_each_step_in_order() -> None:
    stores = MemoryStores().ports()
    log = StepLog(CALL, stores.record_writes, Tracer(stores.traces, FixedClock(STARTED)))

    await log.add(Agent.TICKET, STEP, evidence=("INC-1",), result=StepResult.UNKNOWN)
    await log.add(Agent.TICKET, STEP)

    assert await stores.records.steps_for(CALL) == (
        ResolutionStep(
            seq=1,
            at=STARTED,
            actor=Agent.TICKET,
            detail=STEP,
            evidence_ids=("INC-1",),
            result=StepResult.UNKNOWN,
        ),
        ResolutionStep(seq=2, at=STARTED, actor=Agent.TICKET, detail=STEP, result=StepResult.OK),
    )


async def test_step_log_a_store_that_is_down_does_not_stop_the_call() -> None:
    memory = MemoryStores()
    memory.go_down()
    stores = memory.ports()
    log = StepLog(CALL, stores.record_writes, Tracer(stores.traces, FixedClock(STARTED)))

    await log.add(Agent.TICKET, STEP)

    assert len(log.steps) == 1


async def test_step_log_traces_each_step() -> None:
    stores = MemoryStores().ports()
    log = StepLog(CALL, stores.record_writes, Tracer(stores.traces, FixedClock(STARTED)))

    await log.add(Agent.TICKET, STEP)

    traced = [event.detail for event in await stores.trace_reads.events_for(CALL)]
    assert traced == [StepTrace(step=log.steps[0])]


async def test_step_log_counts_the_steps_it_could_not_save() -> None:
    memory = MemoryStores()
    stores = memory.ports()
    log = StepLog(CALL, stores.record_writes, Tracer(stores.traces, FixedClock(STARTED)))
    await log.add(Agent.TICKET, STEP)
    memory.go_down()

    await log.add(Agent.TICKET, STEP)

    assert log.lost == 1
