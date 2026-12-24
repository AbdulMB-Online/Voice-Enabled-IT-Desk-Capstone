"""Tries a read again when it got no answer. Nothing else is ever retried here.

A push, a write or a handoff has its one counted resend above the guard gateway.
"""

from collections.abc import Awaitable, Callable
from typing import TypeVar

from deskagent.contracts import RequestContext, ResilienceEvent
from deskagent.ports import Chance, CircuitOpen, ServiceUnreachable, Timer
from deskagent.resilience.backoff import full_jitter
from deskagent.resilience.events import ResilienceListener
from deskagent.settings import ReadSettings

ResultT = TypeVar("ResultT")


class ReadRetry:
    def __init__(
        self,
        dependency: str,
        settings: ReadSettings,
        timer: Timer,
        chance: Chance,
        listener: ResilienceListener,
    ) -> None:
        self._dependency = dependency
        self._settings = settings
        self._timer = timer
        self._chance = chance
        self._listener = listener

    async def run(
        self, context: RequestContext, attempt: Callable[[float], Awaitable[ResultT]]
    ) -> ResultT:
        """Each attempt is given the seconds left, and must not take longer.

        Only ServiceUnreachable is tried again. CircuitOpen means nothing was sent and nothing
        will be, so it ends the read at once.
        """
        settings, timer = self._settings, self._timer
        deadline = timer.elapsed() + settings.deadline_seconds
        number = 1
        while True:
            try:
                return await attempt(deadline - timer.elapsed())
            except CircuitOpen:
                raise
            except ServiceUnreachable:
                if number == settings.attempts:
                    raise
                wait = full_jitter(settings.backoff, number - 1, self._chance)
                if timer.elapsed() + wait >= deadline:
                    raise
                number += 1
                await self._listener.report(
                    self._dependency, ResilienceEvent.RETRY, context, attempt=number
                )
                await timer.sleep(wait)
                if timer.elapsed() >= deadline:  # the wait itself can run over
                    raise
