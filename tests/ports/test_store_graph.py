import pytest
from support.stores import StoreHarness
from support.world import ANA, small_dataset

from deskagent.contracts import (
    Article,
    Building,
    Component,
    ComponentId,
    Contract,
    Dependencies,
    Employee,
    Resource,
    RoutingTargets,
    Service,
    ServiceId,
    Site,
    SiteId,
)
from deskagent.ports import NotFound, StoreUnavailable

DATA = small_dataset()
SERVICE = Service.model_validate(DATA["services"]["SVC-1"])
BUILDING = Building.model_validate(DATA["buildings"]["BLD-1"])
BARE_SITE = Site.model_validate(DATA["sites"]["SITE-1"])


def component(ref: str, *depends_on: str) -> Component:
    return Component.model_validate(
        {**DATA["components"]["CMP-1"], "component_id": ref, "depends_on": depends_on}
    )


@pytest.mark.parametrize(
    ("read", "key", "record"),
    [
        ("service", "SVC-1", SERVICE),
        ("building", "BLD-1", BUILDING),
        ("component", "CMP-1", component("CMP-1")),
        ("resource", "RES-1", Resource.model_validate(DATA["resources"]["RES-1"])),
        ("article", "KB-1", Article.model_validate(DATA["articles"]["KB-1"])),
        ("site", "SITE-1", BARE_SITE),
    ],
)
async def test_graph_returns_a_saved_record(
    stores: StoreHarness, read: str, key: str, record: Contract
) -> None:
    await stores.ports.graph_writes.save(record)

    assert await getattr(stores.ports.graph, read)(key) == record


@pytest.mark.parametrize(
    "read", ["service", "building", "component", "resource", "article", "site"]
)
async def test_graph_answers_nothing_for_a_record_not_loaded_yet(
    stores: StoreHarness, read: str
) -> None:
    assert await getattr(stores.ports.graph, read)("NONE-1") is None


async def test_graph_lists_the_services_loaded_so_far_by_name(stores: StoreHarness) -> None:
    earlier = SERVICE.model_copy(update={"service_id": "SVC-2", "name": "Badge Print"})
    await stores.ports.graph_writes.save(SERVICE, BUILDING, earlier)

    assert await stores.ports.graph.services() == (earlier, SERVICE)


async def test_graph_with_no_service_loaded_lists_none(stores: StoreHarness) -> None:
    assert await stores.ports.graph.services() == ()


async def test_graph_replaces_a_record_saved_again(stores: StoreHarness) -> None:
    renamed = SERVICE.model_copy(update={"name": "Workspaces"})

    await stores.ports.graph_writes.save(SERVICE, renamed)

    assert await stores.ports.graph.service(SERVICE.service_id) == renamed


async def test_graph_keeps_a_sites_buildings_when_the_site_is_saved_without_them(
    stores: StoreHarness,
) -> None:
    full = BARE_SITE.model_copy(update={"buildings": (BUILDING,)})

    await stores.ports.graph_writes.save(full, BARE_SITE)

    assert await stores.ports.graph.site(SiteId("SITE-1")) == full


async def test_graph_returns_the_saved_groups_and_queues(stores: StoreHarness) -> None:
    targets = RoutingTargets(groups=(), queues=())
    await stores.ports.graph_writes.save(targets)

    assert await stores.ports.graph.routing_targets() == targets


async def test_graph_refuses_a_private_record(stores: StoreHarness) -> None:
    person = Employee.model_validate(DATA["employees"][ANA])

    with pytest.raises(TypeError):
        await stores.ports.graph_writes.save(person)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("components", "reached", "missing"),
    [
        ([component("CMP-2", "CMP-1"), component("CMP-1")], {"CMP-1", "CMP-2"}, set()),
        ([component("CMP-2", "CMP-1"), component("CMP-1", "CMP-2")], {"CMP-1", "CMP-2"}, set()),
        ([component("CMP-2", "CMP-1")], {"CMP-1", "CMP-2"}, {"CMP-1"}),
        ([], {"CMP-2"}, {"CMP-2"}),
    ],
    ids=["chain", "cycle", "part not loaded", "nothing loaded"],
)
async def test_dependencies_follow_the_chain_and_name_what_is_not_loaded(
    stores: StoreHarness, components: list[Component], reached: set[str], missing: set[str]
) -> None:
    await stores.ports.graph_writes.save(SERVICE, *components)

    found = await stores.ports.graph.dependencies(SERVICE.service_id)

    assert found == Dependencies(
        components=frozenset(map(ComponentId, reached)),
        missing=frozenset(map(ComponentId, missing)),
    )


async def test_dependencies_of_a_service_not_loaded_raise_not_found(stores: StoreHarness) -> None:
    with pytest.raises(NotFound):
        await stores.ports.graph.dependencies(ServiceId("SVC-9"))


async def test_graph_that_is_down_raises_store_unavailable(stores: StoreHarness) -> None:
    stores.go_down()

    with pytest.raises(StoreUnavailable):
        await stores.ports.graph.service(SERVICE.service_id)
