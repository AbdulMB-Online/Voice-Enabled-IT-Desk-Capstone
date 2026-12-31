"""The records anyone in the app may read: directory, catalog, knowledge and policies."""

from deskagent.adapters.dependency_walk import walk
from deskagent.adapters.mock_service.client import ServiceClient
from deskagent.contracts import (
    Article,
    ArticleId,
    ArticleSummary,
    Building,
    BuildingId,
    Component,
    ComponentId,
    Dependencies,
    Employee,
    EmployeeId,
    EmployeeMatches,
    EmployeeNumber,
    Group,
    GroupId,
    Policy,
    PolicyId,
    PolicySummary,
    Queue,
    QueueId,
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
from deskagent.contracts.service_records import Record


class _Sites(Record):
    sites: tuple[Site, ...]


class _Buildings(Record):
    results: tuple[Building, ...]


class _Targets(Record):
    groups: dict[GroupId, str]
    queues: dict[QueueId, str]


class _Articles(Record):
    articles: tuple[ArticleSummary, ...]


class _Policies(Record):
    policies: tuple[PolicySummary, ...]


class ServiceDirectory:
    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    async def find_by_number(
        self, context: RequestContext, number: EmployeeNumber
    ) -> Employee | None:
        found = await self._client.get(
            context, EmployeeMatches, "directory", "employees", query={"number": number}
        )
        return next(iter(found.results), None)

    async def search_by_name(self, context: RequestContext, name: str) -> EmployeeMatches:
        return await self._client.get(
            context, EmployeeMatches, "directory", "employees", query={"name": name}
        )

    async def employee(self, context: RequestContext, employee_id: EmployeeId) -> Employee:
        return await self._client.get(context, Employee, "directory", "employees", employee_id)


class ServiceCatalog:
    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    async def sites(self, context: RequestContext) -> tuple[Site, ...]:
        return (await self._client.get(context, _Sites, "sites")).sites

    async def site(self, context: RequestContext, site_id: SiteId) -> Site:
        return await self._client.get(context, Site, "sites", site_id)

    async def search_buildings(self, context: RequestContext, name: str) -> tuple[Building, ...]:
        found = await self._client.get(context, _Buildings, "buildings", query={"name": name})
        return found.results

    async def building(self, context: RequestContext, building_id: BuildingId) -> Building:
        return await self._client.get(context, Building, "buildings", building_id)

    async def search_services(self, context: RequestContext, name: str) -> ServiceMatches:
        return await self._client.get(context, ServiceMatches, "services", query={"name": name})

    async def service(self, context: RequestContext, service_id: ServiceId) -> Service:
        return await self._client.get(context, Service, "services", service_id)

    async def known_services(self, context: RequestContext) -> tuple[Service, ...]:
        return ()  # the service keeps no such list. What was found is kept in the graph

    async def component(self, context: RequestContext, component_id: ComponentId) -> Component:
        return await self._client.get(context, Component, "components", component_id)

    async def dependencies(self, context: RequestContext, service_id: ServiceId) -> Dependencies:
        service = await self.service(context, service_id)
        return await walk(service, lambda part: self.component(context, part))

    async def search_resources(self, context: RequestContext, name: str) -> ResourceMatches:
        return await self._client.get(context, ResourceMatches, "resources", query={"name": name})

    async def resource(self, context: RequestContext, resource_id: ResourceId) -> Resource:
        return await self._client.get(context, Resource, "resources", resource_id)

    async def routing_targets(self, context: RequestContext) -> RoutingTargets:
        found = await self._client.get(context, _Targets, "groups")
        return RoutingTargets(
            groups=tuple(Group(group_id=key, name=name) for key, name in found.groups.items()),
            queues=tuple(Queue(queue_id=key, name=name) for key, name in found.queues.items()),
        )


class ServiceKnowledge:
    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    async def articles(
        self, context: RequestContext, service_id: ServiceId
    ) -> tuple[ArticleSummary, ...]:
        found = await self._client.get(context, _Articles, "kb", query={"service": service_id})
        return found.articles

    async def article(self, context: RequestContext, article_id: ArticleId) -> Article:
        return await self._client.get(context, Article, "kb", article_id)


class ServicePolicy:
    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    async def policies(self, context: RequestContext) -> tuple[PolicySummary, ...]:
        return (await self._client.get(context, _Policies, "policies")).policies

    async def policy(self, context: RequestContext, policy_id: PolicyId) -> Policy:
        return await self._client.get(context, Policy, "policies", policy_id)
