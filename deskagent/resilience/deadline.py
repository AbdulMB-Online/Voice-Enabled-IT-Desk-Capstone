"""A limit on how long a piece of work may take, for ports with no timeout of their own."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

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
