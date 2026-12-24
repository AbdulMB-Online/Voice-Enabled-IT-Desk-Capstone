"""The two clocks: one fixed to a call's start, one that follows the machine.

Also the machine's timer and its randomness, which backoff and breakers use.
"""

import asyncio
import random
import time
from datetime import UTC, datetime


class FixedClock:
    """Always answers with the same time, such as a call's start for time-based rules."""

    def __init__(self, at: datetime) -> None:
        if at.tzinfo is not None:
            raise ValueError("call times have no time zone")
        self._at = at

    def now(self) -> datetime:
        return self._at


class SystemClock:
    """UTC from the machine, for timing and traces. Policy rules never use it."""

    def now(self) -> datetime:
        return datetime.now(UTC).replace(tzinfo=None)


class SystemTimer:
    """The machine's monotonic time, which a change to the wall clock cannot move."""

    def elapsed(self) -> float:
        return time.monotonic()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class SystemChance:
    """Spreads waits out so that retries do not arrive together. It guards nothing."""

    def between(self, low: float, high: float) -> float:
        return random.uniform(low, high)
