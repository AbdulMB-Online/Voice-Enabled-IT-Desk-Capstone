"""What the database missed is added to it later, once, and exactly as it was (VOI-11)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from uuid import uuid4

import pytest
from support.kept_records import AT, CALL, EVENT, RECORD, SIGNAL, STEP
from support.missed import MissedInMemory
from support.postgres import Outages, as_admin, ports, stores_for

from deskagent.adapters.postgres import OpenStores
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.ports import MissedCall, MissedStep, MissedTrace, StorePorts, StoreUnavailable
from deskagent.settings import DatabaseSettings

pytestmark = pytest.mark.database


class Desk:
    """One run, whose database can go away."""

    def __init__(self, settings: DatabaseSettings) -> None:
        self.settings = settings
        self.run_id = uuid4().hex
        self.outages = Outages()
        self.missed = MissedInMemory()
        self.report = PersistenceReport("postgres")

    @asynccontextmanager
    async def open(self) -> AsyncIterator[OpenStores]:
        async with stores_for(
            self.settings,
            self.run_id,
            outages=self.outages,
            persistence=self.report,
            missed=self.missed,
        ) as opened:
            yield opened


async def save_all(stores: StorePorts) -> None:
    """As a call does it: one that is not kept does not stop the next."""
    with suppress(StoreUnavailable):
        await stores.record_writes.append_step(CALL, STEP)
    with suppress(StoreUnavailable):
        await stores.record_writes.save_call(RECORD)
    with suppress(StoreUnavailable):
        await stores.traces.record(EVENT)


async def held(stores: StorePorts) -> tuple[object, ...]:
    return (
        await stores.records.steps_for(CALL),
        await stores.records.call(CALL),
        await stores.trace_reads.all_events(),
    )


WHOLE = ((STEP,), RECORD, (EVENT,))


async def test_replay_adds_everything_an_outage_kept_out(database: DatabaseSettings) -> None:
    desk = Desk(database)
    async with desk.open() as opened:
        desk.outages.down = True
        await save_all(ports(opened))
        desk.outages.down = False

        left = await opened.add_missed()

        assert (left, await held(ports(opened))) == (0, WHOLE)


async def test_replay_adds_a_signal_an_outage_kept_out(database: DatabaseSettings) -> None:
    desk = Desk(database)
    async with desk.open() as opened:
        desk.outages.down = True
        with suppress(StoreUnavailable):
            await ports(opened).record_writes.add_signal(SIGNAL)
        desk.outages.down = False

        await opened.add_missed()

        found = await ports(opened).records.signals(
            SIGNAL.service_id, SIGNAL.site_id, SIGNAL.symptom_code, AT, AT
        )

    assert found == (SIGNAL,)


async def test_replay_leaves_nothing_to_add_a_second_time(database: DatabaseSettings) -> None:
    desk = Desk(database)
    async with desk.open() as opened:
        desk.outages.down = True
        await save_all(ports(opened))
        desk.outages.down = False
        await opened.add_missed()

    assert desk.missed.entries() == ((), 0)


async def test_replay_keeps_once_what_had_arrived_without_an_answer(
    database: DatabaseSettings,
) -> None:
    desk = Desk(database)
    async with desk.open() as opened:
        desk.outages.lose_answers = 9  # every try of each of the three
        await save_all(ports(opened))
        saved = len(desk.missed.entries()[0])
        desk.outages.lose_answers = 0

        await opened.add_missed()

        assert (saved, await held(ports(opened))) == (3, WHOLE)


async def test_replay_with_the_database_still_down_keeps_every_entry(
    database: DatabaseSettings,
) -> None:
    desk = Desk(database)
    async with desk.open() as opened:
        desk.outages.down = True
        await save_all(ports(opened))
        before = desk.missed.entries()

        with pytest.raises(StoreUnavailable):
            await opened.add_missed()

    assert (len(before[0]), desk.missed.entries()) == (3, before)


async def test_replay_an_entry_the_database_refuses_does_not_stop_the_others(
    database: DatabaseSettings,
) -> None:
    desk = Desk(database)
    other = STEP.model_copy(update={"at": STEP.at.replace(minute=5)})
    async with desk.open() as opened:
        await ports(opened).record_writes.append_step(CALL, other)
        desk.missed.save(MissedStep(call_id=CALL, step=STEP))
        desk.missed.save(MissedCall(record=RECORD))

        left = await opened.add_missed()

        assert (left, await ports(opened).records.call(CALL)) == (1, RECORD)


async def test_replay_an_entry_the_database_refuses_keeps_them_all(
    database: DatabaseSettings,
) -> None:
    desk = Desk(database)
    async with desk.open() as opened:
        desk.missed.save(MissedCall(record=RECORD))
        desk.missed.save(MissedTrace(event_id=uuid4(), event=EVENT))
        as_admin(lambda cursor: cursor.execute("DELETE FROM run WHERE run_id = %s", [desk.run_id]))

        left = await opened.add_missed()

    assert (left, len(desk.missed.entries()[0])) == (2, 2)
