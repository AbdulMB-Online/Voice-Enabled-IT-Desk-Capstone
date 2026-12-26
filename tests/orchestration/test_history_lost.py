"""A call goes to a person when the desk cannot keep a history of what it would do."""

from dataclasses import replace

from support.call_agents import ScriptedTriage, detail, proceed, the_facts, wants
from support.calls import CallTest
from support.gateway import GuardedWorld

from deskagent.contracts import (
    Agent,
    CallContext,
    Decision,
    GoalEnd,
    GoalResult,
    HandoffReason,
    Outcome,
    Slot,
    TicketRef,
    TriageRequest,
)
from deskagent.contracts.enums import BlockReason
from deskagent.orchestration.call_work import reason_for
from deskagent.orchestration.team import CallAgents, CallSetup
from deskagent.ports import AgentPorts, Blocked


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


class TriageLosingTheRecords(ScriptedTriage):
    """Reads the ticket each time it is asked. The desk's records go down after the first."""

    def __init__(self, world: GuardedWorld, ports: AgentPorts, *decisions: Decision) -> None:
        super().__init__(*decisions)
        self._world, self._ports = world, ports

    async def decide(self, request: TriageRequest) -> Decision:
        asking = CallContext(call_id=self._world.call_id, client=Agent.TRIAGE)
        await self._ports.tickets.ticket(asking, TicketRef("IT-1001"))
        self._world.persistence.failed("step")
        return await super().decide(request)


async def test_call_gives_no_status_from_a_ticket_it_read_before_the_records_went_down() -> None:
    better = the_facts({"resource": detail("RES-1")}, revision=2)
    call = CallTest(steps=[GoalResult(end=GoalEnd.REACHED, facts=better)])
    make = call.team._make

    def agents(setup: CallSetup) -> CallAgents:
        ports = setup.ports_for(Agent.TRIAGE)
        losing = TriageLosingTheRecords(call.world, ports, wants(Slot.RESOURCE), proceed(None))
        return replace(make(setup), triage=losing)

    call.team._make = agents

    assert (await call.work()).outcome is Outcome.SECURE_HANDOFF
