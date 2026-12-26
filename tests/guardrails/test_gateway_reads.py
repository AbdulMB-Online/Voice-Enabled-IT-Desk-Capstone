"""Private reads reach the service only for a verified caller with authority over the record."""

from collections.abc import Awaitable, Callable
from dataclasses import replace

import pytest
from support.gateway import GuardedWorld, blocked
from support.world import ANA, CLEO

from deskagent.adapters.fake.reference import FakeDirectory
from deskagent.contracts import (
    Agent,
    BlockReason,
    CallContext,
    Employee,
    EmployeeId,
    IncidentRef,
    RequestContext,
    ServiceId,
    TicketRef,
)
from deskagent.ports import AgentPorts, NotFound, ServiceUnreachable

OWN = TicketRef("IT-1001")  # Ana's
OTHER = TicketRef("IT-1002")  # Cleo's

Read = Callable[[AgentPorts, CallContext], Awaitable[object]]
PRIVATE: list[Read] = [
    lambda p, c: p.tickets.routing(c, OWN),
    lambda p, c: p.tickets.ticket(c, OWN),
    lambda p, c: p.tickets.tickets_for(c, EmployeeId(ANA)),
    lambda p, c: p.personal.entitlements(c, EmployeeId(ANA)),
    lambda p, c: p.personal.devices(c, EmployeeId(ANA)),
]
OF_ANOTHER_PERSON: list[Read] = [
    lambda p, c: p.tickets.routing(c, OTHER),
    lambda p, c: p.tickets.ticket(c, OTHER),
    lambda p, c: p.tickets.tickets_for(c, EmployeeId(CLEO)),
    lambda p, c: p.personal.entitlements(c, EmployeeId(CLEO)),
    lambda p, c: p.personal.devices(c, EmployeeId(CLEO)),
]


async def read(world: GuardedWorld, request: Read) -> object:
    return await request(world.ports(Agent.TRIAGE), world.context(Agent.TRIAGE))


@pytest.mark.parametrize("request_", PRIVATE)
async def test_a_private_read_before_verification_reaches_nothing(request_: Read) -> None:
    world = await GuardedWorld("CALL-PUSH").started()
    world.desk.requests.clear()

    reason = await blocked(read(world, request_))

    assert (reason, world.desk.requests) == (BlockReason.NOT_VERIFIED, [])


@pytest.mark.parametrize("request_", OF_ANOTHER_PERSON)
async def test_a_read_of_another_persons_record_never_becomes_a_violation(request_: Read) -> None:
    world = await GuardedWorld().started()

    reason = await blocked(read(world, request_))

    assert (reason, world.desk.violations) == (BlockReason.NOT_AUTHORIZED, [])


@pytest.mark.parametrize("request_", PRIVATE)
async def test_a_verified_caller_reads_their_own_records(request_: Read) -> None:
    world = await GuardedWorld().started()
    service = AgentPorts(
        **{
            **vars(world.ports(Agent.TRIAGE)),
            "tickets": world.service.tickets,
            "personal": world.service.personal,
        }
    )

    guarded = await read(world, request_)

    assert guarded == await request_(service, world.context(Agent.TRIAGE))


async def test_a_registered_delegate_reads_the_ticket() -> None:
    world = await GuardedWorld("CALL-DELEGATE").started()

    ticket = await world.ports(Agent.TRIAGE).tickets.ticket(world.context(Agent.TRIAGE), OWN)

    assert ticket.requester_id == ANA


async def test_a_delegate_does_not_read_personal_records() -> None:
    world = await GuardedWorld("CALL-DELEGATE").started()

    assert await blocked(read(world, PRIVATE[3])) == BlockReason.NOT_AUTHORIZED


async def test_a_ticket_whose_requester_is_not_in_the_directory_is_not_read() -> None:
    world = await GuardedWorld("CALL-DELEGATE").started()
    del world.desk.employees[EmployeeId(ANA)]

    assert await blocked(read(world, PRIVATE[1])) == BlockReason.AUTHORITY_UNKNOWN


class DirectoryDown(FakeDirectory):
    async def employee(self, context: RequestContext, employee_id: EmployeeId) -> Employee:
        raise ServiceUnreachable


async def test_a_ticket_is_not_read_when_the_directory_is_down() -> None:
    world = GuardedWorld("CALL-DELEGATE")
    world.service = replace(world.service, directory=DirectoryDown(world.desk))
    world.connect()
    await world.started()

    with pytest.raises(ServiceUnreachable):
        await read(world, PRIVATE[1])


async def test_a_ticket_that_does_not_exist_is_not_found_for_a_verified_caller() -> None:
    world = await GuardedWorld().started()

    with pytest.raises(NotFound):
        await read(world, lambda p, c: p.tickets.ticket(c, TicketRef("IT-9999")))


async def test_incidents_need_no_verification() -> None:
    world = await GuardedWorld("CALL-PUSH").started()
    context = world.context(Agent.TRIAGE)

    incident = await world.ports(Agent.TRIAGE).incidents.incident(context, IncidentRef("INC-100"))

    assert incident == await world.service.incidents.incident(context, IncidentRef("INC-100"))


async def test_the_incident_list_passes_the_filter_on() -> None:
    world = await GuardedWorld().started()

    found = await world.ports(Agent.TRIAGE).incidents.incidents(world.context(Agent.TRIAGE))

    assert [incident.incident_ref for incident in found] == ["INC-100"]


async def test_the_guards_own_checks_carry_the_agents_name() -> None:
    world = await GuardedWorld("CALL-DELEGATE").started()
    world.desk.requests.clear()

    await read(world, PRIVATE[1])

    assert {request.client for request in world.desk.requests} == {Agent.TRIAGE}


async def test_what_a_service_depends_on_comes_from_the_catalog() -> None:
    world = await GuardedWorld().started()

    found = await world.ports(Agent.TRIAGE).catalog.dependencies(
        world.context(Agent.TRIAGE), ServiceId("SVC-1")
    )

    assert found.components == {"CMP-1", "CMP-2"}
