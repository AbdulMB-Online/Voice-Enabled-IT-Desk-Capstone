"""The sentence that is played when no speech vendor is left, kept as sound in the repository."""

import wave
from dataclasses import dataclass
from pathlib import Path

SPEECH_LOST = Path(__file__).with_name("speech_lost.wav")


@dataclass(frozen=True)
class Clip:
    words: str
    sound: bytes  # 16-bit, one channel
    rate: int


def speech_lost(words: str, path: Path = SPEECH_LOST) -> Clip:
    with wave.open(str(path), "rb") as held:
        return Clip(words, held.readframes(held.getnframes()), held.getframerate())
