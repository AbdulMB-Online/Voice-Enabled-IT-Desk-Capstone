"""What only a real database can show: logins, runs kept apart, cleaning up, and lost answers."""

from collections.abc import Awaitable, Callable
from datetime import datetime
from uuid import uuid4

import psycopg
import pytest
from support.postgres import Outages, as_admin, login, stores_for
from support.world import small_dataset

from deskagent.adapters.memory.journal import MemoryJournal
from deskagent.adapters.memory.outage import Outage
from deskagent.adapters.postgres import DatabaseNotReady
from deskagent.contracts import (
    Agent,
    CallId,
    CallRecord,
    CaseSignature,
    CaseType,
    Component,
    IncidentSignal,
    LookupStep,
    Outcome,
    RecordKind,
    RequestTrace,
    ResolutionStep,
    Service,
    ServiceId,
    SiteId,
    StepKind,
    StepResult,
    TraceEvent,
)
from deskagent.ports import StorePorts, StoreUnavailable
from deskagent.settings import DatabaseSettings

pytestmark = pytest.mark.database

DATA = small_dataset()
AT = datetime(2026, 9, 3, 13, 4)
CALL = CallId("CALL-1")
SERVICE = Service.model_validate(DATA["services"]["SVC-1"])
STEP = ResolutionStep(
    seq=1,
    at=AT,
    actor=Agent.TRIAGE,
    detail=LookupStep(kind=StepKind.LOOKUP, record=RecordKind.TICKET, record_id="IT-1"),
    result=StepResult.OK,
)
RECORD = CallRecord(
    call_id=CALL,
    started_at=AT,
    signature=CaseSignature(
        case_type=CaseType.INCIDENT, outcome=Outcome.OPEN_INCIDENT, resolved=False
    ),
)
SIGNAL = IncidentSignal(
    call_id=CALL,
    started_at=AT,
    service_id=ServiceId("SVC-1"),
    site_id=SiteId("SITE-1"),
    symptom_code="save",
    affected_count=2,
)
EVENT = TraceEvent(
    call_id=CALL, client=Agent.TRIAGE, at=AT, detail=RequestTrace(operation="read", result="200")
)
TABLES = (
    "run",
    "graph_node",
    "graph_edge",
    "call_record",
    "resolution_step",
    "incident_signal",
    "trace.event",
)


def ports(opened: object) -> StorePorts:
    return opened.ports(MemoryJournal(Outage()))  # type: ignore[attr-defined, no-any-return]


async def fill(stores: StorePorts) -> None:
    await stores.graph_writes.save(SERVICE)
    await stores.record_writes.append_step(CALL, STEP)
    await stores.record_writes.save_call(RECORD)
    await stores.record_writes.add_signal(SIGNAL)
    await stores.traces.record(EVENT)


async def held(stores: StorePorts) -> tuple[object, ...]:
    return (
        await stores.graph.service(SERVICE.service_id),
        await stores.records.steps_for(CALL),
        await stores.records.call(CALL),
        await stores.records.signals(SIGNAL.service_id, SIGNAL.site_id, "save", AT, AT),
        await stores.trace_reads.all_events(),
    )


FILLED = (SERVICE, (STEP,), RECORD, (SIGNAL,), (EVENT,))
EMPTY = (None, (), None, (), ())


async def test_database_keeps_what_a_run_saved_for_the_same_run(
    database: DatabaseSettings,
) -> None:
    run_id = uuid4().hex
    async with stores_for(database, run_id) as opened:
        await fill(ports(opened))

    async with stores_for(database, run_id, recover=True) as reopened:
        assert await held(ports(reopened)) == FILLED


async def test_database_without_the_run_to_recover_is_refused(database: DatabaseSettings) -> None:
    with pytest.raises(DatabaseNotReady, match="does not hold the run"):
        async with stores_for(database, uuid4().hex, recover=True):
            pass


async def test_database_never_shows_one_run_the_records_of_another(
    database: DatabaseSettings,
) -> None:
    async with stores_for(database) as first, stores_for(database) as second:
        await fill(ports(first))

        assert await held(ports(second)) == EMPTY


async def test_database_a_lost_answer_never_keeps_anything_twice(
    database: DatabaseSettings,
) -> None:
    outages = Outages()
    async with stores_for(database, outages=outages) as opened:
        stores = ports(opened)
        for save in SAVES:
            outages.lose_answers = 1
            await save(stores)

        assert await held(stores) == FILLED


SAVES: tuple[Callable[[StorePorts], Awaitable[None]], ...] = (
    lambda stores: stores.graph_writes.save(SERVICE),
    lambda stores: stores.record_writes.append_step(CALL, STEP),
    lambda stores: stores.record_writes.save_call(RECORD),
    lambda stores: stores.record_writes.add_signal(SIGNAL),
    lambda stores: stores.traces.record(EVENT),
)


async def test_database_goes_on_after_its_connections_are_cut(database: DatabaseSettings) -> None:
    async with stores_for(database) as opened:
        stores = ports(opened)
        await fill(stores)
        as_admin(
            lambda cursor: cursor.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                " WHERE usename IN ('deskagent_app', 'deskagent_reader')"
            )
        )

        assert await held(stores) == FILLED


async def test_database_a_record_that_changed_loses_its_old_relations(
    database: DatabaseSettings,
) -> None:
    part = Component.model_validate(DATA["components"]["CMP-2"])
    async with stores_for(database) as opened:
        stores = ports(opened)
        await stores.graph_writes.save(SERVICE, part)

        await stores.graph_writes.save(part.model_copy(update={"depends_on": ()}))

        found = await stores.graph.dependencies(SERVICE.service_id)
    assert found.components == {"CMP-2"}


# Who may do what


@pytest.mark.parametrize(
    ("who", "statement"),
    [
        ("deskagent_app", "SELECT * FROM trace.event"),
        ("deskagent_app", "DELETE FROM trace.event"),
        ("deskagent_app", "DELETE FROM run"),
        ("deskagent_app", "UPDATE resolution_step SET seq = 9"),
        ("deskagent_reader", "INSERT INTO run (run_id, service_url, mode) VALUES ('x', 'x', 'x')"),
        ("deskagent_reader", "DELETE FROM trace.event"),
        ("deskagent_reader", "SELECT * FROM graph_node"),
    ],
)
def test_database_login_may_do_only_its_own_job(
    database: DatabaseSettings, who: str, statement: str
) -> None:
    with (
        psycopg.connect(login(who).get_secret_value()) as connection,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        connection.execute(statement)  # type: ignore[arg-type]


# Cleaning up by hand, as docs/components/database.md says


async def test_database_deleting_a_run_leaves_nothing_of_it(database: DatabaseSettings) -> None:
    run_id = uuid4().hex
    async with stores_for(database, run_id) as opened:
        await fill(ports(opened))

    as_admin(lambda cursor: cursor.execute("DELETE FROM run WHERE run_id = %s", (run_id,)))

    left = [
        as_admin(
            lambda cursor, table=table: cursor.execute(
                f"SELECT count(*) FROM {table} WHERE run_id = %s", (run_id,)
            ).fetchone()[0]
        )
        for table in TABLES
    ]
    assert left == [0] * len(TABLES)


async def test_database_that_is_down_says_so_for_every_store(database: DatabaseSettings) -> None:
    outages = Outages()
    async with stores_for(database, outages=outages) as opened:
        stores = ports(opened)
        outages.down = True
        failed = 0
        for save in SAVES:
            try:
                await save(stores)
            except StoreUnavailable:
                failed += 1

    assert failed == len(SAVES)
