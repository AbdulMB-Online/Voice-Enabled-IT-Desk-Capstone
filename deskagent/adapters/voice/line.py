"""The voice line, as a Pipecat pipeline: microphone, recognizer, our turn-taking, voice, speaker.

What Pipecat reports is passed on to `Floor`, which decides. No frame that holds the caller's
words goes further than `_Ear`.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from typing import Any

from pipecat.audio.vad.vad_analyzer import VADAnalyzer
from pipecat.frames.frames import (
    AggregatedTextFrame,
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    Frame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    STTUpdateSettingsFrame,
    SystemFrame,
    TextFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
    TTSStoppedFrame,
    TTSTextFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.service_switcher import ServiceSwitcher
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.workers.runner import WorkerRunner

from deskagent.adapters.voice.clip import Clip
from deskagent.adapters.voice.floor import Floor, FloorPace
from deskagent.adapters.voice.quiet import quiet_libraries
from deskagent.adapters.voice.switching import ListeningSwitcher, SwitchOnError
from deskagent.adapters.voice.vendors import Vendor
from deskagent.adapters.voice.words import confidence_in, plain
from deskagent.contracts import Slot
from deskagent.ports import Heard, SpeechLost

_logger = logging.getLogger(__name__)

HEARD_BY_US, HEARD_BY_VENDOR = "us", "vendor"

Show = Callable[[Mapping[str, object]], None]


@dataclass(frozen=True)
class LineLimits:
    starting: float  # seconds for the pipeline to start
    quiet: float  # seconds for our words to stop once they are cut off
    names: int  # that a recognizer is given as hints
    unsettled_confidence: float  # in words the recognizer never settled on
    unknown_confidence: float  # when a vendor gives none


class _Ear(FrameProcessor):
    """After the recognizer. Tells the floor what the caller does, and passes none of it on."""

    def __init__(self, floor: Floor, recognizer_lag: float, unknown_confidence: float) -> None:
        super().__init__()
        self._floor = floor
        self._lag = recognizer_lag
        self._unknown_confidence = unknown_confidence

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        floor = self._floor
        match frame:
            case VADUserStartedSpeakingFrame():
                floor.caller_began(HEARD_BY_US, frame.start_secs)
            case VADUserStoppedSpeakingFrame():
                floor.caller_stopped(HEARD_BY_US, frame.stop_secs)
            case ProposedUserStartedSpeakingFrame():
                floor.caller_began(HEARD_BY_VENDOR, self._lag)
            case ProposedUserStoppedSpeakingFrame():
                floor.caller_stopped(HEARD_BY_VENDOR, self._lag)
            case InterimTranscriptionFrame():
                floor.words_coming(plain(frame.text))
            case TranscriptionFrame():
                sure = confidence_in(frame.result, self._unknown_confidence)
                floor.words_heard(plain(frame.text), sure, settled=frame.finalized)
            case InputAudioRawFrame():
                pass
            case _:
                await self.push_frame(frame, direction)


@dataclass
class _Echo(SystemFrame):
    """Sent down the pipeline and back, to know that everything before it has arrived."""

    back: asyncio.Event = field(default_factory=asyncio.Event)


class _Speaker(FrameProcessor):
    """After the voice. Lets through only the sentence we asked for last, and tells the floor when
    it is heard. A vendor that was replaced may still send sound, or say that it has finished."""

    def __init__(self, floor: Floor) -> None:
        super().__init__()
        self._floor = floor
        self._sentence: str | None = None  # Pipecat's ID for it
        self._all_given = False  # whether the vendor finished, or only fell silent
        self._deaf = False

    @asynccontextmanager
    async def deaf(self) -> AsyncIterator[None]:
        """Drops the sentence, and any that is announced meanwhile: it is an old one, on its way."""
        self._sentence, self._deaf = None, True
        try:
            yield
        finally:
            self._deaf = False

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        match frame:
            case TTSTextFrame():
                return
            case AggregatedTextFrame():  # comes before its sound
                if not self._deaf:
                    self._sentence, self._all_given = frame.context_id, False
                return
            case TextFrame():
                return
            case TTSAudioRawFrame() | TTSStoppedFrame() if frame.context_id != self._sentence:
                return
            case TTSStoppedFrame():
                self._all_given = True
            case BotStartedSpeakingFrame():
                self._floor.words_began()
            case BotStoppedSpeakingFrame():
                self._floor.words_ended(whole=self._all_given)
            case _Echo() if direction is FrameDirection.UPSTREAM:
                frame.back.set()
                return
        await self.push_frame(frame, direction)

    async def play(self, clip: Clip) -> None:
        self._all_given = True
        await self.push_frame(TTSAudioRawFrame(clip.sound, clip.rate, 1))
        await self.push_frame(TTSStoppedFrame())


class _End(FrameProcessor):
    """After the loudspeaker. Sends an echo back."""

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, _Echo):
            await self.push_frame(frame, FrameDirection.UPSTREAM)
            return
        await self.push_frame(frame, direction)


class PipecatLine:
    """One per call. It is a `VoiceLine`, and the `Mouth` its floor speaks with."""

    def __init__(
        self,
        source: FrameProcessor,
        sink: FrameProcessor,
        vendors: Sequence[Vendor],
        listener: VADAnalyzer,
        pace: FloorPace,
        limits: LineLimits,
        clip: Clip,
        show: Show,
    ) -> None:
        quiet_libraries()
        self.floor = Floor(self, pace, limits.unsettled_confidence)
        self._limits = limits
        self._vendors = tuple(vendors)
        self._clip = clip
        self._show = show
        self._names: list[str] = []
        self._over = False
        self._listening = ListeningSwitcher([each.listen for each in vendors])
        self._speaking = ServiceSwitcher([each.speak for each in vendors], SwitchOnError)
        for switcher in (self._listening, self._speaking):
            self._watch(switcher)
        self._ear = _Ear(self.floor, pace.recognizer_lag, limits.unknown_confidence)
        self._speaker = _Speaker(self.floor)
        parts = [
            source,
            VADProcessor(vad_analyzer=listener),
            self._listening,
            self._ear,
            self._speaking,
            self._speaker,
            sink,
            _End(),
        ]
        self._worker = PipelineWorker(
            Pipeline(parts),
            params=PipelineParams(
                enable_metrics=False, enable_usage_metrics=False, send_initial_empty_metrics=False
            ),
            enable_rtvi=False,
            enable_turn_tracking=False,
            idle_timeout_secs=None,
        )

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        started = asyncio.Event()

        async def on_started(*_: Any) -> None:
            started.set()

        self._worker.add_event_handler("on_pipeline_started", on_started)
        runner = WorkerRunner(handle_sigint=False)
        await runner.add_workers(self._worker)
        work = asyncio.create_task(runner.run())
        work.add_done_callback(lambda _: self._stopped())
        try:
            try:
                async with asyncio.timeout(self._limits.starting):
                    await started.wait()
            except TimeoutError:
                raise SpeechLost from None
            yield
        finally:
            self._over = True
            await runner.cancel()
            await asyncio.wait([work])

    # The voice line

    async def ask(self, words: str, *, patience: float | None, keypad: Slot | None = None) -> Heard:
        self._show({"type": "keypad", "on": keypad is not None})
        try:
            return await self.floor.ask(words, patience, keypad)
        finally:
            self._show({"type": "keypad", "on": False})

    async def fill(self, words: str) -> float | None:
        return await self.floor.fill(words)

    async def close(self, words: str | None) -> None:
        if self._over:
            return
        if words is not None:
            await self.floor.tell(words)
        self._over = True
        self._show({"type": "ended"})

    async def apologise(self) -> None:
        self._show({"type": "notice", "text": self._clip.words})
        await self.floor.play(lambda: self._speaker.play(self._clip))

    def has_spoken(self) -> bool:
        return self.floor.has_spoken()

    @property
    def switches(self) -> int:
        return self.floor.breaks

    async def expect(self, names: Iterable[str]) -> None:
        """The newest first, because a vendor takes only so many."""
        fresh = [name for name in dict.fromkeys(names) if name not in self._names]
        if not fresh:
            return
        self._names = [*fresh, *self._names][: self._limits.names]
        for vendor in self._vendors:
            if vendor.hints is not None:
                hints = vendor.hints(self._names)
                await self._worker.queue_frame(
                    STTUpdateSettingsFrame(delta=hints, service=vendor.listen)
                )

    # The mouth

    async def say(self, words: str) -> None:
        await self._ear.queue_frame(TTSSpeakFrame(words, append_to_context=False))

    async def stop(self) -> None:
        """Waits until it is quiet, or the end of the old words could pass for that of the next."""
        async with self._speaker.deaf():
            await self._ear.broadcast_interruption()  # type: ignore[no-untyped-call]
            echo = _Echo()
            await self._ear.push_frame(echo)
            with suppress(TimeoutError):  # the pipeline has stopped, which the floor hears of
                async with asyncio.timeout(self._limits.quiet):
                    await echo.back.wait()

    async def failed(self) -> None:
        silent = self._speaking.strategy.active_service
        await silent.push_error("no sound in time", force_treat_as_permanent=True)

    # Vendors that fail

    def _watch(self, switcher: ServiceSwitcher[SwitchOnError]) -> None:
        async def on_switched(_: object, service: FrameProcessor) -> None:
            _logger.warning("a speech vendor was replaced", extra={"vendor": self._name(service)})
            self.floor.broke()

        async def on_usable(_: object, usable: bool) -> None:
            if not usable:
                _logger.error("no speech vendor is left")
                self.floor.lost()

        async def on_dropped(service: FrameProcessor, *_: object) -> None:
            if not self._over and service is switcher.strategy.active_service:
                self.floor.broke()

        switcher.strategy.add_event_handler("on_service_switched", on_switched)
        switcher.add_event_handler("on_usable_changed", on_usable)
        for service in switcher.services:
            service.add_event_handler("on_disconnected", on_dropped)

    def _name(self, service: FrameProcessor) -> str:
        return next(v.name for v in self._vendors if service in (v.listen, v.speak))

    def _stopped(self) -> None:
        if not self._over:
            _logger.error("the voice pipeline stopped by itself")
            self.floor.lost()
