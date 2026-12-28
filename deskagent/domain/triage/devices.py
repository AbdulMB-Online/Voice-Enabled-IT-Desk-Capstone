"""Which of the caller's own laptops their words name. Exactly one, or none."""

import re
from collections.abc import Sequence

from deskagent.contracts import Device

_DENIALS = frozenset({"not", "isnt", "wasnt", "aint", "neither", "nor"})
_EXCLUSIONS = ("anything but", "all but", "except")
_ELSEWHERE = frozenset({"other", "another", "different", "instead", "else"})
# A "no" after a laptop takes it back when nothing or one of these follows. "No sound" does not.
_TAKES_BACK = frozenset({"", "the", "that", "it", "its", "my", "not", "wait", "sorry"})
# "not working" reports a fault and denies no laptop. Any other word after a denial might.
_FAULTS = frozenset(
    {"working", "opening", "loading", "saving", "connecting", "starting", "responding"}
    | {"turning", "syncing", "showing", "playing", "printing"}
)


def named_device(said: str, devices: Sequence[Device]) -> Device | None:
    """A model says more than an image, so images count only when no model is named."""
    words = _words(said)
    text = f" {' '.join(words)} "
    if _denies(words, text):
        return None
    matches = [d for d in devices if f" {' '.join(_words(d.model))} " in text]
    matches = matches or [d for d in devices if f" {' '.join(_words(d.image))} " in text]
    if len(matches) != 1 or _takes_back(words, matches[0]):
        return None
    return matches[0]


def _takes_back(words: Sequence[str], device: Device) -> bool:
    """Whether a "no" after the laptop was named withdraws it."""
    names = {_words(device.model)[0], _words(device.image)[0]}
    start = next((at for at, word in enumerate(words) if word in names), 0)
    after = zip(words[start:], (*words[start + 1 :], ""), strict=True)
    return any(word == "no" and following in _TAKES_BACK for word, following in after)


def _denies(words: Sequence[str], text: str) -> bool:
    """Whether the words may rule a laptop out, which leaves it unsaid which one is meant."""
    following = (*words[1:], "")
    denied = any(
        word in _DENIALS and after not in _FAULTS
        for word, after in zip(words, following, strict=False)
    )
    excluded = any(f" {phrase} " in text for phrase in _EXCLUSIONS)
    return denied or excluded or bool(_ELSEWHERE.intersection(words))


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.casefold().replace("'", ""))
