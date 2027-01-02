"""Time and chance a test controls: waiting takes no time, and nothing is random."""

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Iterator


class ManualTimer:
    """Time moves only when something waits, or when a test moves it."""

    def __init__(self) -> None:
        self._now = 0.0
        self.waits: list[float] = []
        self.on_wait: Callable[[float], Awaitable[None]] | None = None  # what happens meanwhile

    def elapsed(self) -> float:
        return self._now

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        self._now += seconds
        if self.on_wait is not None:
            await self.on_wait(seconds)

    def advance(self, seconds: float) -> None:
        self._now += seconds

    async def take(self, seconds: float) -> None:
        """Something takes this long, and is not a wait of ours."""
        self.advance(seconds)


class LoopTimer(ManualTimer):
    """Follows the event loop, for things that go on at the same time (`virtual_time.run`)."""

    def elapsed(self) -> float:
        return asyncio.get_running_loop().time()

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        await asyncio.sleep(seconds)

    async def take(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class StoppedTimer(ManualTimer):
    """Waiting never ends, so no time limit can be reached."""

    async def sleep(self, seconds: float) -> None:
        await asyncio.Event().wait()


class ScriptedChance:
    """Gives a set share of each range: 1.0 is the longest wait, 0.0 none. The last one repeats."""

    def __init__(self, *shares: float) -> None:
        self._shares = _then_the_last(shares or (1.0,))
        self.ranges: list[tuple[float, float]] = []

    def between(self, low: float, high: float) -> float:
        self.ranges.append((low, high))
        return low + (high - low) * next(self._shares)


def _then_the_last(shares: Iterable[float]) -> Iterator[float]:
    share = 1.0
    for share in shares:
        yield share
    while True:
        yield share
