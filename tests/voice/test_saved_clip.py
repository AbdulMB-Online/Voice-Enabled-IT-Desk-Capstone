"""The clip that is played once no speech vendor is left (VOI-12)."""

import json
from hashlib import sha256

from deskagent.adapters.voice.clip import SPEECH_LOST, speech_lost
from deskagent.agents.spoken_config import load_spoken

MADE = json.loads(SPEECH_LOST.with_suffix(".json").read_text("utf-8"))


def test_clip_was_made_from_the_words_the_page_shows() -> None:
    """After a change to the words, make the clip again: docs/components/voice.md."""
    sound = sha256(SPEECH_LOST.read_bytes()).hexdigest()

    assert (MADE["words"], MADE["sha256"]) == (load_spoken().live.speech_lost, sound)


def test_clip_is_a_few_seconds_long() -> None:
    clip = speech_lost("words")

    assert 3 < len(clip.sound) / 2 / clip.rate < 10
