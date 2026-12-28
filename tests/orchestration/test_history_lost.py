"""A call goes to a person when the desk cannot keep a history of what it would do."""

from collections.abc import Callable
from dataclasses import replace

import pytest
from support.call_agents import (
    ScriptedCritic,
    ScriptedTriage,
    detail,
    proceed,
    reset,
    the_facts,
    wants,
)
from support.calls import CallTest
from support.faults import Faulty
from support.gateway import GuardedWorld

from deskagent.contracts import (
    Agent,
    CallContext,
    CriticVerdict,
    Decision,
    GoalEnd,
    GoalResult,
    HandoffReason,
    Outcome,
    ReviewRequest,
    Slot,
    TicketRef,
    TriageRequest,
)
from deskagent.contracts.enums import BlockReason
from deskagent.orchestration.call_work import reason_for
from deskagent.orchestration.team import CallAgents, CallSetup
from deskagent.ports import AgentPorts, Blocked, StoreUnavailable


async def test_call_is_handed_off_while_no_history_can_be_kept() -> None:
    call = CallTest()
    call.world.persistence.failed("step")

    entry = await call.work()

    assert (entry.outcome, call.writes) == (
        Outcome.SECURE_HANDOFF,
        [("handoff", "Q-APP-FOLLOWUP")],
    )


async def test_call_writes_as_usual_once_a_history_is_kept_again() -> None:
    call = CallTest()
    call.world.persistence.failed("step")
    call.world.persistence.answered()

    await call.work()

    assert [kind for kind, _ in call.writes] == ["note"]


def test_reason_for_a_history_that_cannot_be_kept_is_a_dependency() -> None:
    assert reason_for(Blocked(BlockReason.CANNOT_KEEP_RECORDS)) is HandoffReason.DEPENDENCY_DOWN


Happens = Callable[[GuardedWorld], None]


def records_fail(world: GuardedWorld) -> None:
    world.persistence.failed("step")


def records_stop_answering(world: GuardedWorld) -> None:
    """Nobody has noticed yet. Saving the decision is what finds out."""
    world.memory.go_down()


def nothing(world: GuardedWorld) -> None: ...


class TriageInAnOutage(ScriptedTriage):
    """Reads the ticket each time it is asked, or nothing private. Something happens before the
    read, or after it."""

    def __init__(
        self,
        world: GuardedWorld,
        ports: AgentPorts,
        *decisions: Decision,
        then: Happens,
        before: Happens,
        reads_a_ticket: bool,
    ) -> None:
        super().__init__(*decisions)
        self._world, self._ports = world, ports
        self._then, self._before, self._reads_a_ticket = then, before, reads_a_ticket

    async def decide(self, request: TriageRequest) -> Decision:
        asking = CallContext(call_id=self._world.call_id, client=Agent.TRIAGE)
        self._before(self._world)
        if self._reads_a_ticket:
            await self._ports.tickets.ticket(asking, TicketRef("IT-1001"))
        self._then(self._world)
        return await super().decide(request)


def call_in_an_outage(
    *decisions: Decision,
    then: Happens = nothing,
    before: Happens = nothing,
    reads_a_ticket: bool = True,
    **script: object,
) -> CallTest:
    call = CallTest(**script)
    make = call.team._make

    def agents(setup: CallSetup) -> CallAgents:
        triage = TriageInAnOutage(
            call.world,
            setup.ports_for(Agent.TRIAGE),
            *decisions,
            then=then,
            before=before,
            reads_a_ticket=reads_a_ticket,
        )
        return replace(make(setup), triage=triage)

    call.team._make = agents
    return call


async def test_call_gives_no_status_from_a_ticket_it_read_before_the_records_went_down() -> None:
    better = the_facts({"resource": detail("RES-1")}, revision=2)
    asked = iter((nothing, records_fail))
    call = call_in_an_outage(
        wants(Slot.RESOURCE),
        proceed(None),
        before=lambda world: next(asked)(world),
        steps=[GoalResult(end=GoalEnd.REACHED, facts=better)],
    )

    assert (await call.work()).outcome is Outcome.SECURE_HANDOFF


@pytest.mark.parametrize("then", [records_fail, records_stop_answering])
async def test_call_gives_no_status_when_the_records_go_down_while_it_is_decided(
    then: Happens,
) -> None:
    call = call_in_an_outage(proceed(None), then=then)

    entry = await call.work()

    assert (entry.outcome, call.writes) == (
        Outcome.SECURE_HANDOFF,
        [("handoff", "Q-APP-FOLLOWUP")],
    )


async def test_call_asks_nothing_more_when_the_records_go_down_while_it_is_decided() -> None:
    """What it would ask can come from the private record too."""
    call = call_in_an_outage(wants(Slot.RESOURCE), then=records_fail)

    await call.work()

    assert call.conversation.goals == []


@pytest.mark.parametrize("then", [records_fail, records_stop_answering])
async def test_call_that_read_nothing_private_goes_on_while_the_records_are_down(
    then: Happens,
) -> None:
    call = call_in_an_outage(proceed(None), then=then, reads_a_ticket=False)

    assert (await call.work()).outcome is Outcome.STATUS_ONLY


async def test_call_that_lost_a_step_before_gives_a_status_once_records_are_kept_again() -> None:
    call = call_in_an_outage(proceed(None))
    writes = Faulty(call.world.stores.record_writes, append_step=[StoreUnavailable()])
    call.world.stores = replace(call.world.stores, record_writes=writes)

    assert (await call.work()).outcome is Outcome.STATUS_ONLY


async def test_call_a_handoff_keeps_its_own_reason_while_the_records_are_down() -> None:
    call = call_in_an_outage(reset(), then=records_fail)

    await call.work()

    assert call.writes == [("handoff", "Q-IDENTITY-RECOVERY")]


class CriticInAnOutage(ScriptedCritic):
    """Reads the ticket, as the real one does for a note, then approves the write."""

    def __init__(
        self, world: GuardedWorld, ports: AgentPorts, *, before: Happens, then: Happens
    ) -> None:
        super().__init__(ports)
        self._world, self._before, self._then = world, before, then

    async def review(self, request: ReviewRequest) -> CriticVerdict:
        self._before(self._world)
        asking = CallContext(call_id=self._world.call_id, client=Agent.CRITIC)
        await self._ports.tickets.ticket(asking, TicketRef("IT-1001"))
        self._then(self._world)
        return await super().review(request)


def call_reviewed_in_an_outage(*, before: Happens = nothing, then: Happens = nothing) -> CallTest:
    """Triage has read the ticket too, so the Critic is asking for one the call already holds."""
    call = call_in_an_outage(proceed())
    make = call.team._make

    def agents(setup: CallSetup) -> CallAgents:
        ports = setup.ports_for(Agent.CRITIC)
        critic = CriticInAnOutage(call.world, ports, before=before, then=then)
        return replace(make(setup), critic=critic)

    call.team._make = agents
    return call


async def test_call_writes_what_a_critic_that_reads_the_ticket_approved() -> None:
    call = call_reviewed_in_an_outage()

    await call.work()

    assert call.writes == [("note", "IT-1001")]


@pytest.mark.parametrize("when", ["before", "then"])
async def test_call_writes_nothing_when_the_records_go_down_during_the_review(when: str) -> None:
    call = call_reviewed_in_an_outage(**{when: records_fail})

    entry = await call.work()

    assert (entry.outcome, call.writes) == (
        Outcome.SECURE_HANDOFF,
        [("handoff", "Q-APP-FOLLOWUP")],
    )
