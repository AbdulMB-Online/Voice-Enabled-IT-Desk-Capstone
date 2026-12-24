"""Works every call in the queue, a few at a time. No call can stop another.

A call is not started while the service has stopped answering. It waits, on a budget every
waiting call shares, and is left unfinished for recovery when that runs out.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import TypeVar

from deskagent.contracts import (
    Agent,
    CallCheckpoint,
    CallContext,
    CallId,
    CallInfo,
    CallStatus,
    RequestContext,
    SubmissionEntry,
)
from deskagent.domain.call.report import unworked_entry
from deskagent.orchestration.orchestrator import Orchestrator
from deskagent.orchestration.recovery import InterruptedCalls
from deskagent.ports import CallQueue, Checkpoints
from deskagent.resilience.outage import OutageWait

ItemT = TypeVar("ItemT")
ResultT = TypeVar("ResultT")

_logger = logging.getLogger(__name__)


class QueueAlreadyWorked(Exception):
    """The service has calls from an earlier run. The message is safe to print."""


@dataclass(frozen=True)
class RunReport:
    entries: tuple[SubmissionEntry, ...]  # one for each call, in queue order
    interrupted: tuple[CallId, ...]  # cut short by a crash, and handed off by this run
    unfinished: tuple[CallId, ...]  # no kept result, or not closed. Recover the run to finish them


class QueueRunner:
    def __init__(
        self,
        *,
        queue: CallQueue,
        orchestrator: Orchestrator,
        interrupted: InterruptedCalls,
        checkpoints: Checkpoints,
        at_once: int,
        outage: OutageWait,
    ) -> None:
        self._queue = queue
        self._outage = outage
        self._orchestrator = orchestrator
        self._interrupted = interrupted
        self._checkpoints = checkpoints
        self._at_once = at_once

    async def run(self, *, recover: bool) -> RunReport:
        calls = await self._queue.calls(RequestContext(client=Agent.ORCHESTRATOR))
        statuses = await _statuses(self._queue, calls, self._at_once)
        held = {kept.call_id: kept for kept in await self._checkpoints.all()}
        if not recover:
            _refuse_started(statuses)
        elif any(status.started and status.call_id not in held for status in statuses):
            # Every call is noted in the folder before it starts, so another run started these.
            raise QueueAlreadyWorked(
                "the service holds calls that this run folder knows nothing of: use --recover "
                "with the --run-dir of the run that started them"
            )
        cut_short = [
            status.call_id
            for status in statuses
            if status.started and _entry(held.get(status.call_id)) is None
        ]

        async def finish(status: CallStatus) -> None:
            await self._finish(status, held.get(status.call_id))

        await _few_at_a_time(self._at_once, statuses, finish)
        return await self._report(calls, cut_short)

    async def _finish(self, status: CallStatus, held: CallCheckpoint | None) -> None:
        if held is not None and held.closed:
            return
        try:
            if status.started or _entry(held) is not None:
                await self._interrupted.finish(status, held)
            elif await self._service_answers(status.call_id):
                await self._orchestrator.work(status)
            else:
                _logger.warning(
                    "the service did not come back in time, so the call was not started",
                    extra={"call_id": status.call_id},
                )
        except Exception as error:  # noqa: BLE001 - the other calls still have to be worked
            _logger.error(
                "a call was not finished: %s",
                type(error).__name__,
                extra={"call_id": status.call_id},
            )

    async def _service_answers(self, call_id: CallId) -> bool:
        """Waits out an outage. The only thing sent to find out is this call's status read."""
        context = CallContext(call_id=call_id, client=Agent.ORCHESTRATOR)
        return await self._outage.over(lambda: self._queue.status(context))

    async def _report(self, calls: Iterable[CallInfo], cut_short: list[CallId]) -> RunReport:
        """Read back from what was kept, so the submission never says more than the checkpoints."""
        held = {kept.call_id: kept for kept in await self._checkpoints.all()}
        ids = [call.call_id for call in calls]
        return RunReport(
            entries=tuple(_entry(held.get(i)) or unworked_entry(i) for i in ids),
            interrupted=tuple(i for i in cut_short if _entry(held.get(i)) is not None),
            unfinished=tuple(i for i in ids if i not in held or not held[i].closed),
        )


async def refuse_worked_service(queue: CallQueue, at_once: int) -> None:
    """Asked before a new run folder is made, so a refused run leaves nothing to recover."""
    calls = await queue.calls(RequestContext(client=Agent.ORCHESTRATOR))
    _refuse_started(await _statuses(queue, calls, at_once))


def _refuse_started(statuses: Iterable[CallStatus]) -> None:
    if any(status.started for status in statuses):
        raise QueueAlreadyWorked(
            "the service already holds calls that were started: reset its state for a new run, "
            "or use --recover with the --run-dir of the run that started them"
        )


async def _statuses(queue: CallQueue, calls: Iterable[CallInfo], at_once: int) -> list[CallStatus]:
    async def status(call: CallInfo) -> CallStatus:
        return await queue.status(CallContext(call_id=call.call_id, client=Agent.ORCHESTRATOR))

    try:
        return await _few_at_a_time(at_once, calls, status)
    except ExceptionGroup as errors:
        raise errors.exceptions[0] from None


async def _few_at_a_time(
    at_once: int, items: Iterable[ItemT], work: Callable[[ItemT], Awaitable[ResultT]]
) -> list[ResultT]:
    slots = asyncio.Semaphore(at_once)

    async def one(item: ItemT) -> ResultT:
        async with slots:
            return await work(item)

    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(one(item)) for item in items]
    return [task.result() for task in tasks]


def _entry(held: CallCheckpoint | None) -> SubmissionEntry | None:
    return held.entry if held is not None else None
