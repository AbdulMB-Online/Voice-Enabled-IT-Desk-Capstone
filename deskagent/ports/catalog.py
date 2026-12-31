"""Sites, services, what they depend on, workspaces, and who work can be routed to."""

from typing import Protocol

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


class CatalogReader(Protocol):
    async def sites(self, context: RequestContext) -> tuple[Site, ...]: ...

    async def site(self, context: RequestContext, site_id: SiteId) -> Site: ...

    async def search_buildings(
        self, context: RequestContext, name: str
    ) -> tuple[Building, ...]: ...

    async def building(self, context: RequestContext, building_id: BuildingId) -> Building: ...

    async def search_services(self, context: RequestContext, name: str) -> ServiceMatches: ...

    async def service(self, context: RequestContext, service_id: ServiceId) -> Service: ...

    async def known_services(self, context: RequestContext) -> tuple[Service, ...]:
        """The services found so far in this run, by name. It never asks the service, which has
        no list of them, so an empty answer does not mean that there are none."""
        ...

    async def component(self, context: RequestContext, component_id: ComponentId) -> Component: ...

    async def dependencies(self, context: RequestContext, service_id: ServiceId) -> Dependencies:
        """Everything the service relies on. Missing names each part that has no record.

        Raises NotFound when there is no such service.
        """
        ...

    async def search_resources(self, context: RequestContext, name: str) -> ResourceMatches: ...

    async def resource(self, context: RequestContext, resource_id: ResourceId) -> Resource: ...

    async def routing_targets(self, context: RequestContext) -> RoutingTargets: ...
