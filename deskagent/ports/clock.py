"""The time, waiting and chance. Telling the time does no I/O, so it is not async."""

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime:
        """Without a time zone, like the times the service sends."""
        ...


class Timer(Protocol):
    """Time that only moves forward, and waiting. For backoff and breakers, never for a policy."""

    def elapsed(self) -> float:
        """Seconds since a start that means nothing by itself. Only differences count."""
        ...

    async def sleep(self, seconds: float) -> None: ...


class Chance(Protocol):
    """The randomness in a wait, so that a test can fix it."""

    def between(self, low: float, high: float) -> float:
        """Somewhere from low to high, both included."""
        ...
