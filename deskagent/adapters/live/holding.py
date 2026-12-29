"""Tells a waiting caller that the desk is still working. It never says anything of the call."""

import asyncio
from collections.abc import Sequence

from deskagent.ports import SpeechLost, SpeechSwitched, Timer, VoiceLine


class Holding:
    """One wait at a time. Each phrase is said after its own pause, unless the wait ends first."""

    def __init__(self, voice: VoiceLine, timer: Timer, phrases: Sequence[tuple[float, str]]):
        self._voice = voice
        self._timer = timer
        self._phrases = tuple(phrases)
        self._task: asyncio.Task[None] | None = None
        self._speaking = False
        self._over = False
        self._first: float | None = None

    def begin(self) -> None:
        self._over, self._first = False, None
        self._task = asyncio.create_task(self._fill())

    async def end(self) -> float | None:
        """Lets a phrase finish. Gives the time of the first one, if there was one."""
        task, self._task = self._task, None
        if task is None:
            return None
        self._over = True
        if not self._speaking:
            task.cancel()
        await asyncio.wait([task])  # unlike awaiting it, never hides that we were cancelled
        return self._first

    async def _fill(self) -> None:
        for pause, phrase in self._phrases:
            await self._timer.sleep(pause)
            if self._over or self._voice.has_spoken():
                return
            self._speaking = True
            try:
                began = await self._voice.fill(phrase)
            except (SpeechSwitched, SpeechLost):
                return  # the next question finds out, and deals with it
            finally:
                self._speaking = False
            self._first = began if self._first is None else self._first
            if self._over:
                return
