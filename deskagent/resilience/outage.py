"""Lets calls that have not started wait for an outside system to answer again.

One outage has one budget, shared by everyone waiting. Decisions: docs/adr/VOI-6-resilience.md.
"""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable

from deskagent.ports import PortError, Timer
from deskagent.resilience.breaker import Breaker


class OutageWait:
    def __init__(self, breaker: Breaker, timer: Timer, budget_seconds: float) -> None:
        self._breaker = breaker
        self._timer = timer
        self._budget = budget_seconds
        self._one_at_a_time = asyncio.Lock()

    async def over(self, probe: Callable[[], Awaitable[object]]) -> bool:
        """True once the breaker is closed. False when this outage has used up its budget.

        The probe must be a read sent through the breaker. Nothing else is sent to find out.
        """
        if self._breaker.outage_began is None:
            return True
        async with self._one_at_a_time:
            return await self._wait_out(probe)

    async def _wait_out(self, probe: Callable[[], Awaitable[object]]) -> bool:
        breaker = self._breaker
        while True:
            await breaker.probe_settled()  # another request's probe may decide it for us
            began = breaker.outage_began
            if began is None:
                return True
            left = began + self._budget - self._timer.elapsed()
            wait = breaker.seconds_until_probe()
            if left <= 0 or wait > left:
                return False
            if wait > 0:
                await self._timer.sleep(wait)
            # A probe that fails or is refused is not an error here: the breaker has seen it.
            with contextlib.suppress(PortError):
                await probe()
