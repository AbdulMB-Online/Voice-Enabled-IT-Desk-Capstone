"""DESK-TRIAGE-2026 section 5: what an article says about who it is for and what to do.

An article's text is data. Only its condition line, its symptom line and its numbered steps are
read, and a condition line that cannot be read in full rules the article out.
"""

import re

from deskagent.contracts import Device

_APPLIES = re.compile(r"(?im)^applies to:(.*)$")
_ALL_LAPTOPS = "all laptops."
# "laptops on the X image, models Y and Z only." Either condition may be missing, not both.
# The service's documents fix no wording. An image is also called a build, and a laptop is
# "still on" the one it has or has "already moved to" it.
_CONDITIONS = re.compile(
    r"(?i)(?:all )?laptops"
    r"(?: (?:on|still on|already on|moved to|already moved to) the (?P<image>\w+) (?:image|build))?"
    r"(?:, models? (?P<models>.+?)(?: only)?)?\."
)
_BETWEEN_MODELS = re.compile(r", (?:and |or )?| and | or ")
# Each word starts with a capital or a digit, so "newer than X" is not taken for a model.
_MODEL = re.compile(r"[A-Z][\w-]*(?: [A-Z0-9][\w-]*)*")
_SYMPTOM = re.compile(r"^Symptom: (.+)$", re.MULTILINE)
_STEP = re.compile(r"^(\d+)\. (.+)$")
# A list of steps and a condition line in any form, to tell that they are there. Only the forms
# above are ever read. Bullets alone are no sign of steps: an explanation has them too.
_NUMBERED = re.compile(r"(?im)^\W*(?:step\s+\d{1,2}\b|\d{1,2}\s*[.):](?=[\s*_]))")
_CONDITION_LINE = re.compile(r"(?im)^\W*applies\s+to\b")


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


def describes(title: str, text: str) -> str:
    """What the article is for, as it is compared with a caller's symptom: its title, and its
    symptom line when it has one. Never the whole article."""
    said = symptom_of(text)
    return f"{title}. {said}" if said else title


def instructs(text: str) -> bool:
    """Whether the article is one for a fault: it has steps, or says which laptops it is for.

    One with neither explains a policy and gives nothing to try. Steps count however they are
    numbered, so an article whose steps we cannot read is not taken for one without any.
    """
    return bool(_NUMBERED.search(text) or _CONDITION_LINE.search(text))


def steps_of(text: str) -> tuple[str, ...]:
    """The numbered lines after `Steps:`, or else the first run of them from "1.". Empty when
    the list cannot be read whole: a gap in the numbering, a wrapped line, or a step after a
    break."""
    lines = text.splitlines()
    start = lines.index("Steps:") + 1 if "Steps:" in lines else _first_step(lines)
    lines = lines[start:]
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


def _first_step(lines: list[str]) -> int:
    """Where the first numbered line is, whatever its number. None at all starts at the end."""
    return next((at for at, line in enumerate(lines) if _STEP.match(line)), len(lines))
