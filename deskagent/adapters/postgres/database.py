"""Runs one operation on the database, with the retries and the breaker of VOI-6.

Every operation must be safe to repeat, because an answer that was lost looks the same as a
request that never arrived. Error texts from the database can quote a row, so only the kind of
error is ever logged. Decisions: docs/adr/VOI-9-database.md.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from typing import Any, TypeVar

import psycopg

from deskagent.contracts import Agent, RequestContext, ResilienceEvent
from deskagent.ports import (
    Chance,
    MissedEntry,
    MissedHistory,
    PersistenceListener,
    PortError,
    ServiceUnreachable,
    StoreUnavailable,
    Timer,
    TransportFailure,
    UnexpectedReply,
)
from deskagent.resilience.breaker import Breaker, Request
from deskagent.resilience.retry import ReadRetry
from deskagent.settings import BreakerRules, ReadSettings

NAME = "database"

ResultT = TypeVar("ResultT")
Connection = psycopg.AsyncConnection[Any]
Connect = Callable[[], AbstractAsyncContextManager[Connection]]

_CONTEXT = RequestContext(client=Agent.ORCHESTRATOR)
_logger = logging.getLogger(__name__)


class StatementRefused(StoreUnavailable):
    """The database answered, and would refuse the same statement again."""


class _LogOnly:
    """A trace of a database outage would go to the database that is down, so it is logged."""

    async def report(
        self,
        dependency: str,
        event: ResilienceEvent,
        context: RequestContext,
        *,
        attempt: int | None = None,
    ) -> None:
        level = {
            ResilienceEvent.OPENED: logging.WARNING,
            ResilienceEvent.REFUSED: logging.DEBUG,  # one for every step and trace meanwhile
        }.get(event, logging.INFO)
        _logger.log(level, "%s: %s", dependency, event.value)


class Database:
    def __init__(
        self,
        connect: Connect,
        *,
        operations: ReadSettings,
        breaker: BreakerRules,
        timer: Timer,
        chance: Chance,
        persistence: PersistenceListener,
        missed: MissedHistory | None = None,
    ) -> None:
        self._connect = connect  # each use is one transaction, undone when the work fails
        self._persistence = persistence
        self._missed = missed
        self._under_way: set[asyncio.Task[Any]] = set()  # or a task nobody holds could vanish
        self._breaker = Breaker(NAME, breaker, timer, _LogOnly())
        self._retry = ReadRetry(NAME, operations, timer, chance, _LogOnly())

    async def run(
        self,
        keeps: str | None,
        work: Callable[[Connection], Awaitable[ResultT]],
        missed: MissedEntry | None = None,
    ) -> ResultT:
        """Raises StoreUnavailable. `keeps` names what is lost then, or is None for a read.

        It is not lost when `missed`, the same thing as an entry, could be saved for later. It is
        not kept either, so work that needs a record still stops.
        """

        async def once(time_left: float) -> ResultT:
            try:
                return await self._within(time_left, work)
            except (psycopg.OperationalError, psycopg.InterfaceError):
                raise ServiceUnreachable from None
            except psycopg.Error as error:
                _logger.error("the database refused a statement: %s", type(error).__name__)
                raise UnexpectedReply from None

        try:
            # As for any read, only a request that is safe to repeat may be the breaker's probe.
            result = await self._breaker.send(
                _CONTEXT, Request.READ, lambda: self._retry.run(_CONTEXT, once)
            )
        except (TransportFailure, UnexpectedReply) as error:
            self._persistence.failed(None if self._saved_for_later(missed) else keeps)
            refused = isinstance(error, UnexpectedReply)
            raise (StatementRefused if refused else StoreUnavailable) from None
        except PortError:
            self._persistence.answered()
            raise
        self._persistence.answered()
        return result

    def _saved_for_later(self, missed: MissedEntry | None) -> bool:
        return missed is not None and self._missed is not None and self._missed.save(missed)

    async def _within(
        self, seconds: float, work: Callable[[Connection], Awaitable[ResultT]]
    ) -> ResultT:
        """The driver can take 10 seconds to give up on a database that froze. A caller does not
        wait for that: it goes on in the background, and what it was doing is undone."""
        task = asyncio.create_task(self._transact(work))
        self._under_way.add(task)
        task.add_done_callback(self._ended)
        try:
            done, _ = await asyncio.wait({task}, timeout=seconds)
        except asyncio.CancelledError:
            task.cancel()
            raise
        if not done:
            task.cancel()
            raise ServiceUnreachable
        return task.result()

    def _ended(self, task: asyncio.Task[Any]) -> None:
        self._under_way.discard(task)
        if not task.cancelled():
            task.exception()  # looked at, or asyncio logs it, and its text can quote a row

    async def _transact(self, work: Callable[[Connection], Awaitable[ResultT]]) -> ResultT:
        async with self._connect() as connection:
            return await work(connection)
