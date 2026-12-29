"""Which of the requester's laptops their words mean. Exactly one, or none.

The Critic's own reading, so a mistake in Triage's does not pass its own review. It accepts a
reply only when each word is part of a laptop's name, a fault, or known to change nothing.
"""

import re
from collections.abc import Sequence

from deskagent.contracts import Device

_FILLERS = frozenset(
    {"a", "am", "an", "and", "but", "er", "erm", "got", "has", "have", "i", "image", "im", "is"}
    | {"it", "its", "laptop", "model", "my", "ok", "okay", "on", "one", "please", "thank"}
    | {"thanks", "thats", "the", "uh", "um", "with", "yeah"}
    | {"yep", "yes", "you"}
)
# A fault says "not" or "no" and rules no laptop out.
_FAULT = re.compile(
    r" (?:(?:not|isnt) (?:working|opening|loading|saving|connecting|starting|responding"
    r"|turning|syncing|showing|playing|printing)"
    r"|(?:does not|doesnt|will not|wont) (?:work|turn on|start|open|load|connect|save)"
    r"|no sound)(?= )"
)
# A reply to a question may open with "no". Later, it may take a laptop back.
_OPENING_NO = re.compile(r"^(?: (?:no|nope)(?= ))+")


def laptop_named(said: str, devices: Sequence[Device]) -> Device | None:
    """The one laptop that has every model and image in the words."""
    # Faults first, so the "no" of "no sound" is not taken as an answer.
    words = _OPENING_NO.sub("", _FAULT.sub("", _spaced(said))).split()
    names = [
        (_spaced(name).split(), device)
        for device in devices
        for name in (device.model, device.image)
        if _spaced(name).split()  # an empty one would match everywhere and never move on
    ]
    meant: list[set[str]] = []
    at = 0
    while at < len(words):
        here = [(name, d) for name, d in names if words[at : at + len(name)] == name]
        if here:
            longest = max(len(name) for name, _ in here)
            meant.append({d.device_id for name, d in here if len(name) == longest})
            at += longest
        elif words[at] in _FILLERS:
            at += 1
        else:
            return None
    fits = set.intersection(*meant) if meant else set()
    return next((d for d in devices if d.device_id in fits), None) if len(fits) == 1 else None


def _spaced(text: str) -> str:
    plain = re.sub("['\u2019]", "", text.casefold())
    return f" {' '.join(re.findall(r'[a-z0-9]+', plain))} "
