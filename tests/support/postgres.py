"""The throwaway database of `make check-db`, for tests marked `database`.

Every test works in a run of its own, so tests cannot see each other's records.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from functools import cache
from typing import Any
from uuid import uuid4

import psycopg
from pydantic import SecretStr

from deskagent.adapters.memory.journal import MemoryJournal
from deskagent.adapters.memory.outage import Outage
from deskagent.adapters.postgres import OpenStores, init_database, open_stores
from deskagent.adapters.postgres.database import Connect, Connection
from deskagent.contracts import RunInfo
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.ports import MissedHistory, StorePorts
from deskagent.settings import DatabaseSettings
from support.missed import MissedInMemory
from support.resilience import breaker_settings, read_settings
from support.stores import INFO
from support.timing import ManualTimer, ScriptedChance

WHERE = os.environ.get("TEST_DATABASE_ADDRESS", "127.0.0.1:55432")


def login(name: str, database: str = "deskagent") -> SecretStr:
    return SecretStr(f"postgresql://{name}:test-only@{WHERE}/{database}")


def database_settings(database: str = "deskagent", **changes: object) -> DatabaseSettings:
    rules = breaker_settings().model_dump(exclude={"wait_for_recovery_seconds"})
    fields: dict[str, object] = {
        "url": login("deskagent_app", database),
        "trace_reader_url": login("deskagent_reader", database),
        "admin_url": login("deskagent_admin", database),
        "connect_timeout_seconds": 2,
        "connections": 3,
        "operations": read_settings(attempts=3, deadline=5, base=0.001, cap=0.001),
        "breaker": rules,
        **changes,
    }
    return DatabaseSettings.model_validate(fields)


@cache
def prepared() -> DatabaseSettings:
    """Its schema is made once for all tests. Call it outside a running loop."""
    settings = database_settings()
    asyncio.run(init_database(settings))
    return settings


class Outages:
    """Stands between the stores and the database, and can take it away."""

    def __init__(self) -> None:
        self.down = False
        self.lose_answers = 0  # how many operations are done, with the answer then lost

    def between(self, connect: Connect) -> Connect:
        @asynccontextmanager
        async def through() -> AsyncIterator[Connection]:
            if self.down:
                raise psycopg.OperationalError
            async with connect() as connection:
                yield connection
            if self.lose_answers:
                self.lose_answers -= 1
                raise psycopg.OperationalError

        return through


@asynccontextmanager
async def stores_for(
    settings: DatabaseSettings,
    run_id: str | None = None,
    *,
    info: RunInfo = INFO,
    outages: Outages | None = None,
    persistence: PersistenceReport | None = None,
    recover: bool = False,
    missed: MissedHistory | None = None,
) -> AsyncIterator[OpenStores]:
    async with open_stores(
        settings,
        run_id or uuid4().hex,
        info,
        recover=recover,
        timer=ManualTimer(),
        chance=ScriptedChance(),
        persistence=persistence or PersistenceReport("postgres"),
        between=(outages or Outages()).between,
        missed=missed or MissedInMemory(),
    ) as opened:
        yield opened


def ports(opened: OpenStores) -> StorePorts:
    return opened.ports(MemoryJournal(Outage()))


class PostgresHarness:
    def __init__(self, opened: OpenStores, outages: Outages) -> None:
        self._outages = outages
        self.ports: StorePorts = ports(opened)

    def go_down(self) -> None:
        self._outages.down = True


@asynccontextmanager
async def postgres_harness(settings: DatabaseSettings) -> AsyncIterator[PostgresHarness]:
    outages = Outages()
    async with stores_for(settings, outages=outages) as opened:
        yield PostgresHarness(opened, outages)


def as_admin(work: Callable[[psycopg.Cursor[Any]], Any], database: str = "deskagent") -> Any:
    address = login("deskagent_admin", database).get_secret_value()
    with psycopg.connect(address, autocommit=True) as connection, connection.cursor() as cursor:
        return work(cursor)
