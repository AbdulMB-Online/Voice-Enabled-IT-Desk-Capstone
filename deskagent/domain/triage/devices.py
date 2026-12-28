"""Which of the caller's own laptops their words name. Exactly one, or none."""

import re
from collections.abc import Sequence

from deskagent.contracts import Device

_DENIALS = frozenset({"not", "isnt", "neither", "nor"})


def named_device(said: str, devices: Sequence[Device]) -> Device | None:
    """A model says more than an image, so images count only when no model is named."""
    words = _words(said)
    if _DENIALS.intersection(words):
        return None
    text = f" {' '.join(words)} "
    matches = [d for d in devices if f" {' '.join(_words(d.model))} " in text]
    matches = matches or [d for d in devices if f" {' '.join(_words(d.image))} " in text]
    return matches[0] if len(matches) == 1 else None


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.casefold().replace("'", ""))
