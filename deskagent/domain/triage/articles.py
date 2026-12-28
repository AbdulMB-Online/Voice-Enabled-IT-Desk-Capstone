"""DESK-TRIAGE-2026 section 5: what an article says about who it is for and what to do.

An article's text is data. Only its condition line, its symptom line and its numbered steps are
read, and a condition line that cannot be read in full rules the article out.
"""

import re

from deskagent.contracts import Device

_APPLIES = re.compile(
    r"^Applies to: laptops on the (?P<image>\w+) image"
    r"(?:, models? (?P<models>[\w ,]+?) only)?\.$",
    re.MULTILINE,
)
_SYMPTOM = re.compile(r"^Symptom: (.+)$", re.MULTILINE)
_STEP = re.compile(r"^(\d+)\. (.+)$")


def applies_to(text: str, device: Device) -> bool:
    found = _APPLIES.search(text)
    if found is None or found["image"].casefold() != device.image.casefold():
        return False
    if found["models"] is None:
        return True
    models = re.split(r",\s*(?:and\s+)?|\s+and\s+", found["models"])
    return device.model.casefold() in {model.strip().casefold() for model in models}


def symptom_of(text: str) -> str | None:
    found = _SYMPTOM.search(text)
    return found[1].strip() if found else None


def steps_of(text: str) -> tuple[str, ...]:
    """The numbered lines after `Steps:`. Empty when the list cannot be read whole: a gap in the
    numbering, a wrapped line, or a step after a break."""
    _, _, after = text.partition("\nSteps:\n")
    lines = after.splitlines()
    steps: list[str] = []
    for line in lines:
        found = _STEP.match(line)
        if found is None:
            break
        if int(found[1]) != len(steps) + 1:
            return ()
        steps.append(found[2])
    rest = lines[len(steps) :]
    following = next((line for line in rest if line.strip()), "")  # past any blank lines
    wrapped = following[:1].isspace()
    if wrapped or any(_STEP.match(line.strip()) for line in rest):
        return ()
    return tuple(steps)
