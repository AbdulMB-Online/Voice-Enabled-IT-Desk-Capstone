"""Tells the voice line each name the desk looks up, so that it is recognized when spoken."""

from collections.abc import Iterable
from contextlib import suppress

from deskagent.contracts import (
    Building,
    BuildingId,
    Component,
    ComponentId,
    Dependencies,
    RequestContext,
    Resource,
    ResourceId,
    ResourceMatches,
    RoutingTargets,
    Service,
    ServiceId,
    ServiceMatches,
    Site,
    SiteId,
)
from deskagent.ports import CatalogReader, PortError, VoiceLine


async def read_places(catalog: CatalogReader, context: RequestContext) -> None:
    """Every site and building, for their names. They are only hints, so a failure is let go."""
    with suppress(PortError):
        for site in await catalog.sites(context):
            await catalog.site(context, site.site_id)


class NamingCatalog:
    def __init__(self, catalog: CatalogReader, voice: VoiceLine) -> None:
        self._catalog = catalog
        self._voice = voice

    async def sites(self, context: RequestContext) -> tuple[Site, ...]:
        found = await self._catalog.sites(context)
        await self._named(found)
        return found

    async def site(self, context: RequestContext, site_id: SiteId) -> Site:
        found = await self._catalog.site(context, site_id)
        await self._named([found, *found.buildings])
        return found

    async def search_buildings(self, context: RequestContext, name: str) -> tuple[Building, ...]:
        found = await self._catalog.search_buildings(context, name)
        await self._named(found)
        return found

    async def building(self, context: RequestContext, building_id: BuildingId) -> Building:
        found = await self._catalog.building(context, building_id)
        await self._named([found])
        return found

    async def search_services(self, context: RequestContext, name: str) -> ServiceMatches:
        found = await self._catalog.search_services(context, name)
        await self._named(found.results)
        return found

    async def service(self, context: RequestContext, service_id: ServiceId) -> Service:
        found = await self._catalog.service(context, service_id)
        await self._named([found])
        return found

    async def known_services(self, context: RequestContext) -> tuple[Service, ...]:
        return await self._catalog.known_services(context)  # named when they were found

    async def component(self, context: RequestContext, component_id: ComponentId) -> Component:
        return await self._catalog.component(context, component_id)

    async def dependencies(self, context: RequestContext, service_id: ServiceId) -> Dependencies:
        return await self._catalog.dependencies(context, service_id)

    async def search_resources(self, context: RequestContext, name: str) -> ResourceMatches:
        found = await self._catalog.search_resources(context, name)
        await self._named(found.results)
        return found

    async def resource(self, context: RequestContext, resource_id: ResourceId) -> Resource:
        found = await self._catalog.resource(context, resource_id)
        await self._named([found])
        return found

    async def routing_targets(self, context: RequestContext) -> RoutingTargets:
        return await self._catalog.routing_targets(context)

    async def _named(self, found: Iterable[Building | Resource | Service | Site]) -> None:
        await self._voice.expect([record.name for record in found])
