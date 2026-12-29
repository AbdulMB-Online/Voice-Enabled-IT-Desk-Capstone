"""A limit on how long a piece of work may take, for ports with no timeout of their own."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

from deskagent.ports import Timer

ResultT = TypeVar("ResultT")


class DeadlinePassed(Exception):
    """The work was stopped because it took too long."""


async def within(seconds: float, work: Callable[[], Awaitable[ResultT]]) -> ResultT:
    """Only for work that is safe to stop halfway, such as a read."""
    try:
        async with asyncio.timeout(seconds):
            return await work()
    except TimeoutError:
        raise DeadlinePassed from None


async def before(timer: Timer, seconds: float, work: Awaitable[ResultT]) -> ResultT:
    """Like `within`, with the limit kept by the timer, so that a test can move time."""
    task = asyncio.ensure_future(work)
    limit = asyncio.ensure_future(timer.sleep(seconds))
    try:
        await asyncio.wait({task, limit}, return_when=asyncio.FIRST_COMPLETED)
        if task.done():
            return task.result()
        raise DeadlinePassed
    finally:
        task.cancel()
        limit.cancel()
        await asyncio.gather(task, limit, return_exceptions=True)
