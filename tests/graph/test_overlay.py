import asyncio
from collections.abc import Awaitable, Callable

import pytest
from support.faults import Faulty
from support.gateway import GuardedWorld, blocked
from support.world import ANA

from deskagent.contracts import (
    Agent,
    BlockReason,
    CallContext,
    CallId,
    EmployeeId,
    RecordKind,
    TicketRef,
)
from deskagent.graph.overlay import Overlays
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.ports import AgentPorts, Blocked, CallNotActive, ServiceUnreachable

CALL = CallId("CALL-APP")
TRIAGE = CallContext(call_id=CALL, client=Agent.TRIAGE)
REF = TicketRef("IT-1001")


class Seen:
    """The reads that really happened."""

    def __init__(self) -> None:
        self.reads: list[tuple[Agent, RecordKind, str | None]] = []

    async def __call__(self, reader: Agent, record: RecordKind, record_id: str | None) -> None:
        self.reads.append((reader, record, record_id))


def keeping_overlays() -> Overlays:
    """While the desk's records are up."""
    return Overlays(PersistenceReport("memory"))


async def reading(overlays: Overlays, seen: Seen, *faults: Exception | None):
    world = await GuardedWorld().started()
    ports = world.ports(Agent.TRIAGE)
    tickets = Faulty(ports.tickets, ticket=list(faults))
    overlay = overlays.open(CALL, seen)
    return overlay, overlay.over(
        type(ports)(**{**vars(ports), "tickets": tickets})  # one port that can fail
    )


async def test_overlay_a_record_read_twice_is_read_once() -> None:
    seen = Seen()
    _, ports = await reading(keeping_overlays(), seen)

    first = await ports.tickets.ticket(TRIAGE, REF)
    second = await ports.tickets.ticket(TRIAGE, REF)

    assert (first == second, seen.reads) == (True, [(Agent.TRIAGE, RecordKind.TICKET, REF)])


async def test_overlay_a_failed_read_is_not_remembered() -> None:
    _, ports = await reading(keeping_overlays(), Seen(), ServiceUnreachable(), None)
    with pytest.raises(ServiceUnreachable):
        await ports.tickets.ticket(TRIAGE, REF)

    assert (await ports.tickets.ticket(TRIAGE, REF)).ticket_ref == REF


async def test_overlay_after_a_write_reads_tickets_again() -> None:
    seen = Seen()
    overlay, ports = await reading(keeping_overlays(), seen)
    await ports.tickets.ticket(TRIAGE, REF)

    overlay.records_changed()
    await ports.tickets.ticket(TRIAGE, REF)

    assert len(seen.reads) == 2


async def test_overlay_after_a_write_keeps_what_a_write_cannot_change() -> None:
    seen = Seen()
    overlay, ports = await reading(keeping_overlays(), seen)
    await ports.personal.entitlements(TRIAGE, EmployeeId(ANA))

    overlay.records_changed()
    await ports.personal.entitlements(TRIAGE, EmployeeId(ANA))

    assert seen.reads == [(Agent.TRIAGE, RecordKind.ENTITLEMENTS, None)]


async def test_overlay_once_forgotten_reads_everything_again() -> None:
    seen = Seen()
    overlay, ports = await reading(keeping_overlays(), seen)
    await ports.personal.entitlements(TRIAGE, EmployeeId(ANA))

    overlay.forget()
    await ports.personal.entitlements(TRIAGE, EmployeeId(ANA))

    assert len(seen.reads) == 2


async def test_overlay_gives_the_critic_what_triage_read() -> None:
    seen = Seen()
    _, ports = await reading(keeping_overlays(), seen)
    await ports.tickets.ticket(TRIAGE, REF)

    await ports.tickets.ticket(CallContext(call_id=CALL, client=Agent.CRITIC), REF)

    assert seen.reads == [(Agent.TRIAGE, RecordKind.TICKET, REF)]


async def test_overlay_another_call_is_refused_a_remembered_record() -> None:
    _, ports = await reading(keeping_overlays(), Seen())
    await ports.tickets.ticket(TRIAGE, REF)

    with pytest.raises(Blocked) as stopped:
        await ports.tickets.ticket(
            CallContext(call_id=CallId("CALL-PUSH"), client=Agent.TRIAGE), REF
        )

    assert stopped.value.reason is BlockReason.WRONG_CALL


async def test_overlay_once_discarded_answers_nothing() -> None:
    overlays = keeping_overlays()
    _, ports = await reading(overlays, Seen())
    await ports.tickets.ticket(TRIAGE, REF)

    overlays.discard(CALL)

    with pytest.raises(CallNotActive):
        await ports.tickets.ticket(TRIAGE, REF)


async def test_overlay_a_read_that_lands_after_the_discard_is_not_kept() -> None:
    overlays = keeping_overlays()
    landed = asyncio.Event()

    class Slow(Seen):
        async def __call__(self, reader: Agent, record: RecordKind, record_id: str | None) -> None:
            await landed.wait()

    overlay, ports = await reading(overlays, Slow())
    under_way = asyncio.create_task(ports.tickets.ticket(TRIAGE, REF))
    await asyncio.sleep(0)
    overlays.discard(CALL)
    landed.set()
    await under_way

    assert overlay.size == 0


def test_overlays_know_which_calls_are_open() -> None:
    overlays = keeping_overlays()
    overlays.open(CALL, Seen())
    overlays.open(CallId("CALL-PUSH"), Seen())

    overlays.discard(CALL)

    assert overlays.open_calls == frozenset({"CALL-PUSH"})


def test_overlays_open_a_call_once() -> None:
    overlays = keeping_overlays()
    overlays.open(CALL, Seen())

    with pytest.raises(ValueError):
        overlays.open(CALL, Seen())


async def test_overlay_remembers_every_kind_of_private_record() -> None:
    seen = Seen()
    _, ports = await reading(keeping_overlays(), seen)
    ana = EmployeeId(ANA)
    for _ in range(2):
        await ports.directory.employee(TRIAGE, ana)
        await ports.directory.find_by_number(TRIAGE, "E10001")
        await ports.directory.search_by_name(TRIAGE, "Ana")
        await ports.tickets.routing(TRIAGE, REF)
        await ports.tickets.tickets_for(TRIAGE, ana)
        await ports.personal.devices(TRIAGE, ana)
        await ports.incidents.incidents(TRIAGE)
        await ports.incidents.incident(TRIAGE, "INC-100")

    assert [read[1:] for read in seen.reads] == [
        (RecordKind.EMPLOYEE, None),
        (RecordKind.EMPLOYEE, None),
        (RecordKind.EMPLOYEE, None),
        (RecordKind.ROUTING, REF),
        (RecordKind.TICKET, None),
        (RecordKind.DEVICES, None),
        (RecordKind.INCIDENT, None),
        (RecordKind.INCIDENT, "INC-100"),
    ]


async def test_overlays_two_calls_under_way_never_see_each_others_records() -> None:
    """The same question on two calls, asked in turns, each answered from its own service."""
    overlays = keeping_overlays()
    push = CallId("CALL-PUSH")

    class Reader:
        def __init__(self, whose: str) -> None:
            self.whose = whose

        async def tickets_for(self, *_: object) -> tuple[str]:
            await asyncio.sleep(0)  # let the other call in between
            return (self.whose,)

    async def ask(call: CallId, whose: str) -> list[tuple[str]]:
        ports = (await GuardedWorld().started()).ports(Agent.TRIAGE)
        fields = {**vars(ports), "tickets": Reader(whose)}
        reader = overlays.open(call, Seen()).over(type(ports)(**fields)).tickets
        asking = CallContext(call_id=call, client=Agent.TRIAGE)
        return [await reader.tickets_for(asking, EmployeeId(ANA)) for _ in range(3)]

    ours, theirs = await asyncio.gather(ask(CALL, "ours"), ask(push, "theirs"))

    assert (ours, theirs) == ([("ours",)] * 3, [("theirs",)] * 3)


# While the desk cannot keep a history. The gateway decides then, as it does for a first read.

Read = Callable[[AgentPorts], Awaitable[object]]
PRIVATE: dict[str, Read] = {
    "ticket": lambda ports: ports.tickets.ticket(TRIAGE, REF),
    "routing": lambda ports: ports.tickets.routing(TRIAGE, REF),
    "tickets_for": lambda ports: ports.tickets.tickets_for(TRIAGE, EmployeeId(ANA)),
    "entitlements": lambda ports: ports.personal.entitlements(TRIAGE, EmployeeId(ANA)),
    "devices": lambda ports: ports.personal.devices(TRIAGE, EmployeeId(ANA)),
}


NOT_PRIVATE: dict[str, Read] = {
    "incidents": lambda ports: ports.incidents.incidents(TRIAGE),
    "employee": lambda ports: ports.directory.employee(TRIAGE, EmployeeId(ANA)),
}


async def remembering(read: Read) -> tuple[GuardedWorld, AgentPorts]:
    """A call that has already read this record, through the gateway."""
    world = await GuardedWorld().started()
    ports = Overlays(world.persistence).open(CALL, Seen()).over(world.ports(Agent.TRIAGE))
    await read(ports)
    return world, ports


@pytest.mark.parametrize("read", PRIVATE.values(), ids=PRIVATE)
async def test_overlay_a_remembered_private_record_is_blocked_while_no_history_is_kept(
    read: Read,
) -> None:
    world, ports = await remembering(read)
    world.persistence.failed("step")

    assert await blocked(read(ports)) is BlockReason.CANNOT_KEEP_RECORDS


async def test_overlay_what_is_not_private_is_still_answered_while_no_history_is_kept() -> None:
    async def read(ports: AgentPorts) -> object:
        return await ports.incidents.incidents(TRIAGE)

    world, ports = await remembering(read)
    before = await read(ports)
    world.persistence.failed("step")

    assert await read(ports) == before


async def test_overlay_serves_a_remembered_record_once_a_history_is_kept_again() -> None:
    world, ports = await remembering(PRIVATE["ticket"])
    world.persistence.failed("step")
    await blocked(PRIVATE["ticket"](ports))
    world.persistence.answered()
    before = len(world.desk.requests)

    await PRIVATE["ticket"](ports)

    assert len(world.desk.requests) == before


@pytest.mark.parametrize(
    ("read", "private"),
    [*((read, True) for read in PRIVATE.values()), *((r, False) for r in NOT_PRIVATE.values())],
    ids=[*PRIVATE, *NOT_PRIVATE],
)
async def test_overlay_knows_whether_anything_private_was_read(read: Read, private: bool) -> None:
    overlay, ports = await reading(keeping_overlays(), Seen())

    await read(ports)

    assert overlay.read_private is private


async def test_overlay_still_knows_that_after_a_write() -> None:
    overlay, ports = await reading(keeping_overlays(), Seen())
    await PRIVATE["ticket"](ports)

    overlay.records_changed()

    assert overlay.read_private is True
