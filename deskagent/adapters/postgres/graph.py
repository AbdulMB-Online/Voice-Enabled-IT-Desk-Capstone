"""The reference graph as nodes and edges, for one run."""

from collections.abc import Iterator
from typing import TypeVar

from deskagent.adapters.postgres.database import Connection, Database
from deskagent.contracts import (
    Article,
    ArticleId,
    Building,
    BuildingId,
    Component,
    ComponentId,
    Contract,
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

RecordT = TypeVar("RecordT", bound=Contract)
Node = tuple[str, str]  # kind and ID
Edge = tuple[str, str, str]  # relation, and the kind and ID of the target

_ROUTING: Node = ("routing", "all")

# A site saved without its buildings keeps the ones it had.
_SAVE_NODE = """
INSERT INTO graph_node (run_id, kind, id, record) VALUES (%s, %s, %s, %s::jsonb)
ON CONFLICT (run_id, kind, id) DO UPDATE SET record = CASE
    WHEN excluded.kind = 'site' AND excluded.record -> 'buildings' = '[]'::jsonb
    THEN excluded.record || jsonb_build_object('buildings', graph_node.record -> 'buildings')
    ELSE excluded.record
END"""

_FORGET_EDGES = "DELETE FROM graph_edge WHERE run_id = %s AND source_kind = %s AND source_id = %s"

_SAVE_EDGE = """
INSERT INTO graph_edge (run_id, source_kind, source_id, relation, target_kind, target_id)
VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING"""

_READ_NODE = "SELECT record::text FROM graph_node WHERE run_id = %s AND kind = %s AND id = %s"

_READ_KIND = "SELECT record::text FROM graph_node WHERE run_id = %s AND kind = %s"

# UNION drops a component already reached, so parts that depend on each other end the walk.
_DEPENDENCIES = """
WITH RECURSIVE reached (id) AS (
    SELECT target_id FROM graph_edge
    WHERE run_id = %(run)s AND source_kind = 'service' AND source_id = %(service)s
        AND relation = 'depends_on'
    UNION
    SELECT edge.target_id FROM reached
    JOIN graph_edge AS edge ON edge.run_id = %(run)s AND edge.source_kind = 'component'
        AND edge.source_id = reached.id AND edge.relation = 'depends_on'
)
SELECT reached.id, node.id IS NULL
FROM reached LEFT JOIN graph_node AS node
    ON node.run_id = %(run)s AND node.kind = 'component' AND node.id = reached.id"""


def node_of(record: GraphRecord) -> Node:
    match record:
        case Site():
            return "site", record.site_id
        case Building():
            return "building", record.building_id
        case Component():
            return "component", record.component_id
        case Service():
            return "service", record.service_id
        case Resource():
            return "resource", record.resource_id
        case Article():
            return "article", record.kb_id
        case RoutingTargets():
            return _ROUTING
        case _:
            raise TypeError("the graph holds reference records only")


def edges_of(record: GraphRecord) -> Iterator[Edge]:
    if isinstance(record, Service | Component):
        yield from (("depends_on", "component", part) for part in record.depends_on)
        yield "owned_by", "group", record.owner_group
    if isinstance(record, Component):
        yield from (("serves", "site", site) for site in record.sites)
    if isinstance(record, Building):
        yield "in_site", "site", record.site_id
    if isinstance(record, Resource):
        yield "part_of", "service", record.service_id
    if isinstance(record, Article):
        yield "guides", "service", record.service_id


class PostgresGraph:
    def __init__(self, database: Database, run_id: str) -> None:
        self._database = database
        self._run_id = run_id

    async def save(self, *records: GraphRecord) -> None:
        nodes = [(node_of(record), record) for record in records]  # refused before any is saved
        # One order for every call, or two that save the same records could block each other.
        nodes.sort(key=lambda held: held[0])

        async def work(connection: Connection) -> None:
            for node, record in nodes:
                await self._save(connection, node, record)

        # None, because a copy that was not kept is no gap in the history: the service has it.
        await self._database.run(None, work)

    async def _save(self, connection: Connection, node: Node, record: GraphRecord) -> None:
        source = (self._run_id, *node)
        await connection.execute(_SAVE_NODE, (*source, record.model_dump_json(by_alias=True)))
        await connection.execute(_FORGET_EDGES, source)
        for edge in edges_of(record):
            await connection.execute(_SAVE_EDGE, (*source, *edge))

    async def site(self, site_id: SiteId) -> Site | None:
        return await self._read(Site, "site", site_id)

    async def building(self, building_id: BuildingId) -> Building | None:
        return await self._read(Building, "building", building_id)

    async def component(self, component_id: ComponentId) -> Component | None:
        return await self._read(Component, "component", component_id)

    async def service(self, service_id: ServiceId) -> Service | None:
        return await self._read(Service, "service", service_id)

    async def services(self) -> tuple[Service, ...]:
        async def work(connection: Connection) -> list[tuple[str]]:
            return await (
                await connection.execute(_READ_KIND, (self._run_id, "service"))
            ).fetchall()

        rows = await self._database.run(None, work)
        found = [Service.model_validate_json(record) for (record,) in rows]
        # Sorted here, because the database's own order for text depends on its locale.
        return tuple(sorted(found, key=lambda each: (each.name, each.service_id)))

    async def resource(self, resource_id: ResourceId) -> Resource | None:
        return await self._read(Resource, "resource", resource_id)

    async def article(self, article_id: ArticleId) -> Article | None:
        return await self._read(Article, "article", article_id)

    async def routing_targets(self) -> RoutingTargets | None:
        return await self._read(RoutingTargets, *_ROUTING)

    async def dependencies(self, service_id: ServiceId) -> Dependencies:
        wanted = {"run": self._run_id, "service": service_id}

        async def work(connection: Connection) -> list[tuple[str, bool]]:
            found = await connection.execute(_READ_NODE, (self._run_id, "service", service_id))
            if await found.fetchone() is None:
                raise NotFound
            return await (await connection.execute(_DEPENDENCIES, wanted)).fetchall()

        reached = await self._database.run(None, work)
        return Dependencies(
            components=frozenset(ComponentId(part) for part, _ in reached),
            missing=frozenset(ComponentId(part) for part, missing in reached if missing),
        )

    async def _read(self, shape: type[RecordT], kind: str, key: str) -> RecordT | None:
        async def work(connection: Connection) -> tuple[str] | None:
            found = await connection.execute(_READ_NODE, (self._run_id, kind, key))
            row: tuple[str] | None = await found.fetchone()
            return row

        row = await self._database.run(None, work)
        return None if row is None else shape.model_validate_json(row[0])
