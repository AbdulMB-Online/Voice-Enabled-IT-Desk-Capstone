"""Reference records are read from the service once in a run, and from the graph after that."""

from collections.abc import Awaitable, Callable

import pytest
from support.gateway import STARTED
from support.loader import load_world
from support.world import small_dataset

from deskagent.adapters.clock import FixedClock
from deskagent.adapters.fake import FakeDesk, fake_ports
from deskagent.adapters.memory import MemoryStores
from deskagent.contracts import (
    Agent,
    ArticleId,
    CallContext,
    CallId,
    ComponentId,
    Dependencies,
    GraphTrace,
    ServiceId,
    TraceEvent,
)
from deskagent.graph.read_through import read_through
from deskagent.observability.tracer import Tracer
from deskagent.ports import NotFound, ServicePorts, StoreUnavailable

CTX = CallContext(call_id=CallId("CALL-APP"), client=Agent.TRIAGE)
Read = Callable[[ServicePorts], Awaitable[object]]

ONE_RECORD: dict[str, Read] = {
    "site": lambda ports: ports.catalog.site(CTX, "SITE-1"),
    "building": lambda ports: ports.catalog.building(CTX, "BLD-1"),
    "component": lambda ports: ports.catalog.component(CTX, "CMP-1"),
    "service": lambda ports: ports.catalog.service(CTX, "SVC-1"),
    "resource": lambda ports: ports.catalog.resource(CTX, "RES-1"),
    "routing_targets": lambda ports: ports.catalog.routing_targets(CTX),
    "article": lambda ports: ports.knowledge.article(CTX, "KB-1"),
}
ALWAYS_ASKED: dict[str, Read] = {
    "sites": lambda ports: ports.catalog.sites(CTX),
    "search_buildings": lambda ports: ports.catalog.search_buildings(CTX, "North Tower"),
    "search_services": lambda ports: ports.catalog.search_services(CTX, "Project"),
    "search_resources": lambda ports: ports.catalog.search_resources(CTX, "Larch"),
    "articles": lambda ports: ports.knowledge.articles(CTX, "SVC-1"),
}


class CachedWorld:
    def __init__(self) -> None:
        self.desk = FakeDesk(load_world(small_dataset()))
        self.memory = MemoryStores()
        self.stores = self.memory.ports()
        self.service = fake_ports(self.desk)
        tracer = Tracer(self.stores.traces, FixedClock(STARTED))
        self.ports = read_through(self.service, self.stores.graph, self.stores.graph_writes, tracer)

    @property
    def asked(self) -> int:
        """How many requests the service has had."""
        return len(self.desk.requests)

    async def traces(self) -> list[TraceEvent]:
        return list(await self.stores.trace_reads.all_events())


@pytest.fixture
def world() -> CachedWorld:
    return CachedWorld()


@pytest.mark.parametrize("read", ONE_RECORD.values(), ids=ONE_RECORD)
async def test_read_through_asks_the_service_once_for_a_record(
    world: CachedWorld, read: Read
) -> None:
    await read(world.ports)
    await read(world.ports)

    assert world.asked == 1


@pytest.mark.parametrize("read", ONE_RECORD.values(), ids=ONE_RECORD)
async def test_read_through_gives_the_same_record_from_the_graph(
    world: CachedWorld, read: Read
) -> None:
    first = await read(world.ports)

    assert await read(world.ports) == first


@pytest.mark.parametrize("read", ALWAYS_ASKED.values(), ids=ALWAYS_ASKED)
async def test_read_through_always_asks_the_service_for_a_list(
    world: CachedWorld, read: Read
) -> None:
    await read(world.ports)
    await read(world.ports)

    assert world.asked == 2


@pytest.mark.parametrize(
    ("search", "record"),
    [
        ("search_buildings", "building"),
        ("search_services", "service"),
        ("search_resources", "resource"),
    ],
)
async def test_read_through_keeps_the_records_a_search_found(
    world: CachedWorld, search: str, record: str
) -> None:
    await ALWAYS_ASKED[search](world.ports)

    await ONE_RECORD[record](world.ports)

    assert world.asked == 1


async def test_read_through_does_not_keep_a_site_listed_without_its_buildings(
    world: CachedWorld,
) -> None:
    await world.ports.catalog.sites(CTX)

    site = await world.ports.catalog.site(CTX, "SITE-1")

    assert [building.building_id for building in site.buildings] == ["BLD-1"]


async def test_read_through_asks_again_for_a_record_that_was_not_found(
    world: CachedWorld,
) -> None:
    for _ in range(2):
        with pytest.raises(NotFound):
            await world.ports.catalog.service(CTX, ServiceId("SVC-NONE"))

    assert world.asked == 2


async def test_read_through_traces_what_the_graph_answered(world: CachedWorld) -> None:
    await world.ports.knowledge.article(CTX, ArticleId("KB-1"))
    await world.ports.knowledge.article(CTX, ArticleId("KB-1"))

    assert await world.traces() == [
        TraceEvent(
            call_id=CTX.call_id,
            client=Agent.TRIAGE,
            at=STARTED,
            duration_ms=0,
            detail=GraphTrace(operation="article", record_id="KB-1"),
        )
    ]


@pytest.mark.parametrize("read", ONE_RECORD.values(), ids=ONE_RECORD)
async def test_read_through_asks_the_service_while_the_graph_is_down(
    world: CachedWorld, read: Read
) -> None:
    known = await read(world.ports)
    world.memory.go_down()

    assert await read(world.ports) == known


# What a service relies on


async def test_read_through_loads_the_parts_a_service_relies_on(world: CachedWorld) -> None:
    found = await world.ports.catalog.dependencies(CTX, ServiceId("SVC-1"))

    assert found == _parts("CMP-1", "CMP-2")


async def test_read_through_reads_each_part_once(world: CachedWorld) -> None:
    await world.ports.catalog.dependencies(CTX, ServiceId("SVC-1"))
    await world.ports.catalog.dependencies(CTX, ServiceId("SVC-1"))

    assert world.asked == 3  # the service and its two parts


async def test_read_through_names_a_part_that_has_no_record(world: CachedWorld) -> None:
    found = await world.ports.catalog.dependencies(CTX, ServiceId("SVC-GAP"))

    assert found.missing == {ComponentId("CMP-GONE")}


async def test_read_through_ends_when_parts_rely_on_each_other(world: CachedWorld) -> None:
    found = await world.ports.catalog.dependencies(CTX, ServiceId("SVC-LOOP"))

    assert found == _parts("CMP-X", "CMP-Y")


async def test_read_through_has_no_dependencies_for_an_unknown_service(
    world: CachedWorld,
) -> None:
    with pytest.raises(NotFound):
        await world.ports.catalog.dependencies(CTX, ServiceId("SVC-NONE"))


async def test_read_through_traces_every_part_a_query_reached(world: CachedWorld) -> None:
    await world.ports.catalog.dependencies(CTX, ServiceId("SVC-1"))

    details = [event.detail for event in await world.traces()]
    assert details == [
        GraphTrace(
            operation="dependencies",
            record_id="SVC-1",
            reached=(ComponentId("CMP-1"), ComponentId("CMP-2")),
        )
    ]


async def test_read_through_walks_the_service_while_the_graph_is_down(
    world: CachedWorld,
) -> None:
    world.memory.go_down()

    assert await world.ports.catalog.dependencies(CTX, ServiceId("SVC-1")) == _parts(
        "CMP-1", "CMP-2"
    )


async def test_read_through_never_calls_a_part_missing_because_it_could_not_be_kept(
    world: CachedWorld,
) -> None:
    ports = read_through(
        world.service,
        world.stores.graph,
        _KeepsServicesOnly(world.stores.graph_writes),
        Tracer(world.stores.traces, FixedClock(STARTED)),
    )

    assert await ports.catalog.dependencies(CTX, ServiceId("SVC-1")) == _parts("CMP-1", "CMP-2")


class _KeepsServicesOnly:
    """The database goes away after the service was saved."""

    def __init__(self, writer: object) -> None:
        self._writer = writer

    async def save(self, *records: object) -> None:
        if any(type(record).__name__ != "Service" for record in records):
            raise StoreUnavailable
        await self._writer.save(*records)


def _parts(*components: str) -> Dependencies:
    return Dependencies(components=frozenset(map(ComponentId, components)), missing=frozenset())


async def test_known_services_are_those_a_search_has_found(world: CachedWorld) -> None:
    await world.ports.catalog.search_services(CTX, "Project")

    known = await world.ports.catalog.known_services(CTX)

    assert [service.name for service in known] == ["Project Workspaces"]


async def test_known_services_never_ask_the_service(world: CachedWorld) -> None:
    """It has no bulk export, so what was not found yet is not looked for (decision 8)."""
    known = await world.ports.catalog.known_services(CTX)

    assert (known, world.asked) == ((), 0)


async def test_known_services_with_the_graph_down_are_none(world: CachedWorld) -> None:
    await world.ports.catalog.search_services(CTX, "Project")
    world.memory.go_down()

    assert await world.ports.catalog.known_services(CTX) == ()
