import pytest
from support.harness import Harness

from deskagent.contracts import (
    Agent,
    BuildingId,
    ComponentId,
    Dependencies,
    RequestContext,
    ResourceId,
    ServiceId,
    SiteId,
)
from deskagent.ports import InvalidRequest, NotFound

CTX = RequestContext(client=Agent.TRIAGE)


@pytest.mark.parametrize(
    ("read", "key", "name"),
    [
        ("site", "SITE-1", "Harbor Point"),
        ("building", "BLD-1", "North Tower"),
        ("service", "SVC-1", "Project Workspaces"),
        ("component", "CMP-2", "Storage Array"),
        ("resource", "RES-1", "Larch Field"),
    ],
)
async def test_catalog_reads_a_record_by_id(
    harness: Harness, read: str, key: str, name: str
) -> None:
    record = await getattr(harness.ports.catalog, read)(CTX, key)

    assert record.name == name


@pytest.mark.parametrize("read", ["site", "building", "service", "component", "resource"])
async def test_catalog_raises_not_found_for_an_unknown_id(harness: Harness, read: str) -> None:
    with pytest.raises(NotFound):
        await getattr(harness.ports.catalog, read)(CTX, "NONE-1")


async def test_catalog_site_lists_its_buildings(harness: Harness) -> None:
    site = await harness.ports.catalog.site(CTX, SiteId("SITE-1"))

    assert [building.building_id for building in site.buildings] == [BuildingId("BLD-1")]


async def test_catalog_lists_every_site(harness: Harness) -> None:
    sites = await harness.ports.catalog.sites(CTX)

    assert [site.site_id for site in sites] == ["SITE-1"]


async def test_catalog_knows_no_service_that_was_not_found(harness: Harness) -> None:
    """The service has no list of them, so one it was not asked about cannot be known."""
    found = await harness.ports.catalog.search_services(CTX, "Project")

    known = await harness.ports.catalog.known_services(CTX)

    assert set(known) <= set(found.results)


async def test_catalog_component_lists_what_it_depends_on(harness: Harness) -> None:
    component = await harness.ports.catalog.component(CTX, ComponentId("CMP-2"))

    assert component.depends_on == ("CMP-1",)


async def test_catalog_dependencies_follow_the_chain(harness: Harness) -> None:
    found = await harness.ports.catalog.dependencies(CTX, ServiceId("SVC-1"))

    assert found == Dependencies(
        components=frozenset({ComponentId("CMP-1"), ComponentId("CMP-2")}), missing=frozenset()
    )


async def test_catalog_dependencies_name_a_component_that_cannot_be_found(
    harness: Harness,
) -> None:
    found = await harness.ports.catalog.dependencies(CTX, ServiceId("SVC-GAP"))

    assert found == Dependencies(
        components=frozenset({ComponentId("CMP-1"), ComponentId("CMP-GONE")}),
        missing=frozenset({ComponentId("CMP-GONE")}),
    )


async def test_catalog_dependencies_stop_at_a_cycle(harness: Harness) -> None:
    found = await harness.ports.catalog.dependencies(CTX, ServiceId("SVC-LOOP"))

    assert found.components == {"CMP-X", "CMP-Y"}


async def test_catalog_dependencies_of_an_unknown_service_raise_not_found(
    harness: Harness,
) -> None:
    with pytest.raises(NotFound):
        await harness.ports.catalog.dependencies(CTX, ServiceId("NONE-1"))


async def test_catalog_searches_buildings_by_name(harness: Harness) -> None:
    buildings = await harness.ports.catalog.search_buildings(CTX, "north")

    assert [building.building_id for building in buildings] == ["BLD-1"]


async def test_catalog_searches_services_by_name(harness: Harness) -> None:
    matches = await harness.ports.catalog.search_services(CTX, "workspaces")

    assert [service.service_id for service in matches.results] == [ServiceId("SVC-1")]


async def test_catalog_searches_resources_by_name(harness: Harness) -> None:
    matches = await harness.ports.catalog.search_resources(CTX, "larch")

    assert [resource.resource_id for resource in matches.results] == [ResourceId("RES-1")]


@pytest.mark.parametrize("search", ["search_buildings", "search_services", "search_resources"])
async def test_catalog_refuses_a_search_that_is_too_short(harness: Harness, search: str) -> None:
    with pytest.raises(InvalidRequest):
        await getattr(harness.ports.catalog, search)(CTX, "no")


async def test_catalog_lists_the_groups_and_queues(harness: Harness) -> None:
    routing = await harness.ports.catalog.routing_targets(CTX)

    assert [queue.queue_id for queue in routing.queues] == ["Q-APP-FOLLOWUP"]
