import pytest
from support.harness import Harness, context
from support.world import ANA, SCRIPTS

from deskagent.contracts import Agent, CallStatus, CloseTurn, RequestContext
from deskagent.ports import NotFound

CTX = RequestContext(client=Agent.ORCHESTRATOR)


async def status(harness: Harness, call_id: str = "CALL-APP") -> CallStatus:
    return await harness.ports.queue.status(context(call_id, Agent.ORCHESTRATOR))


async def test_queue_lists_every_call(harness: Harness) -> None:
    calls = await harness.ports.queue.calls(CTX)

    assert [call.call_id for call in calls] == list(SCRIPTS)


async def test_status_of_a_waiting_call_is_not_started(harness: Harness) -> None:
    waiting = await status(harness)

    assert (waiting.started, waiting.ended, waiting.verified_employee_id) == (False, False, None)


async def test_status_of_a_started_app_call_names_the_verified_caller(harness: Harness) -> None:
    await harness.start("CALL-APP")

    running = await status(harness)

    assert (running.started, running.verified_employee_id) == (True, ANA)


async def test_status_of_a_closed_call_is_ended(harness: Harness) -> None:
    ctx = await harness.start("CALL-APP")
    harness.will_hang_up("CALL-APP")
    await harness.ports.caller.turn(ctx, CloseTurn(say="Goodbye."))

    closed = await status(harness)

    assert closed.ended


async def test_status_of_an_unknown_call_raises_not_found(harness: Harness) -> None:
    with pytest.raises(NotFound):
        await status(harness, "CALL-NONE")
