"""Sends a run's traces to Phoenix while it goes on. A call never waits for it.

An event is taken without waiting and sent later, a batch at a time. What Phoenix does not take
is dropped, and loading the run folder afterwards fills it in: docs/adr/phoenix-traces.md.
"""

import asyncio
import logging
from collections import deque
from dataclasses import dataclass

from deskagent.adapters.phoenix.client import Phoenix
from deskagent.contracts import CallCheckpoint, CallId, SubmissionEntry, TraceEvent
from deskagent.observability.phoenix_spans import RunSpans, Span
from deskagent.ports import Checkpoints, ModelText, PortError
from deskagent.settings import PhoenixSettings

_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Sent:
    """What became of a run's spans. A span Phoenix took is not proof that it stored it."""

    sent: int
    dropped: int


class PhoenixMirror:
    """Told of each event the trace file holds, and of each call that is closed."""

    def __init__(
        self, phoenix: Phoenix, settings: PhoenixSettings, run_id: str, project: str
    ) -> None:
        self._phoenix = phoenix
        self._settings = settings
        self._project = project
        self._spans = RunSpans(run_id)
        self._waiting: deque[Span] = deque()
        # By the event itself, kept until the trace file says where the event is.
        self._texts: dict[int, tuple[TraceEvent, ModelText]] = {}
        self._complete = False
        self._sent = 0
        self._dropped = 0
        self._sender: asyncio.Task[None] | None = None

    @property
    def texts_waiting(self) -> int:
        return len(self._texts)

    def model_text(self, event: TraceEvent, text: ModelText) -> None:
        """What a model was sent and answered, for an event that is about to be recorded.

        It goes to Phoenix with the event's span and nowhere else.
        """
        self._texts[id(event)] = (event, text)

    def placed(self, position: int, event: TraceEvent) -> None:
        """Never waits and never raises, so a call cannot be held up or failed by Phoenix."""
        _, text = self._texts.pop(id(event), (event, None))
        self._queue(self._spans.place(position, event, text))

    def closed(self, call_id: CallId) -> None:
        """The call's own span, once: Phoenix keeps the first copy, so it must be the whole call."""
        self._queue(self._spans.close(call_id))

    def completed(self) -> None:
        """No recovery can add to the run any more, so `finish` may send the span above what
        happened outside any call."""
        self._complete = True

    async def following(self, checkpoints: Checkpoints) -> Checkpoints:
        """The same checkpoints, which now also say here when a call is closed.

        Calls that were closed before a recovery are said at once. Phoenix may hold their spans
        already, and then keeps those.
        """
        for held in await checkpoints.all():
            if held.closed:
                self.closed(held.call_id)
        return _TellsOfClosing(checkpoints, self)

    async def finish(self) -> Sent:
        """Waits a while for what is left, then drops it."""
        self._queue(self._spans.rest(complete=self._complete))
        if self._sender is not None:
            await asyncio.wait([self._sender], timeout=self._settings.finish_seconds)
        return await self.stop()

    async def stop(self) -> Sent:
        """Drops what is left without waiting, as when a run is cut short."""
        if self._sender is not None:
            self._sender.cancel()
            await asyncio.gather(self._sender, return_exceptions=True)
            self._sender = None
        self._dropped += len(self._waiting)
        self._waiting.clear()
        self._texts.clear()
        return Sent(self._sent, self._dropped)

    def _queue(self, spans: list[Span]) -> None:
        room = max(0, self._settings.waiting_spans - len(self._waiting))
        self._dropped += len(spans) - len(spans[:room])
        self._waiting.extend(spans[:room])
        if self._waiting and (self._sender is None or self._sender.done()):
            self._sender = asyncio.get_running_loop().create_task(self._send_what_waits())

    async def _send_what_waits(self) -> None:
        while self._waiting:
            size = min(len(self._waiting), self._settings.batch_spans)
            batch = [self._waiting.popleft() for _ in range(size)]
            try:
                await self._phoenix.send(self._project, batch)
            except PortError:
                self._dropped += size
            except asyncio.CancelledError:
                self._dropped += size
                raise
            except Exception as error:  # noqa: BLE001 - a fault here must never reach a call
                self._dropped += size
                _logger.error("a fault kept spans from Phoenix: %s", type(error).__name__)
            else:
                self._sent += size


class _TellsOfClosing:
    """Checkpoints that pass everything on, and tell the mirror of a call once it is closed."""

    def __init__(self, kept: Checkpoints, mirror: PhoenixMirror) -> None:
        self._kept = kept
        self._mirror = mirror

    async def begin(self, call_id: CallId) -> None:
        await self._kept.begin(call_id)

    async def settle(self, call_id: CallId, entry: SubmissionEntry) -> None:
        await self._kept.settle(call_id, entry)

    async def redraft(self, call_id: CallId, note: str) -> None:
        await self._kept.redraft(call_id, note)

    async def close(self, call_id: CallId) -> None:
        await self._kept.close(call_id)
        self._mirror.closed(call_id)

    async def all(self) -> tuple[CallCheckpoint, ...]:
        return await self._kept.all()
