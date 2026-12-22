"""The time. It does no I/O, so unlike the other ports it is not async."""

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime:
        """Without a time zone, like the times the service sends."""
        ...
