from deskagent.adapters.memory.outage import Outage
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
from deskagent.ports import GraphRecord, NotFound


class MemoryGraph:
    def __init__(self, outage: Outage) -> None:
        self._outage = outage
        self._sites: dict[SiteId, Site] = {}
        self._buildings: dict[BuildingId, Building] = {}
        self._components: dict[ComponentId, Component] = {}
        self._services: dict[ServiceId, Service] = {}
        self._resources: dict[ResourceId, Resource] = {}
        self._articles: dict[ArticleId, Article] = {}
        self._targets: RoutingTargets | None = None

    async def save(self, *records: GraphRecord) -> None:
        self._outage.check()
        for record in records:
            self._save(record)

    def _save(self, record: GraphRecord) -> None:
        match record:
            case Site():
                self._save_site(record)
            case Building():
                self._buildings[record.building_id] = record
            case Component():
                self._components[record.component_id] = record
            case Service():
                self._services[record.service_id] = record
            case Resource():
                self._resources[record.resource_id] = record
            case Article():
                self._articles[record.kb_id] = record
            case RoutingTargets():
                self._targets = record
            case _:
                raise TypeError("the graph holds reference records only")

    def _save_site(self, site: Site) -> None:
        held = self._sites.get(site.site_id)
        if held is not None and not site.buildings:
            site = site.model_copy(update={"buildings": held.buildings})
        self._sites[site.site_id] = site

    async def site(self, site_id: SiteId) -> Site | None:
        self._outage.check()
        return self._sites.get(site_id)

    async def building(self, building_id: BuildingId) -> Building | None:
        self._outage.check()
        return self._buildings.get(building_id)

    async def component(self, component_id: ComponentId) -> Component | None:
        self._outage.check()
        return self._components.get(component_id)

    async def service(self, service_id: ServiceId) -> Service | None:
        self._outage.check()
        return self._services.get(service_id)

    async def services(self) -> tuple[Service, ...]:
        self._outage.check()
        return tuple(sorted(self._services.values(), key=lambda each: (each.name, each.service_id)))

    async def resource(self, resource_id: ResourceId) -> Resource | None:
        self._outage.check()
        return self._resources.get(resource_id)

    async def article(self, article_id: ArticleId) -> Article | None:
        self._outage.check()
        return self._articles.get(article_id)

    async def routing_targets(self) -> RoutingTargets | None:
        self._outage.check()
        return self._targets

    async def dependencies(self, service_id: ServiceId) -> Dependencies:
        self._outage.check()
        service = self._services.get(service_id)
        if service is None:
            raise NotFound
        reached: set[ComponentId] = set()
        waiting = list(service.depends_on)
        while waiting:
            component_id = waiting.pop()
            if component_id in reached:
                continue
            reached.add(component_id)
            component = self._components.get(component_id)
            if component is not None:
                waiting.extend(component.depends_on)
        return Dependencies(
            components=frozenset(reached), missing=frozenset(reached - self._components.keys())
        )
