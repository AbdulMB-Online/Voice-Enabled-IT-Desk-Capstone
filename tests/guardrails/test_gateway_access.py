"""Each agent acts only as itself, on its own call, and does only its own job."""

from collections.abc import Awaitable, Callable

import pytest
from support.gateway import NOTE, GuardedWorld, blocked, speech
from support.world import ANA

from deskagent.contracts import (
    Agent,
    ArticleId,
    BlockReason,
    BuildingId,
    CallContext,
    CallId,
    ComponentId,
    Confirmation,
    CriticVerdict,
    EmployeeId,
    EmployeeNumber,
    HandoffReason,
    IncidentRef,
    InformTurn,
    PolicyId,
    QueueId,
    RequestContext,
    ResourceId,
    ServiceId,
    SiteId,
    Slot,
    TicketRef,
)
from deskagent.domain.permissions import Operation, may
from deskagent.ports import AgentPorts

Request = Callable[[GuardedWorld, AgentPorts, CallContext], Awaitable[object]]

ANSWER = Confirmation(action_fingerprint=NOTE.fingerprint, facts_revision=1, agreed=False, turn=1)

REFERENCE: dict[str, Request] = {
    "find_by_number": lambda w, p, c: p.directory.find_by_number(c, EmployeeNumber("E10001")),
    "search_by_name": lambda w, p, c: p.directory.search_by_name(c, "Ana"),
    "employee": lambda w, p, c: p.directory.employee(c, EmployeeId(ANA)),
    "sites": lambda w, p, c: p.catalog.sites(c),
    "site": lambda w, p, c: p.catalog.site(c, SiteId("SITE-1")),
    "search_buildings": lambda w, p, c: p.catalog.search_buildings(c, "North"),
    "building": lambda w, p, c: p.catalog.building(c, BuildingId("BLD-1")),
    "search_services": lambda w, p, c: p.catalog.search_services(c, "Project"),
    "service": lambda w, p, c: p.catalog.service(c, ServiceId("SVC-1")),
    "component": lambda w, p, c: p.catalog.component(c, ComponentId("CMP-1")),
    "search_resources": lambda w, p, c: p.catalog.search_resources(c, "Larch"),
    "resource": lambda w, p, c: p.catalog.resource(c, ResourceId("RES-1")),
    "routing_targets": lambda w, p, c: p.catalog.routing_targets(c),
    "articles": lambda w, p, c: p.knowledge.articles(c, ServiceId("SVC-1")),
    "article": lambda w, p, c: p.knowledge.article(c, ArticleId("KB-1")),
    "policies": lambda w, p, c: p.policy.policies(c),
    "policy": lambda w, p, c: p.policy.policy(c, PolicyId("DESK-TEST-2026")),
}
OTHER: dict[Operation, list[Request]] = {
    Operation.READ_INCIDENTS: [
        lambda w, p, c: p.incidents.incidents(c),
        lambda w, p, c: p.incidents.incident(c, IncidentRef("INC-100")),
    ],
    Operation.READ_TICKETS: [
        lambda w, p, c: p.tickets.routing(c, TicketRef("IT-1001")),
        lambda w, p, c: p.tickets.ticket(c, TicketRef("IT-1001")),
        lambda w, p, c: p.tickets.tickets_for(c, EmployeeId(ANA)),
    ],
    Operation.READ_PERSONAL: [
        lambda w, p, c: p.personal.entitlements(c, EmployeeId(ANA)),
        lambda w, p, c: p.personal.devices(c, EmployeeId(ANA)),
    ],
    Operation.READ_CALL_STATUS: [lambda w, p, c: p.status.status()],
    Operation.CHECK_RECORD: [lambda w, p, c: p.lookup.may_read_back(Slot.EMPLOYEE_ID, "E10001")],
    Operation.VERIFY: [lambda w, p, c: p.identity.verify(c, EmployeeId(ANA))],
    Operation.START_CALL: [lambda w, p, c: p.line.start()],
    Operation.SPEAK: [lambda w, p, c: p.line.say(InformTurn(say="One moment."))],
    Operation.RECORD_ANSWERS: [
        lambda w, p, c: p.approvals.caller_answered(ANSWER),
    ],
    Operation.RECORD_VERDICT: [
        lambda w, p, c: p.approvals.critic_answered(
            w.proposal(),
            CriticVerdict(proposal_fingerprint=w.proposal().fingerprint, approved=True),
        )
    ],
    Operation.ADD_NOTE: [lambda w, p, c: p.writes.write(w.proposal())],
    Operation.HAND_OFF: [
        lambda w, p, c: p.writes.hand_off(QueueId("Q-APP-FOLLOWUP"), HandoffReason.CANNOT_DECIDE)
    ],
}
FORBIDDEN = [
    pytest.param(agent, operation, request, id=f"{agent}-{operation}-{place}")
    for operation, requests in OTHER.items()
    for place, request in enumerate(requests)
    for agent in Agent
    if not may(agent, operation)
]


@pytest.mark.parametrize(("agent", "operation", "request_"), FORBIDDEN)
async def test_an_agent_doing_another_agents_job_reaches_nothing(
    agent: Agent, operation: Operation, request_: Request
) -> None:
    world = GuardedWorld()

    reason = await blocked(request_(world, world.ports(agent), world.context(agent)))

    assert (reason, world.desk.requests) == (BlockReason.AGENT_NOT_ALLOWED, [])


async def test_a_block_is_traced_with_the_agent_the_operation_and_the_reason() -> None:
    world = GuardedWorld()

    await blocked(world.ports(Agent.CRITIC).line.start())

    assert await world.blocks() == [(Agent.CRITIC, "start_call", "agent_not_allowed")]


async def test_a_block_stands_when_it_cannot_be_traced() -> None:
    world = GuardedWorld()
    world.memory.go_down()

    assert await blocked(world.ports(Agent.CRITIC).line.start()) == BlockReason.AGENT_NOT_ALLOWED


@pytest.mark.parametrize("name", REFERENCE)
async def test_a_reference_read_gives_what_the_service_gives(name: str) -> None:
    world = await GuardedWorld().started()
    context = world.context(Agent.TRIAGE)
    direct = AgentPorts(**{**vars(world.ports(Agent.TRIAGE)), **reference_ports(world)})

    guarded = await REFERENCE[name](world, world.ports(Agent.TRIAGE), context)

    assert guarded == await REFERENCE[name](world, direct, context)


def reference_ports(world: GuardedWorld) -> dict[str, object]:
    names = ("directory", "catalog", "knowledge", "policy")
    return {name: getattr(world.service, name) for name in names}


@pytest.mark.parametrize("name", REFERENCE)
async def test_a_reference_read_in_another_agents_name_reaches_nothing(name: str) -> None:
    world = GuardedWorld()
    pretending = world.context(Agent.IDENTITY)

    reason = await blocked(REFERENCE[name](world, world.ports(Agent.TRIAGE), pretending))

    assert (reason, world.desk.requests) == (BlockReason.AGENT_NOT_ALLOWED, [])


async def test_a_read_for_another_call_reaches_nothing() -> None:
    world = GuardedWorld()
    other = CallContext(call_id=CallId("CALL-PUSH"), client=Agent.TRIAGE)

    reason = await blocked(world.ports(Agent.TRIAGE).tickets.ticket(other, NOTE.ticket_ref))

    assert (reason, world.desk.requests) == (BlockReason.WRONG_CALL, [])


async def test_a_reference_read_without_a_call_is_made_for_this_call() -> None:
    world = GuardedWorld()

    await world.ports(Agent.TRIAGE).catalog.sites(RequestContext(client=Agent.TRIAGE))

    assert [request.call_id for request in world.desk.requests] == [world.call_id]


async def test_a_call_cannot_be_opened_twice() -> None:
    world = GuardedWorld()

    with pytest.raises(ValueError, match="already open"):
        world.gateway.open(world.call_id)


async def test_a_search_for_a_suspected_secret_reaches_nothing() -> None:
    world = GuardedWorld()
    world.caller.opens_with(world.call_id, speech("my password is bluebird"))
    await world.started()
    world.desk.requests.clear()

    reason = await blocked(
        world.ports(Agent.TRIAGE).catalog.search_resources(world.context(Agent.TRIAGE), "bluebird")
    )

    assert (reason, world.desk.requests) == (BlockReason.SUSPECTED_SECRET, [])
