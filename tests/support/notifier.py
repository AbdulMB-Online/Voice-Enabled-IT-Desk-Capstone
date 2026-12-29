"""A notifier over a stand-in sender, in a time that a test can see and nothing waits for."""

import asyncio
from collections import deque
from collections.abc import Iterable

from deskagent.adapters.clock import FixedClock
from deskagent.adapters.memory import MemoryOutbox
from deskagent.contracts import IncidentRef
from deskagent.notifier.notifier import Notifier
from deskagent.notifier.wording import IncidentNames, load_incident_wording
from deskagent.ports import IncidentEmail, OpenedIncident, StoreUnavailable
from deskagent.resilience.breaker import Breaker
from support.clicksend import notifier_settings
from support.messages import FaultyMessages
from support.notices import NAMES, OPENED, SENT_AT
from support.resilience import Heard
from support.timing import ScriptedChance

MOST_WAITS = 2000
QUIET_TURNS = 50  # of the event loop, after which nobody has anything left to do but wait


class VirtualTimer:
    """Time jumps to the next one waiting, once everything that can run has run."""

    def __init__(self) -> None:
        self._now = 0.0
        self._waiting: list[tuple[float, int, asyncio.Event]] = []
        self._clock: asyncio.Task[None] | None = None
        self._count = 0
        self.waits: list[float] = []

    def elapsed(self) -> float:
        return self._now

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        self._count += 1
        if self._count > MOST_WAITS:
            raise AssertionError("this would go on for ever")
        mine = (self._now + seconds, self._count, asyncio.Event())
        self._waiting.append(mine)
        if self._clock is None or self._clock.done():
            self._clock = asyncio.ensure_future(self._run())
        try:
            await mine[2].wait()
        finally:
            if mine in self._waiting:
                self._waiting.remove(mine)

    async def _run(self) -> None:
        while self._waiting:
            for _ in range(QUIET_TURNS):
                await asyncio.sleep(0)
            if self._waiting:
                due = min(self._waiting, key=lambda each: each[:2])
                self._waiting.remove(due)
                self._now = due[0]
                due[2].set()


class ShownBanner:
    def __init__(self) -> None:
        self.shown: list[str] = []
        self.down = False

    async def show(self, reference: IncidentRef, text: str) -> None:
        if self.down:
            raise StoreUnavailable
        self.shown.append(reference)


class FailingOutbox(MemoryOutbox):
    """Knows every change and can write none, as a full disk would have it."""

    async def add(self, email: IncidentEmail) -> None:
        await super().add(email)
        raise StoreUnavailable

    async def update(self, email: IncidentEmail) -> None:
        await super().update(email)
        raise StoreUnavailable


class NotifierWorld:
    def __init__(self, held: Iterable[IncidentEmail] = (), **settings: object) -> None:
        self.outbox = MemoryOutbox(held)
        self.names_read, self.names_fail = 0, False
        self.banner = ShownBanner()
        self.messages = FaultyMessages()
        self.messages.text_faults = deque()
        self.timer = VirtualTimer()
        self.heard = Heard()
        self.settings = notifier_settings(**{"real_messages": False, **settings})
        self.breaker = Breaker("clicksend", self.settings.breaker, self.timer, self.heard)
        self.chance = ScriptedChance()  # always the longest wait
        self.notifier = Notifier(
            settings=self.settings,
            sender=self.messages,
            names_of=self.names,
            wording=load_incident_wording(),
            breaker=self.breaker,
            timer=self.timer,
            chance=self.chance,
            clock=FixedClock(SENT_AT),
            run_id="ab12cd34ef567890",
        )

    async def names(self, incident: OpenedIncident) -> IncidentNames:
        self.names_read += 1
        if self.names_fail:
            raise ValueError("a bug")
        return NAMES

    async def started(self) -> "NotifierWorld":
        await self.notifier.start(self.outbox, self.banner)
        return self

    async def after(self, *incidents: OpenedIncident) -> IncidentEmail:
        """What became of the first one, once the run has ended."""
        await self.started()
        for incident in incidents or (OPENED,):
            await self.notifier.opened(incident)
        await self.notifier.finish()
        return (await self.outbox.all())[0]
