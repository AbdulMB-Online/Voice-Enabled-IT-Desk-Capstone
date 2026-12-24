"""Stops sending to an outside system that has stopped answering, and tests it again later.

Decisions: docs/adr/VOI-6-resilience.md.
"""

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from enum import Enum, auto
from typing import TypeVar

from deskagent.contracts import RequestContext, ResilienceEvent
from deskagent.ports import CircuitOpen, PortError, Timer, TransportFailure, UnexpectedReply
from deskagent.resilience.events import ResilienceListener
from deskagent.settings import BreakerSettings

ResultT = TypeVar("ResultT")


class Request(Enum):
    """What is being sent, which decides whether an open breaker lets it through."""

    READ = auto()  # the only kind that can be the probe
    ORDINARY = auto()  # a push, a record write, a call start or an ordinary turn
    FALLBACK = auto()  # a handoff or a call's closing turn: always sent


class _State(Enum):
    CLOSED = auto()
    OPEN = auto()
    PROBING = auto()  # open, with the one probe on its way


class _Verdict(Enum):
    ANSWERED = auto()  # a record or a documented refusal: the system can be reached
    FAILED = auto()
    UNREADABLE = auto()  # neither a failure nor a sign that the system is back
    NONE = auto()  # the request was stopped, or broke in our own code


class Breaker:
    """One per outside system. Safe within one event loop, not across threads."""

    def __init__(
        self,
        dependency: str,
        settings: BreakerSettings,
        timer: Timer,
        listener: ResilienceListener,
    ) -> None:
        self._dependency = dependency
        self._settings = settings
        self._timer = timer
        self._listener = listener
        self._state = _State.CLOSED
        self._failures_in_a_row = 0
        self._recent: deque[bool] = deque(maxlen=settings.window)  # True for a failure
        self._probe_at = 0.0
        self._outage_began: float | None = None
        self._recoveries = 0  # a request sent before the last one says nothing about now
        self._no_probe_out = asyncio.Event()
        self._no_probe_out.set()

    @property
    def is_open(self) -> bool:
        return self._state is not _State.CLOSED

    @property
    def outage_began(self) -> float | None:
        """When the breaker first opened since it was last closed, on the timer's scale."""
        return self._outage_began

    def seconds_until_probe(self) -> float:
        if self._state is _State.CLOSED:
            return 0.0
        return max(0.0, self._probe_at - self._timer.elapsed())

    async def probe_settled(self) -> None:
        """Returns once no probe is on its way."""
        await self._no_probe_out.wait()

    async def send(
        self, context: RequestContext, request: Request, work: Callable[[], Awaitable[ResultT]]
    ) -> ResultT:
        """Does the work unless the breaker refuses it, and learns from how it went.

        Raises CircuitOpen, without starting the work, for a request it refuses.
        """
        is_probe = await self._admit(context, request)
        sent_after = self._recoveries
        try:
            result = await work()
        except BaseException as error:
            await self._learn(context, is_probe, _verdict_on(error), sent_after)
            raise
        await self._learn(context, is_probe, _Verdict.ANSWERED, sent_after)
        return result

    async def _admit(self, context: RequestContext, request: Request) -> bool:
        """Whether the request goes out as the probe."""
        if request is Request.FALLBACK or self._state is _State.CLOSED:
            return False
        due = self._state is _State.OPEN and self._timer.elapsed() >= self._probe_at
        if due and request is Request.READ:
            self._state = _State.PROBING
            self._no_probe_out.clear()
            try:
                await self._report(context, ResilienceEvent.PROBING)
            except BaseException:
                # The probe never left. Without this nobody else could ever send one.
                await self._report(context, self._probe_ended(_Verdict.NONE))
                raise
            return True
        await self._report(context, ResilienceEvent.REFUSED)
        raise CircuitOpen

    async def _learn(
        self, context: RequestContext, is_probe: bool, verdict: _Verdict, sent_after: int
    ) -> None:
        change = self._probe_ended(verdict) if is_probe else self._counted(verdict, sent_after)
        if change is not None:
            await self._report(context, change)

    def _probe_ended(self, verdict: _Verdict) -> ResilienceEvent:
        self._no_probe_out.set()
        if verdict is _Verdict.ANSWERED:
            self._state = _State.CLOSED
            self._failures_in_a_row = 0
            self._recent.clear()
            self._outage_began = None
            self._recoveries += 1
            return ResilienceEvent.CLOSED
        self._open()
        return ResilienceEvent.OPENED

    def _counted(self, verdict: _Verdict, sent_after: int) -> ResilienceEvent | None:
        if self._state is not _State.CLOSED:
            return None  # seen, but while the breaker is open only the probe decides
        if sent_after != self._recoveries:
            return None  # sent before the breaker last closed, so it is about the old outage
        if verdict is _Verdict.ANSWERED:
            self._failures_in_a_row = 0
            self._recent.append(False)
        if verdict is not _Verdict.FAILED:
            return None
        self._failures_in_a_row += 1
        self._recent.append(True)
        if not self._has_failed_enough():
            return None
        self._outage_began = self._timer.elapsed()
        self._open()
        return ResilienceEvent.OPENED

    def _has_failed_enough(self) -> bool:
        settings = self._settings
        if self._failures_in_a_row >= settings.failures_in_a_row:
            return True
        window_is_full = len(self._recent) == settings.window
        return window_is_full and sum(self._recent) >= settings.failure_rate * settings.window

    def _open(self) -> None:
        self._state = _State.OPEN
        self._probe_at = self._timer.elapsed() + self._settings.open_seconds

    async def _report(self, context: RequestContext, event: ResilienceEvent) -> None:
        await self._listener.report(self._dependency, event, context)


def _verdict_on(error: BaseException) -> _Verdict:
    if isinstance(error, TransportFailure):
        return _Verdict.FAILED
    if isinstance(error, UnexpectedReply):
        return _Verdict.UNREADABLE
    if isinstance(error, PortError):
        return _Verdict.ANSWERED
    return _Verdict.NONE
