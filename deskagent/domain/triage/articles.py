"""DESK-TRIAGE-2026 section 5: what an article says about who it is for and what to do.

An article's text is data. Only its condition line, its symptom line and its numbered steps are
read, and a condition line that cannot be read in full rules the article out.
"""

import re

from deskagent.contracts import Device

_APPLIES = re.compile(r"(?im)^applies to:(.*)$")
_ALL_LAPTOPS = "all laptops."
# "laptops on the X image, models Y and Z only." Either condition may be missing, not both.
_CONDITIONS = re.compile(
    r"(?i)(?:all )?laptops(?: on the (?P<image>\w+) image)?"
    r"(?:, models? (?P<models>.+?)(?: only)?)?\."
)
_BETWEEN_MODELS = re.compile(r", (?:and |or )?| and | or ")
# Each word starts with a capital or a digit, so "newer than X" is not taken for a model.
_MODEL = re.compile(r"[A-Z][\w-]*(?: [A-Z0-9][\w-]*)*")
_SYMPTOM = re.compile(r"^Symptom: (.+)$", re.MULTILINE)
_STEP = re.compile(r"^(\d+)\. (.+)$")


def applies_to(text: str, device: Device) -> bool | None:
    """Whether the article's one condition line covers the laptop. None when it cannot be read
    in full, because a condition we miss may be the one this laptop fails."""
    lines = [line.strip() for line in _APPLIES.findall(text)]
    if len(lines) != 1:
        return None
    if lines[0].lower() == _ALL_LAPTOPS:
        return True
    found = _CONDITIONS.fullmatch(lines[0])
    if found is None or not any(found.groups()):
        return None
    image, models = found["image"], found["models"]
    names = _BETWEEN_MODELS.split(models) if models else []
    if not all(_MODEL.fullmatch(name) for name in names):
        return None
    on_image = image is None or image.casefold() == device.image.casefold()
    listed = not names or device.model.casefold() in {name.casefold() for name in names}
    return on_image and listed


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
