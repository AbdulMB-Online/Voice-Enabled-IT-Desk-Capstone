"""Lets one model rest after its provider said it was asked too often.

Apart from the breaker, which counts only requests that got no usable answer: a 429 is an answer.
It has nothing to do with the identity service's 429, which is final for its call.
"""

from deskagent.ports import Timer
from deskagent.settings import CooldownSettings


class Cooldown:
    """One per model, shared by every call."""

    def __init__(self, settings: CooldownSettings, timer: Timer) -> None:
        self._settings = settings
        self._timer = timer
        self._limits_in_a_row = 0
        self._rests_until = 0.0

    def seconds_left(self) -> float:
        return max(0.0, self._rests_until - self._timer.elapsed())

    def limited(self, retry_after: float | None) -> None:
        """The provider's own time is kept. Repeated limits rest for at least the set time."""
        self._limits_in_a_row += 1
        rest = retry_after or 0.0
        if self._limits_in_a_row >= self._settings.limits_in_a_row:
            rest = max(rest, self._settings.rest_seconds)
            self._limits_in_a_row = 0
        self._rests_until = max(self._rests_until, self._timer.elapsed() + rest)

    def answered(self) -> None:
        self._limits_in_a_row = 0
