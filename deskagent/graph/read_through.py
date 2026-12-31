"""Reads a reference record from the service once in a run, and from the graph after that.

It sits below the guard gateway, so every check still applies. Searches always go to the service,
because the records held cannot show that a search is complete. While the graph's store is down,
everything comes from the service. Decisions: docs/adr/VOI-9-database.md.
"""

from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import replace
from typing import TypeVar

from deskagent.contracts import (
    Article,
    ArticleId,
    ArticleSummary,
    Building,
    BuildingId,
    Component,
    ComponentId,
    Dependencies,
    GraphTrace,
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
from deskagent.observability.tracer import Tracer
from deskagent.ports import (
    CatalogReader,
    GraphReader,
    GraphRecord,
    GraphWriter,
    KnowledgeReader,
    NotFound,
    ServicePorts,
    StoreUnavailable,
)

RecordT = TypeVar("RecordT", Site, Building, Component, Service, Resource, Article, RoutingTargets)


def read_through(
    service: ServicePorts, graph: GraphReader, writer: GraphWriter, tracer: Tracer
) -> ServicePorts:
    """The same ports, which now remember reference records."""
    held = _Held(graph, writer, tracer)
    return replace(
        service,
        catalog=_Catalog(service.catalog, held),
        knowledge=_Knowledge(service.knowledge, held),
    )


class _Held:
    """The graph, whose store may be down at any time."""

    def __init__(self, graph: GraphReader, writer: GraphWriter, tracer: Tracer) -> None:
        self.graph = graph
        self.writer = writer
        self.tracer = tracer

    async def recall(
        self,
        context: RequestContext,
        operation: str,
        record_id: str | None,
        held: Callable[[], Awaitable[RecordT | None]],
        read: Callable[[], Awaitable[RecordT]],
    ) -> RecordT:
        began = self.tracer.now()
        with suppress(StoreUnavailable):
            record = await held()
            if record is not None:
                answered = GraphTrace(operation=operation, record_id=record_id)
                await self.tracer.record(context, answered, began=began)
                return record
        record = await read()
        await self.keep(record)
        return record

    async def keep(self, *records: GraphRecord) -> None:
        if not records:
            return
        with suppress(StoreUnavailable):  # the service is only asked again
            await self.writer.save(*records)


class _Catalog:
    def __init__(self, reader: CatalogReader, held: _Held) -> None:
        self._reader = reader
        self._held = held

    async def sites(self, context: RequestContext) -> tuple[Site, ...]:
        """Not kept: these are listed without their buildings."""
        return await self._reader.sites(context)

    async def site(self, context: RequestContext, site_id: SiteId) -> Site:
        return await self._held.recall(
            context,
            "site",
            site_id,
            lambda: self._held.graph.site(site_id),
            lambda: self._reader.site(context, site_id),
        )

    async def search_buildings(self, context: RequestContext, name: str) -> tuple[Building, ...]:
        found = await self._reader.search_buildings(context, name)
        await self._held.keep(*found)
        return found

    async def building(self, context: RequestContext, building_id: BuildingId) -> Building:
        return await self._held.recall(
            context,
            "building",
            building_id,
            lambda: self._held.graph.building(building_id),
            lambda: self._reader.building(context, building_id),
        )

    async def search_services(self, context: RequestContext, name: str) -> ServiceMatches:
        found = await self._reader.search_services(context, name)
        await self._held.keep(*found.results)
        return found

    async def service(self, context: RequestContext, service_id: ServiceId) -> Service:
        return await self._held.recall(
            context,
            "service",
            service_id,
            lambda: self._held.graph.service(service_id),
            lambda: self._reader.service(context, service_id),
        )

    async def known_services(self, context: RequestContext) -> tuple[Service, ...]:
        with suppress(StoreUnavailable):
            return await self._held.graph.services()
        return ()

    async def component(self, context: RequestContext, component_id: ComponentId) -> Component:
        return await self._held.recall(
            context,
            "component",
            component_id,
            lambda: self._held.graph.component(component_id),
            lambda: self._reader.component(context, component_id),
        )

    async def dependencies(self, context: RequestContext, service_id: ServiceId) -> Dependencies:
        try:
            return await self._query(context, service_id)
        except StoreUnavailable:
            return await self._reader.dependencies(context, service_id)

    async def _query(self, context: RequestContext, service_id: ServiceId) -> Dependencies:
        """Asks the graph, and loads what it lacks until only parts with no record are missing.

        A part that could not be kept would look like one with no record, so then this raises
        StoreUnavailable.
        """
        graph, writer = self._held.graph, self._held.writer
        no_record: set[ComponentId] = set()
        while True:
            began = self._held.tracer.now()
            try:
                found = await graph.dependencies(service_id)
            except NotFound:
                await writer.save(await self._reader.service(context, service_id))
                continue
            to_load = found.missing - no_record
            if not to_load:
                break
            for part in sorted(to_load):
                try:
                    component = await self._reader.component(context, part)
                except NotFound:
                    no_record.add(part)
                else:
                    await writer.save(component)
        answered = GraphTrace(
            operation="dependencies",
            record_id=service_id,
            reached=tuple(sorted(found.components)),
        )
        await self._held.tracer.record(context, answered, began=began)
        return found

    async def search_resources(self, context: RequestContext, name: str) -> ResourceMatches:
        found = await self._reader.search_resources(context, name)
        await self._held.keep(*found.results)
        return found

    async def resource(self, context: RequestContext, resource_id: ResourceId) -> Resource:
        return await self._held.recall(
            context,
            "resource",
            resource_id,
            lambda: self._held.graph.resource(resource_id),
            lambda: self._reader.resource(context, resource_id),
        )

    async def routing_targets(self, context: RequestContext) -> RoutingTargets:
        return await self._held.recall(
            context,
            "routing_targets",
            None,
            self._held.graph.routing_targets,
            lambda: self._reader.routing_targets(context),
        )


class _Knowledge:
    def __init__(self, reader: KnowledgeReader, held: _Held) -> None:
        self._reader = reader
        self._held = held

    async def articles(
        self, context: RequestContext, service_id: ServiceId
    ) -> tuple[ArticleSummary, ...]:
        return await self._reader.articles(context, service_id)

    async def article(self, context: RequestContext, article_id: ArticleId) -> Article:
        return await self._held.recall(
            context,
            "article",
            article_id,
            lambda: self._held.graph.article(article_id),
            lambda: self._reader.article(context, article_id),
        )
