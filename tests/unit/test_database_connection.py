"""Every operation is safe to repeat, is retried within a limit, and fails as StoreUnavailable."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from typing import Any

import psycopg
import pytest
from support.missed import MissedInMemory
from support.resilience import read_settings
from support.timing import ManualTimer, ScriptedChance

from deskagent.adapters.postgres.database import Database, StatementRefused
from deskagent.contracts import CallId, CallRecord, CaseSignature, CaseType, Outcome
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.ports import MissedCall, StoreConflict, StoreUnavailable
from deskagent.settings import BreakerRules

RULES = BreakerRules(failures_in_a_row=2, window=20, failure_rate=0.5, open_seconds=30)
Work = Callable[[Any], Awaitable[str]]
MISSED = MissedCall(
    record=CallRecord(
        call_id=CallId("CALL-1"),
        started_at=datetime(2026, 9, 3, 13, 4),
        signature=CaseSignature(
            case_type=CaseType.INCIDENT, outcome=Outcome.OPEN_INCIDENT, resolved=False
        ),
    )
)


class Scripted:
    """A database whose next operations end as listed, and then all succeed."""

    def __init__(self, *errors: Exception, deadline: float = 2) -> None:
        self.errors = list(errors)
        self.sent = 0
        self.timer = ManualTimer()
        self.report = PersistenceReport("postgres")
        self.missed = MissedInMemory()
        self.database = Database(
            self.connect,
            operations=read_settings(attempts=3, deadline=deadline, base=0.05, cap=0.5),
            breaker=RULES,
            timer=self.timer,
            chance=ScriptedChance(),
            persistence=self.report,
            missed=self.missed,
        )

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[Any]:
        self.sent += 1
        yield None

    async def work(self, _: Any) -> str:
        if self.errors:
            raise self.errors.pop(0)
        return "kept"

    async def save(self) -> str:
        return await self.database.run("step", self.work)

    async def save_or_keep_for_later(self) -> str:
        return await self.database.run("call_record", self.work, MISSED)


LOST = psycopg.OperationalError("server closed the connection")


async def test_database_an_operation_with_no_answer_is_tried_again() -> None:
    scripted = Scripted(LOST, LOST)

    assert (await scripted.save(), scripted.sent) == ("kept", 3)


async def test_database_waits_with_jitter_before_each_further_try() -> None:
    scripted = Scripted(LOST, LOST)

    await scripted.save()

    assert scripted.timer.waits == [0.05, 0.1]


async def test_database_that_never_answers_is_unavailable() -> None:
    scripted = Scripted(*[LOST] * 3)

    with pytest.raises(StoreUnavailable):
        await scripted.save()

    assert scripted.sent == 3


async def test_database_counts_what_it_could_not_keep_once() -> None:
    scripted = Scripted(*[LOST] * 3)

    with pytest.raises(StoreUnavailable):
        await scripted.save()

    assert scripted.report.history(finished=True).lost == {"step": 1}


async def test_database_a_read_that_fails_is_not_counted_as_lost() -> None:
    scripted = Scripted(*[LOST] * 3)

    with pytest.raises(StoreUnavailable):
        await scripted.database.run(None, scripted.work)

    assert (scripted.report.keeping, scripted.report.history(finished=True).lost) == (False, {})


async def test_database_saves_what_it_missed_for_later() -> None:
    scripted = Scripted(*[LOST] * 3)

    with pytest.raises(StoreUnavailable):
        await scripted.save_or_keep_for_later()

    assert scripted.missed.entries() == ((MISSED,), 0)


async def test_database_what_was_saved_for_later_is_not_counted_as_lost() -> None:
    scripted = Scripted(*[LOST] * 3)

    with pytest.raises(StoreUnavailable):
        await scripted.save_or_keep_for_later()

    assert scripted.report.history(finished=True).lost == {}


async def test_database_what_could_not_be_saved_for_later_either_is_lost() -> None:
    scripted = Scripted(*[LOST] * 3)
    scripted.missed.full = True

    with pytest.raises(StoreUnavailable):
        await scripted.save_or_keep_for_later()

    assert scripted.report.history(finished=True).lost == {"call_record": 1}


async def test_database_saving_for_later_is_not_keeping_records() -> None:
    """Private work still stops: a file in the run folder is not the record the desk must keep."""
    scripted = Scripted(*[LOST] * 3)

    with pytest.raises(StoreUnavailable):
        await scripted.save_or_keep_for_later()

    assert scripted.report.keeping is False


@pytest.mark.parametrize("errors", [(), (StoreConflict(),)], ids=["kept", "conflict"])
async def test_database_what_it_answered_is_not_saved_for_later(errors: tuple[Any, ...]) -> None:
    scripted = Scripted(*errors)

    with suppress(StoreConflict):
        await scripted.save_or_keep_for_later()

    assert scripted.missed.entries() == ((), 0)


async def test_database_an_answer_after_an_outage_means_records_are_kept_again() -> None:
    scripted = Scripted(*[LOST] * 3)
    with pytest.raises(StoreUnavailable):
        await scripted.save()

    await scripted.save()

    assert scripted.report.keeping is True


async def test_database_an_open_breaker_sends_nothing() -> None:
    scripted = Scripted(*[LOST] * 6)
    for _ in range(3):
        with pytest.raises(StoreUnavailable):
            await scripted.save()

    assert scripted.sent == 6


async def test_database_a_conflict_is_an_answer() -> None:
    scripted = Scripted(StoreConflict())

    with pytest.raises(StoreConflict):
        await scripted.save()

    assert (scripted.sent, scripted.report.keeping) == (1, True)


async def test_database_a_statement_it_refuses_is_not_repeated() -> None:
    scripted = Scripted(psycopg.errors.UndefinedTable("relation is missing"))

    with pytest.raises(StatementRefused):
        await scripted.save()

    assert scripted.sent == 1


async def test_database_error_text_never_reaches_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    scripted = Scripted(psycopg.errors.CheckViolation("DETAIL: Failing row contains (Ana Ruiz)"))

    with pytest.raises(StoreUnavailable):
        await scripted.save()

    assert ("Ana Ruiz" in caplog.text, "CheckViolation" in caplog.text) == (False, True)


async def test_database_a_bug_in_our_own_code_is_not_hidden() -> None:
    scripted = Scripted(ZeroDivisionError())

    with pytest.raises(ZeroDivisionError):
        await scripted.save()


class Frozen(Scripted):
    """It neither answers nor refuses, and its driver is slow to give up when told to."""

    def __init__(self) -> None:
        super().__init__(deadline=0.02)
        self.gave_up = asyncio.Event()
        self.may_give_up = asyncio.Event()

    async def work(self, _: Any) -> str:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await self.may_give_up.wait()
            self.gave_up.set()
            raise
        return "never"


async def test_database_that_freezes_is_not_waited_for_past_the_deadline() -> None:
    frozen = Frozen()

    with pytest.raises(StoreUnavailable):
        await asyncio.wait_for(frozen.save(), 5)

    assert not frozen.gave_up.is_set()


async def test_database_work_that_is_not_waited_for_is_still_ended() -> None:
    frozen = Frozen()
    with pytest.raises(StoreUnavailable):
        await frozen.save()

    frozen.may_give_up.set()

    await asyncio.wait_for(frozen.gave_up.wait(), 5)


async def test_database_work_ends_when_its_caller_is_stopped() -> None:
    frozen = Frozen()
    frozen.may_give_up.set()
    saving = asyncio.create_task(frozen.save())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    saving.cancel()

    with pytest.raises(asyncio.CancelledError):
        await saving
    await asyncio.wait_for(frozen.gave_up.wait(), 5)
