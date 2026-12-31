"""Copies a caller's words out of their speech, knowing what the call generator meant.

The desk checks whatever a model returns against what was heard, so each detail here is a run of
words from the speech. A misheard name is copied as it was heard. It knows the generator's
phrasing, such as how a caller moves on to a second need.
"""

import difflib
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from functools import partial
from typing import Any

from deskagent.agents.caller_reading import CallerWords, NeedWords

_DIGIT = "(?:zero|oh|one|two|three|four|five|six|seven|eight|nine|[0-9])"
_TICKET = re.compile(rf"\b(?:(?:double )?{_DIGIT})(?: (?:double )?{_DIGIT}){{2,}}\b")
_NEXT_NEED = re.compile(r" (?:and second|and while i have you|oh and separately|also) ")
_HEADS = "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|forty|[0-9]+"
_SCOPE = re.compile(
    rf"\b(?:{_HEADS}) (?:of us|people)\b(?: including me)?|\b(?:just|only) me\b"
    rf"|\bme and (?:{_HEADS}) others?\b|\bcounting me thats (?:{_HEADS}) people\b"
)
_CLOCK = re.compile(r"\bby ((?:\w+)(?: thirty| fifteen)? [ap]m)\b")
# As asked for, and as a recognizer mishears it.
_LEVELS = {
    "read-only": ("read only", "red only"),
    "contributor": ("contributor", "contribute a"),
}
_CLOSE_ENOUGH = 0.6  # how alike a heard name must be to the one meant


class CallerWordsKey:
    """What a model that reads every word correctly would copy out."""

    def __init__(self, world: Mapping[str, Any]) -> None:
        self._resources = {key: each["name"].lower() for key, each in world["resources"].items()}
        self._services = {key: each["name"].lower() for key, each in world["services"].items()}
        self._people = {key: each["name"].lower() for key, each in world["employees"].items()}
        self._delegates = {key: each["delegates"] for key, each in world["employees"].items()}

    def opening(self, script: Mapping[str, Any], heard: Sequence[str]) -> CallerWords:
        """`heard` is each guess at the opening, the likeliest first."""
        needs = script["truth"]["needs"]
        parts = _NEXT_NEED.split(heard[0])
        if len(parts) != len(needs):
            if len(needs) > 1 and script.get("interrupt"):
                needs = needs[:1]  # the caller raises the other one later, by interrupting
            parts = [heard[0]] * len(needs)
        others = parts if len(parts) > 1 and parts[0] != parts[1] else None
        found = tuple(
            self.need(truth, [part] if others else heard, script["caller"])
            for truth, part in zip(needs, parts, strict=True)
        )
        return CallerWords(needs=found)

    def interrupted(self, script: Mapping[str, Any], heard: Sequence[str]) -> CallerWords:
        """The second need, when this is the caller raising it. Code reads everything else."""
        needs = script["truth"]["needs"]
        raised = [guess["text"] for guess in script.get("interrupt") or []]
        opened = [guess["text"] for guess in script.get("opening") or []][:1]
        said_already = any(len(_NEXT_NEED.split(text)) == len(needs) for text in opened)
        if len(needs) < 2 or said_already or not set(raised) & set(heard):
            return CallerWords()
        return CallerWords(needs=(self.need(needs[1], heard, script["caller"]),))

    def need(self, truth: Mapping[str, Any], heard: Sequence[str], caller: str) -> NeedWords:
        said: dict[str, str | None] = {}
        kind = truth["need"]
        if kind == "access":
            said["resource"] = self._name(self._resources, truth["resource_id"], heard)
            said["access_level"] = _first(heard, lambda text: _level(truth["level"], text))
            said["deadline"] = _first(heard, lambda text: _group(_CLOCK, text, 1))
        elif kind == "status":
            said["ticket_ref"] = _first(heard, lambda text: _group(_TICKET, text, 0))
            said["deadline"] = _first(heard, lambda text: _group(_CLOCK, text, 1))
            said["principal"] = self._acted_for(caller, heard)
        elif kind == "problem":
            said["service"] = self._name(self._services, truth["service_id"], heard)
            said["symptom"] = heard[0]
            said["scope"] = _first(heard, lambda text: _group(_SCOPE, text, 0))
        return NeedWords.model_validate({"statement": heard[0], **said})

    def person(self, accepted: Sequence[str], heard: Sequence[str]) -> str | None:
        """The words for the person a caller agrees to, as they were heard."""
        for name in self._people.values():
            if name.replace(" ", "") in accepted:
                return _first(heard, partial(_exact, name)) or _first(
                    heard, partial(_nearest, name)
                )
        return None

    def _acted_for(self, caller: str, heard: Sequence[str]) -> str | None:
        """Someone the caller named and is a delegate of. A name alone is not acting for them."""
        for key, name in self._people.items():
            if caller in self._delegates[key] and (found := _first(heard, partial(_exact, name))):
                return found
        return None

    def _name(self, names: Mapping[str, str], meant: str, heard: Sequence[str]) -> str | None:
        """The name meant, or another record's when that is what was heard, or the nearest."""
        wanted = names[meant]
        for name in (wanted, *names.values()):
            if found := _first(heard, partial(_exact, name)):
                return found
        return _first(heard, lambda text: _nearest(wanted, text))


def _first(heard: Iterable[str], find: Callable[[str], str | None]) -> str | None:
    return next((found for text in heard if (found := find(text))), None)


def _exact(wanted: str, text: str) -> str | None:
    return wanted if re.search(rf"\b{re.escape(wanted)}\b", text) else None


def _group(pattern: re.Pattern[str], text: str, group: int) -> str | None:
    found = pattern.search(text)
    return found.group(group) if found else None


def _level(level: str, text: str) -> str | None:
    return next((words for words in _LEVELS[level] if _exact(words, text)), None)


def _nearest(wanted: str, text: str) -> str | None:
    words, size = text.split(), len(wanted.split())
    runs = (
        " ".join(words[at : at + length])
        for length in (size, size + 1)
        for at in range(len(words) - length + 1)
    )
    scored = [(difflib.SequenceMatcher(None, wanted, run).ratio(), run) for run in runs]
    best = max(scored, default=(0.0, ""))
    return best[1] if best[0] >= _CLOSE_ENOUGH else None
