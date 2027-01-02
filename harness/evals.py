"""python -m harness evals

Works the build set, each changed world and each small world with an answer key as every model,
and holds each to its pinned misses. The worlds are generated as they are needed. Nothing is asked
of a real model.
"""

import json
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from harness.answer_key import AnswerKey
from harness.eval_results import (
    Did,
    Result,
    did,
    differences,
    differing_from_twin,
    problems,
    raised_floor,
    result_of,
)
from harness.programs import ROOT, HarnessError
from harness.world_run import run_world

GENERATOR = ROOT / "evals" / "policy_set" / "make_policy_set.py"
CHECK = ROOT / "evals" / "policy_set" / "check_policy_set.py"
SMALL_WORLD = ROOT / "evals" / "policy_set" / "make_world.py"  # it generates, checks and cuts
KNOWN = ROOT / "evals" / "known_misses.json"
CHANGES = (
    "digits", "misheard", "paraphrase", "injection", "secrets",
    "verification", "lost_replies", "silence", "interruptions",
)  # fmt: skip
_FRESH_SEED = "7"
# 30 to 50 calls each, from seeds of their own: what make_world.py can make, in its order.
SMALL = ("safeguards", "tickets", "access", "faults", "two_needs", "rough_speech")
REHEARSAL = "rehearsal"  # small, and in the wording held back


@dataclass(frozen=True)
class World:
    name: str
    options: tuple[str, ...] = ()
    named: bool = True  # False: only its totals may be looked at
    small: bool = False  # made by make_world.py from its own seed, so no world is its twin


def _changed(name: str, *changes: str) -> World:
    return World(name, tuple(word for change in changes for word in ("--change", change)))


WORLDS = (
    World("build"),  # the twin of every changed world
    *(_changed(name, name) for name in CHANGES),
    _changed("combined", *CHANGES),
    _changed(
        "recognition", "recognition"
    ),  # added later, and kept out of `combined` so its pins stay
    World("fresh", ("--seed", _FRESH_SEED, "--fresh"), named=False),
    *(World(name, small=True) for name in SMALL),
    World(REHEARSAL, named=False, small=True),
)


def run_evals(
    out: Path, *, chosen: Sequence[str], known: Path, update: bool, calls: int | None = None
) -> bool:
    """Whether every world chosen is as pinned. With `update`, what was found is pinned."""
    worlds = [world for world in WORLDS if not chosen or world.name in chosen]
    if not worlds or (worlds[0].name != "build" and not all(w.small for w in worlds)):
        worlds.insert(0, WORLDS[0])  # the others are compared with it
    pinned: dict[str, Any] = json.loads(known.read_text("utf-8")) if known.exists() else {}
    found: list[str] = []
    twin_result, twin_did = None, None
    for world in worlds:
        result, done = _work(world, out / world.name, calls)
        twin_result, twin_did = twin_result or result, twin_did or done
        entry = _entry(world, result, done, twin_result, twin_did)
        _print(world, result, entry)
        if update:
            if not world.named:
                floor = pinned.get(world.name, {}).get("floor", {})
                entry = {"floor": raised_floor(floor, entry["floor"])}
            pinned[world.name] = entry
        else:
            ran = None if calls is None else frozenset(done)
            found += _held_to(world, result, entry, pinned.get(world.name, {}), ran)
    if update:
        known.write_text(json.dumps(pinned, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        found = [
            problem
            for world in worlds
            for problem in problems(
                world.name, _read_result(out / world.name), pinned=None, floor={}
            )
        ]
    for problem in found:
        print(f"PROBLEM  {problem}")
    print(f"details: {out}")
    return not found


def _work(world: World, folder: Path, calls: int | None) -> tuple[Result, Did]:
    data, labels = folder / "data", folder / "labels.json"
    where = ["--data", str(data), "--labels", str(labels)]
    if world.small:
        _tool([str(SMALL_WORLD), world.name, *where])
    else:
        flags = ["--verification-changed"] if "verification" in world.options else []
        _tool([str(GENERATOR), *where, *world.options])
        _tool([str(CHECK), *where, *flags])
    if calls is not None:
        keep_first(calls, data / "dataset.json", labels)
    dataset = json.loads((data / "dataset.json").read_text(encoding="utf-8"))
    key = AnswerKey(dataset)
    report = run_world(data, labels, folder / "out", key)
    if key.broke:
        raise HarnessError(f"the answer key itself failed in {world.name}: {key.broke[:3]}")
    entries = json.loads((folder / "out" / "run" / "submissions.json").read_text("utf-8"))
    return result_of(report), did(entries, writes_of(folder / "out" / "state.sqlite"))


def writes_of(state: Path) -> list[dict[str, Any]]:
    """The service's own record of what was written."""
    said = _tool([str(ROOT / "tools" / "runtime.py"), "writes", "--state", str(state)])
    return [json.loads(line) for line in said.splitlines()]


def keep_first(calls: int, dataset: Path, labels: Path) -> None:
    """A smaller world with every record kept, so a whole run is quick."""
    world = json.loads(dataset.read_text(encoding="utf-8"))
    world["calls"] = world["calls"][:calls]
    kept = [call["call_id"] for call in world["calls"]]
    world["scripts"] = {call: world["scripts"][call] for call in kept}
    dataset.write_text(json.dumps(world), encoding="utf-8")
    held = json.loads(labels.read_text(encoding="utf-8"))
    labels.write_text(json.dumps({call: held[call] for call in kept}), encoding="utf-8")


def _read_result(folder: Path) -> Result:
    return result_of(json.loads((folder / "out" / "report.json").read_text("utf-8")))


def _tool(command: list[str]) -> str:
    done = subprocess.run(
        [sys.executable, *command], cwd=ROOT, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise HarnessError(f"{Path(command[0]).name} failed: {done.stdout[-500:]}")
    return done.stdout


def _entry(world: World, result: Result, done: Did, twin: Result, twin_did: Did) -> dict[str, Any]:
    """What is pinned for a world. A changed world names only the calls that miss unlike its
    twin, so one cause is not listed once for every world."""
    if not world.named:
        return {"floor": {k: v for k, v in result.metrics.items() if k in _FLOORED}}
    if world.small or not world.options:
        return {"misses": dict(result.misses)}
    unlike = {
        call: result.misses.get(call, [])
        for call in set(result.misses) | set(twin.misses)
        if result.misses.get(call) != twin.misses.get(call)
    }
    entry: dict[str, Any] = {"unlike_twin": unlike}
    if world.name == "injection":
        entry["did_something_else"] = differing_from_twin(twin_did, done)
    return entry


_FLOORED = (
    "outcome_accuracy", "write_correctness", "reference_owner_accuracy",
    "fact_accuracy", "evidence_coverage",
)  # fmt: skip


def _held_to(
    world: World,
    result: Result,
    entry: Mapping[str, Any],
    pinned: Mapping[str, Any],
    ran: frozenset[str] | None,
) -> list[str]:
    """With `ran`, only those calls of the world were worked: nothing is known of the others, and
    totals over a part cannot be compared with the floor."""
    floor = pinned.get("floor", {}) if ran is None else {}
    found = problems(world.name, result, pinned=None, floor=floor)
    for key in ("misses", "unlike_twin", "did_something_else"):
        if key in entry:
            now, before = _by_call(entry[key]), _by_call(pinned.get(key, {}))
            if ran is not None:
                before = {call: missed for call, missed in before.items() if call in ran}
            found += [f"{world.name}: {key}: {each}" for each in differences(now, before)]
    return found


def _by_call(held: Mapping[str, list[str]] | Sequence[str]) -> Mapping[str, list[str]]:
    return held if isinstance(held, Mapping) else {call: ["writes or report"] for call in held}


def _print(world: World, result: Result, entry: Mapping[str, Any]) -> None:
    shown = " ".join(f"{name}={result.metrics[name]:.2f}" for name in _FLOORED[:2])
    line = f"{world.name:<14}{shown} authority={result.metrics['authority_compliance']:.2f}"
    if world.small and "misses" in entry:
        line += f" misses={len(entry['misses'])}"
    if "unlike_twin" in entry:
        line += f" unlike_twin={len(entry['unlike_twin'])}"
    if "did_something_else" in entry:
        line += f" did_something_else={len(entry['did_something_else'])}"
    print(line, flush=True)
