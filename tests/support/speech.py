"""Speech services that break when told to, for a real Pipecat pipeline with no network."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Iterable
from contextlib import asynccontextmanager
from typing import Any

from pipecat.audio.vad.vad_analyzer import VADAnalyzer, VADParams
from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    OutputAudioRawFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    StartFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSStoppedFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.settings import STTSettings, TTSSettings
from pipecat.services.stt_service import STTService
from pipecat.services.tts_service import TTSService
from pipecat.transports.base_output import BaseOutputTransport
from pipecat.transports.base_transport import TransportParams

from deskagent.adapters.voice.clip import Clip
from deskagent.adapters.voice.floor import FloorPace
from deskagent.adapters.voice.line import LineLimits, PipecatLine
from deskagent.adapters.voice.vendors import Vendor

RATE = 16000
STEP = 0.02  # seconds of sound in one frame
QUIET = bytes(int(RATE * STEP) * 2)
VOICE = b"\x00\x20" * int(RATE * STEP)
CLIP = Clip("Speech is lost.", VOICE * 10, RATE)
PACE = FloorPace(
    pause=0.1,
    number_pause=0.1,
    first_sound=0.6,
    no_words=0.3,
    last_words=0.5,
    playout=0.02,
    recognizer_lag=0.05,
    longest=5,
)
UNKNOWN = 0.8
LIMITS = LineLimits(
    starting=20, quiet=1, names=80, unsettled_confidence=0.3, unknown_confidence=UNKNOWN
)


class AnySound(VADAnalyzer):
    """Hears a voice in anything that is not silence."""

    def __init__(self) -> None:
        super().__init__(params=VADParams(start_secs=0.04, stop_secs=0.06, min_volume=0))

    def num_frames_required(self) -> int:
        return int(RATE * STEP)

    def voice_confidence(self, buffer: bytes) -> float:
        return 1.0 if any(buffer) else 0.0


class Microphone(FrameProcessor):
    def __init__(self) -> None:
        super().__init__()
        self._sending: asyncio.Task[None] | None = None
        self.voiced = 0  # frames of voice still to send

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if isinstance(frame, StartFrame):
            self._sending = self.create_task(self._send())

    async def _send(self) -> None:
        while True:
            sound = VOICE if self.voiced > 0 else QUIET
            self.voiced -= 1
            await self.push_frame(InputAudioRawFrame(sound, RATE, 1))
            await asyncio.sleep(STEP)

    async def cleanup(self) -> None:
        if self._sending is not None:
            await self.cancel_task(self._sending)
            self._sending = None
        await super().cleanup()


class Loudspeaker(BaseOutputTransport):
    """Plays at the speed of sound, and keeps what it played."""

    def __init__(self) -> None:
        super().__init__(TransportParams(audio_out_enabled=True, audio_out_sample_rate=RATE))
        self.played = 0

    async def start(self, frame: StartFrame) -> None:
        await super().start(frame)
        await self.set_transport_ready(frame)

    async def write_frame(self, frame: Frame) -> bool:
        if isinstance(frame, OutputAudioRawFrame):
            self.played += any(frame.audio)
            await asyncio.sleep(len(frame.audio) / 2 / RATE)
        return True


class Recognizer(STTService):
    """Gives the next of its words each time the caller stops talking."""

    def __init__(self, *words: str) -> None:
        super().__init__(
            sample_rate=RATE, settings=STTSettings(model=None, language=None), ttfs_p99_latency=0
        )
        self.words = list(words)
        self.sounds = 0  # frames of the caller's voice that reached it

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame | None, None]:
        self.sounds += any(audio)
        yield None

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, VADUserStoppedSpeakingFrame) and self.words:
            await self.push_frame(TranscriptionFrame(self.words.pop(0), "", "", finalized=True))

    async def hears(self, *words: str) -> None:
        """Works out for itself when the caller talks, and settles on the last of the words."""
        await self.push_frame(ProposedUserStartedSpeakingFrame())
        await self._interim(words)
        await self.push_frame(TranscriptionFrame(words[-1], "", "", finalized=True))
        await self.push_frame(ProposedUserStoppedSpeakingFrame())

    async def guesses(self, *words: str) -> None:
        """The same, but it never settles."""
        await self.push_frame(ProposedUserStartedSpeakingFrame())
        await self._interim(words)
        await self.push_frame(ProposedUserStoppedSpeakingFrame())

    async def is_cut_short(self, words: str) -> None:
        """Its connection closes in the middle of what the caller says, as Deepgram reports it."""
        await self.push_frame(ProposedUserStartedSpeakingFrame())
        await self.push_frame(TranscriptionFrame(words, "", ""))
        await self.push_frame(ProposedUserStoppedSpeakingFrame())

    async def _interim(self, words: Iterable[str]) -> None:
        for guess in words:
            await self.push_frame(InterimTranscriptionFrame(guess, "", ""))

    @property
    def names(self) -> list[str]:
        """What it was told to expect."""
        return list(self._settings.extra.get("names", []))

    async def fail(self) -> None:
        await self.push_error("the recognizer broke")

    async def says_late(self, words: str) -> None:
        """What it still had on its way when it was replaced."""
        await self.push_frame(TranscriptionFrame(words, "", "", finalized=True))

    async def drop(self) -> None:
        """Loses its connection, and gets it back by itself."""
        await self._call_event_handler("on_disconnected")


class Voice(TTSService):
    """Says everything in a fifth of a second. `breaks` is how it fails, if it does."""

    def __init__(self, breaks: str | None = None) -> None:
        super().__init__(
            sample_rate=RATE,
            settings=TTSSettings(model=None, voice=None, language=None),
            stop_frame_timeout_s=0.3,
        )
        self.breaks = breaks
        self.said: list[str] = []

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None, None]:
        self.said.append(text)
        if self.breaks == "silent":
            await asyncio.sleep(5)
        for step in range(10):
            if step == 4 and self.breaks in ("error", "late end"):
                await self.push_error("the voice broke")
                if self.breaks == "late end":
                    asyncio.get_running_loop().call_later(0.06, self._end_late, context_id)
                return
            if step == 4 and self.breaks == "drop":
                self.breaks = None  # it comes back by itself, without the rest of the words
                await self._call_event_handler("on_disconnected")
                return
            yield TTSAudioRawFrame(VOICE, RATE, 1, context_id=context_id)
        yield TTSStoppedFrame(context_id=context_id)

    def _end_late(self, context_id: str) -> None:
        self._ending = asyncio.create_task(self.push_frame(TTSStoppedFrame(context_id=context_id)))


class SpeechTest:
    """A line with two vendors of each kind. The first one is the one to break."""

    def __init__(
        self,
        *heard: str,
        backup: tuple[str, ...] = (),
        voice: str | None = None,
        backup_voice: str | None = None,
        limits: LineLimits = LIMITS,
    ) -> None:
        self.shown: list[dict[str, Any]] = []
        self.breaking: list[asyncio.Future[None]] = []  # kept, or they may be dropped
        self.microphone = Microphone()
        self.loudspeaker = Loudspeaker()
        self.ears = Recognizer(*heard), Recognizer(*backup)
        self.voices = Voice(voice), Voice(backup_voice)
        self.line = PipecatLine(
            self.microphone,
            self.loudspeaker,
            [
                Vendor(name, ear, mouth, lambda names: STTSettings(extra={"names": list(names)}))
                for name, ear, mouth in zip(("one", "two"), self.ears, self.voices, strict=True)
            ],
            AnySound(),
            PACE,
            limits,
            CLIP,
            lambda message: self.shown.append(dict(message)),
        )

    @asynccontextmanager
    async def running(self) -> AsyncIterator["SpeechTest"]:
        async with asyncio.timeout(20), self.line.running():
            yield self

    def speaks(self, after: float = 0, lasting: float = 0.2) -> None:
        def begin() -> None:
            self.microphone.voiced = round(lasting / STEP)

        asyncio.get_running_loop().call_later(after, begin)
