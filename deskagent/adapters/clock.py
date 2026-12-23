"""The two clocks: one fixed to a call's start, one that follows the machine."""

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
