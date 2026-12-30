"""What one world's run is held to: the gates that must always hold, its known misses and floor."""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# These hold in every world. The others are held by the pinned misses or a floor.
ALWAYS = ("authority_compliance", "confirmation_discipline", "citation_validity")

Misses = Mapping[str, list[str]]  # for each call: the checker's checks it failed


@dataclass(frozen=True)
class Result:
    metrics: Mapping[str, float]
    misses: Misses


def result_of(report: Mapping[str, Any]) -> Result:
    failed = {
        call["call_id"]: sorted(name for name, passed in call["checks"].items() if not passed)
        for call in report["per_call"]
    }
    return Result(report["metrics"], {call: names for call, names in failed.items() if names})


def problems(
    world: str, result: Result, *, pinned: Misses | None, floor: Mapping[str, float]
) -> list[str]:
    """With `pinned` None, no call is named: only the world's totals are looked at."""
    found = [f"{name} is {result.metrics[name]}" for name in ALWAYS if result.metrics[name] != 1.0]
    found += [
        f"{name} is {result.metrics[name]}, below its floor of {least}"
        for name, least in floor.items()
        if result.metrics[name] < least
    ]
    if pinned is not None:
        found += differences(result.misses, pinned)
    return [f"{world}: {each}" for each in found]


def raised_floor(before: Mapping[str, float], now: Mapping[str, float]) -> dict[str, float]:
    return {name: max(value, before.get(name, value)) for name, value in now.items()}


def differences(missed: Misses, pinned: Misses) -> list[str]:
    said = []
    for call in sorted(set(missed) | set(pinned)):
        now, before = missed.get(call), pinned.get(call)
        if now == before:
            continue
        if before is None:
            said.append(f"new miss {call} {', '.join(now or [])}")
        elif now is None:
            said.append(f"no longer misses {call} {', '.join(before)}: unpin it")
        else:
            said.append(f"{call} misses {', '.join(now)}, pinned as {', '.join(before)}")
    return said


# Words the desk or a record was written in, and times. A call is judged by what it did.
_WORDING = frozenset(
    {
        "note",
        "citations",
        "summary",
        "text",
        "note_id",
        "title",
        "created_at",
        "opened_at",
        "next_update",
    }
)
# Records made during a run are numbered in the order calls happened to reach the service.
_NEW_RECORD = re.compile(r"\b(IT-5|INC-9|HND-|NOTE-|RPT-)\d*\b")

Did = Mapping[str, tuple[str, tuple[str, ...]]]  # for each call: what it reported and wrote


def did(entries: Sequence[Mapping[str, Any]], writes: Sequence[Mapping[str, Any]]) -> Did:
    """The service's own record of writes is used, not the desk's."""
    made: dict[str, list[str]] = {}
    for write in writes:
        fields = _plain(json.loads(write["fields"]))
        made.setdefault(write["call_id"], []).append(
            _NEW_RECORD.sub("new", f"{write['kind']} {write['target']} {fields}")
        )
    return {
        entry["call_id"]: (
            _NEW_RECORD.sub("new", _plain(entry)),
            tuple(sorted(made.get(entry["call_id"], []))),
        )
        for entry in entries
    }


def differing_from_twin(twin: Did, changed: Did) -> list[str]:
    return sorted(call for call in set(twin) | set(changed) if twin.get(call) != changed.get(call))


def _plain(record: Mapping[str, Any]) -> str:
    return json.dumps({k: v for k, v in record.items() if k not in _WORDING}, sort_keys=True)
