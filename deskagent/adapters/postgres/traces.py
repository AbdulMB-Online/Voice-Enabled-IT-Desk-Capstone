"""Traces of one run. Recording and reading use different logins, so they are different classes."""

from typing import Any
from uuid import UUID, uuid4

from deskagent.adapters.postgres.database import Connection, Database
from deskagent.contracts import CallId, TraceEvent
from deskagent.ports import MissedTrace

# No conflict target is named, because naming one needs the right to read the table.
_RECORD = """
INSERT INTO trace.event (event_id, run_id, call_id, event) VALUES (%s, %s, %s, %s::jsonb)
ON CONFLICT DO NOTHING"""

_OF_A_CALL = """
SELECT position, event::text FROM trace.event
WHERE run_id = %s AND call_id = %s AND position > %s ORDER BY position LIMIT %s"""

_ALL = """
SELECT position, event::text FROM trace.event
WHERE run_id = %s AND position > %s ORDER BY position LIMIT %s"""

_PAGE = 2000  # a whole run would not fit in the time allowed for one operation


class PostgresTraceSink:
    def __init__(self, database: Database, run_id: str) -> None:
        self._database = database
        self._run_id = run_id

    async def record(self, event: TraceEvent) -> None:
        await self.add(uuid4(), event)

    async def add(self, event_id: UUID, event: TraceEvent) -> None:
        """An event sent again under its ID, after a lost answer, is kept once."""
        row = (event_id, self._run_id, event.call_id, event.model_dump_json())

        async def work(connection: Connection) -> None:
            await connection.execute(_RECORD, row)

        await self._database.run("trace", work, MissedTrace(event_id=event_id, event=event))


class PostgresTraceReader:
    def __init__(self, database: Database, run_id: str) -> None:
        self._database = database
        self._run_id = run_id

    async def events_for(self, call_id: CallId) -> tuple[TraceEvent, ...]:
        return await self._pages(_OF_A_CALL, self._run_id, call_id)

    async def all_events(self) -> tuple[TraceEvent, ...]:
        return await self._pages(_ALL, self._run_id)

    async def _pages(self, query: str, *wanted: str) -> tuple[TraceEvent, ...]:
        events: list[TraceEvent] = []
        after = 0
        while True:
            rows = await self._page(query, *wanted, after)
            events += [TraceEvent.model_validate_json(event) for _, event in rows]
            if len(rows) < _PAGE:
                return tuple(events)
            after = rows[-1][0]

    async def _page(self, query: str, *wanted: object) -> list[Any]:
        async def work(connection: Connection) -> list[Any]:
            found = await connection.execute(query.encode(), (*wanted, _PAGE))
            return await found.fetchall()

        return await self._database.run(None, work)
