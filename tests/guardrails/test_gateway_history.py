"""Nothing private is read or written while the desk cannot keep a history of it."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace

import pytest
from support.gateway import NOTE, GuardedWorld, PausingJournal, blocked, question
from support.world import ANA, BEN

from deskagent.contracts import (
    Agent,
    BlockReason,
    EmployeeId,
    HandoffReason,
    InformTurn,
    QueueId,
    Slot,
    TicketRef,
)

Request = Callable[[GuardedWorld], Awaitable[object]]
TICKET = TicketRef("IT-1001")


def _of(agent: Agent, port: str, read: str, *asked_for: object) -> Request:
    def request(world: GuardedWorld) -> Awaitable[object]:
        return getattr(getattr(world.ports(agent), port), read)(world.context(agent), *asked_for)

    return request


PRIVATE: dict[str, Request] = {
    "ticket": _of(Agent.TRIAGE, "tickets", "ticket", TICKET),
    "routing": _of(Agent.TRIAGE, "tickets", "routing", TICKET),
    "tickets_for": _of(Agent.TRIAGE, "tickets", "tickets_for", EmployeeId(ANA)),
    "entitlements": _of(Agent.TRIAGE, "personal", "entitlements", EmployeeId(ANA)),
    "devices": _of(Agent.TRIAGE, "personal", "devices", EmployeeId(ANA)),
    "read back a ticket": lambda world: world.ports(Agent.CONVERSATION).lookup.may_read_back(
        Slot.TICKET_REF, "IT-1001"
    ),
    "ask for a yes": lambda world: world.ports(Agent.CONVERSATION).line.say(
        question(NOTE), about=NOTE
    ),
}


async def signed_in(call: str = "CALL-APP") -> GuardedWorld:
    return await GuardedWorld(call).started()


@pytest.mark.parametrize("request_", PRIVATE.values(), ids=PRIVATE)
async def test_gateway_blocks_private_work_while_no_history_is_kept(request_: Request) -> None:
    world = await signed_in()
    world.persistence.failed("step")

    assert await blocked(request_(world)) is BlockReason.CANNOT_KEEP_RECORDS


@pytest.mark.parametrize("request_", PRIVATE.values(), ids=PRIVATE)
async def test_gateway_asks_the_service_for_nothing_private_meanwhile(request_: Request) -> None:
    world = await signed_in()
    before = len(world.desk.requests)
    world.persistence.failed("step")

    await blocked(request_(world))

    assert len(world.desk.requests) == before


async def test_gateway_reads_back_no_ticket_when_the_history_stops_as_it_is_checked() -> None:
    world = await signed_in()
    routing = world.service.tickets.routing

    async def then_the_history_stops(*asked: object) -> object:
        found = await routing(*asked)
        world.persistence.failed("trace")
        return found

    world.service.tickets.routing = then_the_history_stops

    assert await blocked(PRIVATE["read back a ticket"](world)) is BlockReason.CANNOT_KEEP_RECORDS


async def test_gateway_does_not_read_a_delegates_tickets_meanwhile() -> None:
    world = await signed_in("CALL-DELEGATE")
    world.persistence.failed("step")

    tickets = world.ports(Agent.TRIAGE).tickets
    read = tickets.tickets_for(world.context(Agent.TRIAGE), EmployeeId(ANA))

    assert await blocked(read) is BlockReason.CANNOT_KEEP_RECORDS


async def test_gateway_still_refuses_somebody_elses_record_for_that_reason() -> None:
    world = await signed_in()
    world.persistence.failed("step")

    devices = world.ports(Agent.TRIAGE).personal.devices(
        world.context(Agent.TRIAGE), EmployeeId(BEN)
    )

    assert await blocked(devices) is BlockReason.NOT_AUTHORIZED


async def test_gateway_does_not_send_a_write_while_no_history_is_kept() -> None:
    world = await signed_in()
    proposal = await world.approved()
    world.persistence.failed("step")

    await blocked(world.ports(Agent.TICKET).writes.write(proposal))

    assert world.desk.writes == []


async def test_gateway_does_not_send_a_write_when_the_history_stops_as_it_is_journalled() -> None:
    world = await signed_in()
    world.stores = replace(world.stores, journal=PausingJournal())
    world.connect()
    await world.ports(Agent.ORCHESTRATOR).line.start()
    proposal = await world.approved()

    reason = await _stopped_while_journalling(world, proposal)

    assert (reason, world.desk.writes) == (BlockReason.CANNOT_KEEP_RECORDS, [])


async def test_gateway_sends_the_write_once_a_history_is_kept_again() -> None:
    world = await signed_in()
    proposal = await world.approved()
    world.persistence.failed("step")
    await blocked(world.ports(Agent.TICKET).writes.write(proposal))
    world.persistence.answered()

    await world.ports(Agent.TICKET).writes.write(proposal)

    assert [write.target for write in world.desk.writes] == ["IT-1001"]


async def test_gateway_still_hands_off_while_no_history_is_kept() -> None:
    world = await signed_in()
    world.persistence.failed("step")

    await world.ports(Agent.ORCHESTRATOR).writes.hand_off(
        QueueId("Q-APP-FOLLOWUP"), HandoffReason.DEPENDENCY_DOWN
    )

    assert [write.kind.value for write in world.desk.writes] == ["handoff"]


@pytest.mark.parametrize(
    "request_",
    [
        _of(Agent.TRIAGE, "catalog", "site", "SITE-1"),
        _of(Agent.TRIAGE, "directory", "employee", ANA),
        _of(Agent.TRIAGE, "incidents", "incidents"),
        lambda world: world.ports(Agent.CONVERSATION).line.say(InformTurn(say="One moment.")),
    ],
    ids=["catalog", "directory", "incidents", "speaking"],
)
async def test_gateway_still_does_what_is_not_private_meanwhile(request_: Request) -> None:
    world = await signed_in()
    world.answers()
    world.persistence.failed("step")

    assert await request_(world)


async def _stopped_while_journalling(world: GuardedWorld, proposal: object) -> BlockReason:
    journal = world.stores.journal

    async def the_history_stops() -> None:
        await journal.reached.wait()
        world.persistence.failed("trace")
        journal.go_on.set()

    stopping = asyncio.create_task(the_history_stops())
    reason = await blocked(world.ports(Agent.TICKET).writes.write(proposal))
    await stopping
    return reason
