"""Opens the database for one run, or says why it cannot be used."""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import psycopg
from psycopg_pool import AsyncConnectionPool
from pydantic import SecretStr

from deskagent.adapters.postgres.database import Connect, Connection, Database
from deskagent.adapters.postgres.graph import PostgresGraph
from deskagent.adapters.postgres.records import PostgresRecords
from deskagent.adapters.postgres.replay import Replay
from deskagent.adapters.postgres.schema_files import DatabaseNotReady, apply_missing, require_known
from deskagent.adapters.postgres.traces import PostgresTraceReader, PostgresTraceSink
from deskagent.contracts import RunInfo
from deskagent.ports import (
    Chance,
    MissedHistory,
    PersistenceListener,
    StorePorts,
    StoreUnavailable,
    Timer,
    WriteJournal,
)
from deskagent.settings import DatabaseSettings

_UNREACHABLE = "the database could not be reached, or refused the login"

_RUN_MISSING = (
    "the database does not hold the run to recover: use the one it began in, or unset "
    "DESK_DATABASE__URL and DESK_DATABASE__TRACE_READER_URL to finish without one"
)

_HELD = "SELECT 1 FROM run WHERE run_id = %s"
_BEGIN = """
INSERT INTO run (run_id, service_url, mode) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING"""


class _NotWatched:
    """For the trace reader, which keeps nothing, and the replay, which runs beside no call."""

    def answered(self) -> None: ...

    def failed(self, lost: str | None) -> None: ...


class OpenStores:
    def __init__(self, database: Database, reader: Database, replay: Replay, run_id: str) -> None:
        self._graph = PostgresGraph(database, run_id)
        self._records = PostgresRecords(database, run_id)
        self._traces = PostgresTraceSink(database, run_id)
        self._trace_reads = PostgresTraceReader(reader, run_id)
        self._replay = replay

    async def add_missed(self) -> int:
        """What an outage kept out. How it ends is told by Replay.run. Use it beside no call."""
        return await self._replay.run()

    def ports(self, journal: WriteJournal) -> StorePorts:
        """The journal comes from the run folder, which is what a crash is recovered from."""
        return StorePorts(
            graph=self._graph,
            graph_writes=self._graph,
            records=self._records,
            record_writes=self._records,
            journal=journal,
            traces=self._traces,
            trace_reads=self._trace_reads,
        )


async def init_database(settings: DatabaseSettings) -> tuple[str, ...]:
    """Makes the schema or brings it up to date. Names the files it applied."""
    if settings.admin_url is None:
        raise DatabaseNotReady("no admin login: set DESK_DATABASE__ADMIN_URL")
    try:
        async with await psycopg.AsyncConnection.connect(
            settings.admin_url.get_secret_value(),
            connect_timeout=round(settings.connect_timeout_seconds),
        ) as connection:
            return await apply_missing(connection)
    except psycopg.OperationalError:
        raise DatabaseNotReady(_UNREACHABLE) from None
    except psycopg.Error as error:
        # The text is left out: it can quote the login.
        raise DatabaseNotReady(f"the schema was not applied: {type(error).__name__}") from None


@asynccontextmanager
async def open_stores(
    settings: DatabaseSettings,
    run_id: str,
    info: RunInfo,
    *,
    recover: bool,
    timer: Timer,
    chance: Chance,
    persistence: PersistenceListener,
    missed: MissedHistory,
    between: Callable[[Connect], Connect] = lambda connect: connect,
) -> AsyncIterator[OpenStores]:
    """Raises DatabaseNotReady before anything is kept, also when the run to recover is not there:
    a new one in its place would pass for its whole history. `between` lets a test cause an outage.
    """

    def database(
        connect: Connect, listener: PersistenceListener, missed: MissedHistory | None = None
    ) -> Database:
        return Database(
            between(connect),
            operations=settings.operations,
            breaker=settings.breaker,
            timer=timer,
            chance=chance,
            persistence=listener,
            missed=missed,
        )

    async with (
        _pool(settings, settings.url, settings.connections) as app,
        _pool(settings, settings.trace_reader_url, 1) as reader,
    ):
        writes, reads = database(app, persistence, missed), database(reader, _NotWatched())
        for checked in (writes, reads):
            try:
                await checked.run(None, require_known)
            except StoreUnavailable:
                raise DatabaseNotReady(_UNREACHABLE) from None

        async def go_on(connection: Connection) -> bool:
            return await (await connection.execute(_HELD, (run_id,))).fetchone() is not None

        async def begin(connection: Connection) -> None:
            await connection.execute(_BEGIN, (run_id, info.service_url, info.mode))

        try:
            if not recover:
                await writes.run("run", begin)
            elif not await writes.run(None, go_on):
                raise DatabaseNotReady(_RUN_MISSING)
        except StoreUnavailable:
            raise DatabaseNotReady(_UNREACHABLE) from None
        # Its own breaker, so one that opened during the outage does not stop the replay after it,
        # and nowhere to save what it misses, because that is where it reads from.
        again = database(app, _NotWatched())
        replay = Replay(missed, PostgresRecords(again, run_id), PostgresTraceSink(again, run_id))
        yield OpenStores(writes, reads, replay, run_id)


@asynccontextmanager
async def _pool(
    settings: DatabaseSettings, address: SecretStr | None, connections: int
) -> AsyncIterator[Connect]:
    if address is None:
        raise DatabaseNotReady("no database login: set DESK_DATABASE__URL")
    logging.getLogger("psycopg").setLevel(logging.CRITICAL)  # its warnings name the login
    wait = settings.connect_timeout_seconds
    limit = round(settings.operations.deadline_seconds * 1000)
    pool: AsyncConnectionPool[Connection] = AsyncConnectionPool(
        address.get_secret_value(),
        min_size=1,
        max_size=connections,
        open=False,
        timeout=wait,
        # The pool replaces a broken connection by itself, and gives up soon if it cannot. Ours are
        # the only retries of an operation.
        reconnect_timeout=wait,
        check=AsyncConnectionPool.check_connection,
        kwargs={
            "connect_timeout": max(1, round(wait)),
            "application_name": "deskagent",
            "options": f"-c statement_timeout={limit}",
        },
    )
    try:
        await pool.open(wait=True, timeout=wait)
    except psycopg.Error:
        await pool.close()
        raise DatabaseNotReady(_UNREACHABLE) from None
    try:
        yield pool.connection
    finally:
        await pool.close()
