"""What an agent could not read is traced through the gateway, and stops nothing (VOI-37)."""

import pytest
from support.gateway import GuardedWorld, blocked

from deskagent.contracts import Agent, BlockReason, CallContext, CallId, UnreadPart, UnreadTrace

STEPS = UnreadTrace(record="kb", part=UnreadPart.STEPS, record_id="KB-1")
WAVES = UnreadTrace(record="incidents", part=UnreadPart.WAVES, record_id="INC-1")


async def traced(world: GuardedWorld) -> list[tuple[Agent, UnreadTrace]]:
    return [
        (event.client, event.detail)
        for event in await world.stores.trace_reads.events_for(world.call_id)
        if isinstance(event.detail, UnreadTrace)
    ]


async def test_unread_each_record_is_traced_once_in_a_call() -> None:
    world = await GuardedWorld().started()
    context = world.context(Agent.TRIAGE)

    for what in (STEPS, WAVES, STEPS):
        await world.ports(Agent.TRIAGE).unread.unread(context, what)

    assert await traced(world) == [(Agent.TRIAGE, STEPS), (Agent.TRIAGE, WAVES)]


async def test_unread_for_another_call_is_refused() -> None:
    world = await GuardedWorld().started()
    other = CallContext(call_id=CallId("CALL-OTHER"), client=Agent.TRIAGE)

    reason = await blocked(world.ports(Agent.TRIAGE).unread.unread(other, STEPS))

    assert reason == BlockReason.WRONG_CALL


@pytest.mark.parametrize("what", [STEPS])
async def test_unread_that_cannot_be_kept_stops_nothing(what: UnreadTrace) -> None:
    world = await GuardedWorld().started()
    world.memory.go_down()

    assert await world.ports(Agent.TRIAGE).unread.unread(world.context(Agent.TRIAGE), what) is None
