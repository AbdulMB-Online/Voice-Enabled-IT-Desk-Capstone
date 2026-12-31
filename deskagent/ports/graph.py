"""Reference records the desk has loaded, and what each service depends on.

Nothing private belongs here, and nothing live such as an incident. None means not loaded
yet, not that the record does not exist.
"""

from typing import Protocol, TypeAlias

from deskagent.contracts import (
    Article,
    ArticleId,
    Building,
    BuildingId,
    Component,
    ComponentId,
    Dependencies,
    Resource,
    ResourceId,
    RoutingTargets,
    Service,
    ServiceId,
    Site,
    SiteId,
)

GraphRecord: TypeAlias = Site | Building | Component | Service | Resource | Article | RoutingTargets


class GraphReader(Protocol):
    async def site(self, site_id: SiteId) -> Site | None: ...

    async def building(self, building_id: BuildingId) -> Building | None: ...

    async def component(self, component_id: ComponentId) -> Component | None: ...

    async def service(self, service_id: ServiceId) -> Service | None: ...

    async def services(self) -> tuple[Service, ...]:
        """Every service loaded so far, by name."""
        ...

    async def resource(self, resource_id: ResourceId) -> Resource | None: ...

    async def article(self, article_id: ArticleId) -> Article | None: ...

    async def routing_targets(self) -> RoutingTargets | None: ...

    async def dependencies(self, service_id: ServiceId) -> Dependencies:
        """Raises NotFound when the service is not loaded."""
        ...


class GraphWriter(Protocol):
    async def save(self, *records: GraphRecord) -> None:
        """Replaces a record saved before. A site saved without buildings keeps the ones it had."""
        ...
