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
)
from deskagent.orchestration.step_log import StepLog

CALL = CallId("CALL-1")
STEP = HandoffStep(kind=StepKind.HANDOFF, queue=QueueId("Q-1"))


async def test_step_log_saves_each_step_in_order() -> None:
    stores = MemoryStores().ports()
    log = StepLog(CALL, stores.record_writes, FixedClock(STARTED))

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
    log = StepLog(CALL, memory.ports().record_writes, FixedClock(STARTED))

    await log.add(Agent.TICKET, STEP)

    assert len(log.steps) == 1
