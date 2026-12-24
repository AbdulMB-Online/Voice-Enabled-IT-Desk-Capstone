"""The pause before the one counted resend of a push, a write or a handoff.

The guard gateway waits here. It decides nothing: who may send again, and that there is never
a third send, stay with the rules above it. Decisions: docs/adr/VOI-6-resilience.md.
"""

from deskagent.ports import Chance, Timer
from deskagent.resilience.backoff import full_jitter
from deskagent.settings import BackoffSettings


class ResendWait:
    def __init__(self, backoff: BackoffSettings, timer: Timer, chance: Chance) -> None:
        self._backoff = backoff
        self._timer = timer
        self._chance = chance

    async def wait(self) -> None:
        """There is only ever one resend, so the wait is always that of a first retry."""
        await self._timer.sleep(full_jitter(self._backoff, 0, self._chance))
