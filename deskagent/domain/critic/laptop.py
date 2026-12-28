"""Which of the requester's laptops their words mean. Exactly one, or none.

The Critic's own reading, so a mistake in Triage's does not pass its own review. Words that may
rule a laptop out, or point to another one, settle nothing.
"""

import re
from collections.abc import Sequence

from deskagent.contracts import Device

_DENIALS = frozenset({"not", "isnt", "wasnt", "aint", "neither", "nor"})
_ELSEWHERE = frozenset({"other", "another", "different", "instead", "else"})
_EXCLUSIONS = ("anything but", "all but", "except")
# "not working" reports a fault and rules no laptop out.
_FAULTS = frozenset(
    {"working", "opening", "loading", "saving", "connecting", "starting", "responding"}
    | {"turning", "syncing", "showing", "playing", "printing"}
)
# After a laptop, "no" takes it back when nothing or one of these follows. "No sound" does not.
_TAKES_BACK = frozenset({"", "the", "that", "it", "its", "my", "not", "wait", "sorry"})


def laptop_named(said: str, devices: Sequence[Device]) -> Device | None:
    """A model says more than an image, so images count only when no model is named."""
    words = re.findall(r"[a-z0-9]+", said.casefold().replace("'", ""))
    text = f" {' '.join(words)} "
    found = _mentioned(text, devices, "model") or _mentioned(text, devices, "image")
    if len(found) != 1:
        return None
    device, at = found[0]
    return None if _ruled_out(words, text, text[:at].split()) else device


def _mentioned(text: str, devices: Sequence[Device], field: str) -> list[tuple[Device, int]]:
    """Each device whose model or image is in the text, and where."""
    named = []
    for device in devices:
        name = " ".join(re.findall(r"[a-z0-9]+", str(getattr(device, field)).casefold()))
        at = text.find(f" {name} ")
        if at >= 0:
            named.append((device, at))
    return named


def _ruled_out(words: Sequence[str], text: str, before: Sequence[str]) -> bool:
    pairs = list(zip(words, (*words[1:], ""), strict=True))
    denied = any(word in _DENIALS and after not in _FAULTS for word, after in pairs)
    taken_back = any(word == "no" and after in _TAKES_BACK for word, after in pairs[len(before) :])
    excluded = any(f" {phrase} " in text for phrase in _EXCLUSIONS)
    return denied or taken_back or excluded or bool(_ELSEWHERE.intersection(words))
