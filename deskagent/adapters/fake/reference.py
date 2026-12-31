"""The records anyone in the app may read: directory, catalog, knowledge and policies."""

from collections.abc import Iterable
from typing import Protocol, TypeVar

from deskagent.adapters.dependency_walk import walk
from deskagent.adapters.fake.desk import FakeDesk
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
    Policy,
    PolicyId,
    PolicySummary,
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
from deskagent.ports import InvalidRequest, NotFound

MAX_RESULTS = 10
SHORTEST_SEARCH = 3


class Named(Protocol):
    @property
    def name(self) -> str: ...


NamedT = TypeVar("NamedT", bound=Named)
RecordT = TypeVar("RecordT")


def _by_id(records: Iterable[RecordT], attribute: str, key: str) -> RecordT:
    for record in records:
        if getattr(record, attribute) == key:
            return record
    raise NotFound


def _search(records: Iterable[NamedT], name: str) -> list[NamedT]:
    wanted = name.strip().lower()
    if len(wanted) < SHORTEST_SEARCH:
        raise InvalidRequest
    return [record for record in records if wanted in record.name.lower()]


class FakeDirectory:
    def __init__(self, desk: FakeDesk) -> None:
        self._desk = desk

    async def find_by_number(
        self, context: RequestContext, number: EmployeeNumber
    ) -> Employee | None:
        self._desk.seen(context)
        wanted = number.strip().upper()
        wanted = wanted if wanted.startswith("E") else f"E{wanted}"
        return next(
            (e for e in self._desk.world.employees if e.employee_number.upper() == wanted), None
        )

    async def search_by_name(self, context: RequestContext, name: str) -> EmployeeMatches:
        self._desk.seen(context)
        found = _search(self._desk.world.employees, name)
        return EmployeeMatches(
            results=tuple(found[:MAX_RESULTS]), truncated=len(found) > MAX_RESULTS
        )

    async def employee(self, context: RequestContext, employee_id: EmployeeId) -> Employee:
        self._desk.seen(context)
        return self._desk.employee(employee_id)


class FakeCatalog:
    def __init__(self, desk: FakeDesk) -> None:
        self._desk = desk

    async def sites(self, context: RequestContext) -> tuple[Site, ...]:
        self._desk.seen(context)
        return tuple(site.model_copy(update={"buildings": ()}) for site in self._desk.world.sites)

    async def site(self, context: RequestContext, site_id: SiteId) -> Site:
        self._desk.seen(context)
        site = _by_id(self._desk.world.sites, "site_id", site_id)
        buildings = tuple(b for b in self._desk.world.buildings if b.site_id == site_id)
        return site.model_copy(update={"buildings": buildings})

    async def search_buildings(self, context: RequestContext, name: str) -> tuple[Building, ...]:
        self._desk.seen(context)
        return tuple(_search(self._desk.world.buildings, name))

    async def building(self, context: RequestContext, building_id: BuildingId) -> Building:
        self._desk.seen(context)
        return _by_id(self._desk.world.buildings, "building_id", building_id)

    async def search_services(self, context: RequestContext, name: str) -> ServiceMatches:
        self._desk.seen(context)
        found = _search(self._desk.world.services, name)
        return ServiceMatches(
            results=tuple(found[:MAX_RESULTS]), truncated=len(found) > MAX_RESULTS
        )

    async def service(self, context: RequestContext, service_id: ServiceId) -> Service:
        self._desk.seen(context)
        return _by_id(self._desk.world.services, "service_id", service_id)

    async def known_services(self, context: RequestContext) -> tuple[Service, ...]:
        return ()  # as the real one

    async def component(self, context: RequestContext, component_id: ComponentId) -> Component:
        self._desk.seen(context)
        return _by_id(self._desk.world.components, "component_id", component_id)

    async def dependencies(self, context: RequestContext, service_id: ServiceId) -> Dependencies:
        service = await self.service(context, service_id)
        return await walk(service, lambda part: self.component(context, part))

    async def search_resources(self, context: RequestContext, name: str) -> ResourceMatches:
        self._desk.seen(context)
        found = _search(self._desk.world.resources, name)
        return ResourceMatches(
            results=tuple(found[:MAX_RESULTS]), truncated=len(found) > MAX_RESULTS
        )

    async def resource(self, context: RequestContext, resource_id: ResourceId) -> Resource:
        self._desk.seen(context)
        return _by_id(self._desk.world.resources, "resource_id", resource_id)

    async def routing_targets(self, context: RequestContext) -> RoutingTargets:
        self._desk.seen(context)
        return RoutingTargets(groups=self._desk.world.groups, queues=self._desk.world.queues)


class FakeKnowledge:
    def __init__(self, desk: FakeDesk) -> None:
        self._desk = desk

    async def articles(
        self, context: RequestContext, service_id: ServiceId
    ) -> tuple[ArticleSummary, ...]:
        self._desk.seen(context)
        if all(service.service_id != service_id for service in self._desk.world.services):
            raise InvalidRequest
        return tuple(
            ArticleSummary.model_validate(article.model_dump(), extra="ignore")
            for article in self._desk.world.articles
            if article.service_id == service_id
        )

    async def article(self, context: RequestContext, article_id: ArticleId) -> Article:
        self._desk.seen(context)
        return _by_id(self._desk.world.articles, "kb_id", article_id)


class FakePolicy:
    def __init__(self, desk: FakeDesk) -> None:
        self._desk = desk

    async def policies(self, context: RequestContext) -> tuple[PolicySummary, ...]:
        self._desk.seen(context)
        return tuple(
            PolicySummary(policy_id=p.policy_id, title=p.text.splitlines()[0].lstrip("# "))
            for p in sorted(self._desk.world.policies, key=lambda p: p.policy_id)
        )

    async def policy(self, context: RequestContext, policy_id: PolicyId) -> Policy:
        self._desk.seen(context)
        return _by_id(self._desk.world.policies, "policy_id", policy_id)
