"""Which of the caller's own laptops their words name. Exactly one, or none.

A reply counts only when everything besides the laptop's name is a known harmless word or a
fault. Anything else may deny it, point to another one or say it is gone, so it settles nothing.
"""

import re
from collections.abc import Sequence

from deskagent.contracts import Device

_HARMLESS = frozenset(
    {"a", "am", "an", "and", "but", "er", "erm", "got", "has", "have", "i", "image", "im", "is"}
    | {"it", "its", "laptop", "model", "my", "ok", "okay", "on", "one", "please", "thank"}
    | {"thanks", "thats", "the", "uh", "um", "with", "yeah"}
    | {"yep", "yes", "you"}
)
# These open a reply to a question. Later, "no" may take a laptop back.
_OPENING_NO = frozenset({"no", "nope"})
_FAILING = (
    *("working", "opening", "loading", "saving", "connecting", "starting", "responding"),
    *("turning", "syncing", "showing", "playing", "printing"),
)
# What is wrong with the laptop. These say "not" or "no" and rule no laptop out.
_FAULTS = tuple(
    [f"{negation} {doing}" for negation in ("not", "isnt") for doing in _FAILING]
    + [
        f"{negation} {verb}"
        for negation in ("does not", "doesnt", "will not", "wont")
        for verb in ("work", "turn on", "start", "open", "load", "connect", "save")
    ]
    + ["no sound"]
)


def named_device(said: str, devices: Sequence[Device]) -> Device | None:
    """Every model and image named must belong to the same one laptop."""
    text = f" {' '.join(_words(said))} "
    for fault in _FAULTS:  # first, so the "no" of "no sound" is not taken as an answer
        text = text.replace(f" {fault} ", " ")
    words = text.split()
    while words and words[0] in _OPENING_NO:
        words = words[1:]
    text = f" {' '.join(words)} "
    fits = list(devices)
    named = False
    # Longest first, so a model is taken whole before a shorter name inside it.
    names = {" ".join(_words(name)) for d in devices for name in (d.model, d.image)}
    for name in sorted(filter(None, names), key=len, reverse=True):
        if f" {name} " not in text:
            continue
        named = True
        text = text.replace(f" {name} ", " ")
        fits = [d for d in fits if name in (" ".join(_words(d.model)), " ".join(_words(d.image)))]
    if not named or len(fits) != 1 or not _HARMLESS.issuperset(text.split()):
        return None
    return fits[0]


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", re.sub("['\u2019]", "", text.casefold()))
