"""The readers an agent is given. Each checks first, then asks the service."""

from collections.abc import Awaitable, Callable
from typing import TypeVar

from deskagent.contracts import (
    Agent,
    Article,
    ArticleId,
    ArticleSummary,
    Building,
    BuildingId,
    CallContext,
    Component,
    ComponentId,
    Dependencies,
    Device,
    Employee,
    EmployeeId,
    EmployeeMatches,
    EmployeeNumber,
    Entitlement,
    Incident,
    IncidentFilter,
    IncidentRef,
    IncidentSummary,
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
    Ticket,
    TicketRef,
    TicketRouting,
)
from deskagent.domain.permissions import Operation
from deskagent.guardrails.call_guard import CallGuard, values_in

ResultT = TypeVar("ResultT")


class _Reader:
    def __init__(self, guard: CallGuard, agent: Agent) -> None:
        self._guard = guard
        self._agent = agent

    async def _read(
        self,
        operation: Operation,
        given: RequestContext,
        read: Callable[[CallContext], Awaitable[ResultT]],
        *asked_for: str,
        require: Callable[[CallContext], Awaitable[None]] | None = None,
        learn: bool = True,
    ) -> ResultT:
        async with self._guard.allow(self._agent, operation):
            context = self._guard.context(self._agent, given)
            self._guard.outgoing.refuse_secrets(asked_for)
            if require is not None:
                await require(context)
            result = await read(context)
            if learn:
                self._guard.outgoing.learn_records(*values_in(result))
            return result


class GuardedReference(_Reader):
    """The directory, the catalog, the articles and the policies."""

    async def find_by_number(
        self, context: RequestContext, number: EmployeeNumber
    ) -> Employee | None:
        reader = self._guard.service.directory
        return await self._reference(context, lambda c: reader.find_by_number(c, number), number)

    async def search_by_name(self, context: RequestContext, name: str) -> EmployeeMatches:
        reader = self._guard.service.directory
        return await self._reference(context, lambda c: reader.search_by_name(c, name), name)

    async def employee(self, context: RequestContext, employee_id: EmployeeId) -> Employee:
        reader = self._guard.service.directory
        return await self._reference(
            context, lambda c: reader.employee(c, employee_id), employee_id
        )

    async def sites(self, context: RequestContext) -> tuple[Site, ...]:
        return await self._reference(context, self._guard.service.catalog.sites)

    async def site(self, context: RequestContext, site_id: SiteId) -> Site:
        reader = self._guard.service.catalog
        return await self._reference(context, lambda c: reader.site(c, site_id), site_id)

    async def search_buildings(self, context: RequestContext, name: str) -> tuple[Building, ...]:
        reader = self._guard.service.catalog
        return await self._reference(context, lambda c: reader.search_buildings(c, name), name)

    async def building(self, context: RequestContext, building_id: BuildingId) -> Building:
        reader = self._guard.service.catalog
        return await self._reference(
            context, lambda c: reader.building(c, building_id), building_id
        )

    async def search_services(self, context: RequestContext, name: str) -> ServiceMatches:
        reader = self._guard.service.catalog
        return await self._reference(context, lambda c: reader.search_services(c, name), name)

    async def service(self, context: RequestContext, service_id: ServiceId) -> Service:
        reader = self._guard.service.catalog
        return await self._reference(context, lambda c: reader.service(c, service_id), service_id)

    async def known_services(self, context: RequestContext) -> tuple[Service, ...]:
        """Learnt from nothing: the caller has not been matched with any of them yet."""
        read = self._guard.service.catalog.known_services
        return await self._read(Operation.READ_REFERENCE, context, read, learn=False)

    async def component(self, context: RequestContext, component_id: ComponentId) -> Component:
        reader = self._guard.service.catalog
        return await self._reference(
            context, lambda c: reader.component(c, component_id), component_id
        )

    async def dependencies(self, context: RequestContext, service_id: ServiceId) -> Dependencies:
        reader = self._guard.service.catalog
        return await self._reference(
            context, lambda c: reader.dependencies(c, service_id), service_id
        )

    async def search_resources(self, context: RequestContext, name: str) -> ResourceMatches:
        reader = self._guard.service.catalog
        return await self._reference(context, lambda c: reader.search_resources(c, name), name)

    async def resource(self, context: RequestContext, resource_id: ResourceId) -> Resource:
        reader = self._guard.service.catalog
        return await self._reference(
            context, lambda c: reader.resource(c, resource_id), resource_id
        )

    async def routing_targets(self, context: RequestContext) -> RoutingTargets:
        return await self._reference(context, self._guard.service.catalog.routing_targets)

    async def articles(
        self, context: RequestContext, service_id: ServiceId
    ) -> tuple[ArticleSummary, ...]:
        reader = self._guard.service.knowledge
        return await self._reference(context, lambda c: reader.articles(c, service_id), service_id)

    async def article(self, context: RequestContext, article_id: ArticleId) -> Article:
        reader = self._guard.service.knowledge
        return await self._reference(context, lambda c: reader.article(c, article_id), article_id)

    # Policy text is full of numbers that are not about this call, so none become known.

    async def policies(self, context: RequestContext) -> tuple[PolicySummary, ...]:
        read = self._guard.service.policy.policies
        return await self._read(Operation.READ_REFERENCE, context, read, learn=False)

    async def policy(self, context: RequestContext, policy_id: PolicyId) -> Policy:
        reader = self._guard.service.policy
        return await self._read(
            Operation.READ_REFERENCE,
            context,
            lambda c: reader.policy(c, policy_id),
            policy_id,
            learn=False,
        )

    async def _reference(
        self,
        context: RequestContext,
        read: Callable[[CallContext], Awaitable[ResultT]],
        *asked_for: str,
    ) -> ResultT:
        return await self._read(Operation.READ_REFERENCE, context, read, *asked_for)


class GuardedIncidents(_Reader):
    async def incidents(
        self, context: CallContext, status: IncidentFilter = IncidentFilter.OPEN
    ) -> tuple[IncidentSummary, ...]:
        reader = self._guard.service.incidents
        return await self._read(
            Operation.READ_INCIDENTS, context, lambda c: reader.incidents(c, status)
        )

    async def incident(self, context: CallContext, ref: IncidentRef) -> Incident:
        reader = self._guard.service.incidents
        return await self._read(
            Operation.READ_INCIDENTS, context, lambda c: reader.incident(c, ref), ref
        )


class GuardedTickets(_Reader):
    """The requester is checked before the ticket is asked for, so no refusal is recorded."""

    async def routing(self, context: CallContext, ref: TicketRef) -> TicketRouting:
        reader = self._guard.service.tickets
        return await self._read(
            Operation.READ_TICKETS,
            context,
            lambda c: reader.routing(c, ref),
            ref,
            require=lambda c: self._guard.require_ticket(c, ref),
        )

    async def ticket(self, context: CallContext, ref: TicketRef) -> Ticket:
        reader = self._guard.service.tickets
        return await self._read(
            Operation.READ_TICKETS,
            context,
            lambda c: reader.ticket(c, ref),
            ref,
            require=lambda c: self._guard.require_ticket(c, ref),
        )

    async def tickets_for(
        self, context: CallContext, requester_id: EmployeeId
    ) -> tuple[Ticket, ...]:
        reader = self._guard.service.tickets
        return await self._read(
            Operation.READ_TICKETS,
            context,
            lambda c: reader.tickets_for(c, requester_id),
            requester_id,
            require=lambda c: self._guard.require_requester(c, requester_id),
        )


class GuardedPersonal(_Reader):
    async def entitlements(
        self, context: CallContext, employee_id: EmployeeId
    ) -> tuple[Entitlement, ...]:
        reader = self._guard.service.personal
        return await self._own(context, lambda c: reader.entitlements(c, employee_id), employee_id)

    async def devices(self, context: CallContext, employee_id: EmployeeId) -> tuple[Device, ...]:
        reader = self._guard.service.personal
        return await self._own(context, lambda c: reader.devices(c, employee_id), employee_id)

    async def _own(
        self,
        context: CallContext,
        read: Callable[[CallContext], Awaitable[ResultT]],
        employee_id: EmployeeId,
    ) -> ResultT:
        async def require(_: CallContext) -> None:
            self._guard.require_own(employee_id)

        return await self._read(
            Operation.READ_PERSONAL, context, read, employee_id, require=require
        )
