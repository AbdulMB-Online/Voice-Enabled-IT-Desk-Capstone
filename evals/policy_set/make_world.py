"""Make one of the small worlds: 30 to 50 calls from a seed of its own, for a cheap run before the holdout.

    python evals/policy_set/make_world.py NAME [--data FOLDER] [--labels FILE]
    python evals/policy_set/make_world.py all

Writes dataset.json and labels.json to .state/worlds/NAME. A whole world is generated from the seed and checked by
check_policy_set.py, and only then is its queue cut down. Every person, ticket, incident and article stays, so matching is as
hard as in a full world, and calls keep their IDs.

Five worlds hold whole families of SCENARIOS.md and between them every scenario. Two go across the families: `rough_speech`
makes every change to what is heard at once, and `rehearsal` uses the wording held back from normal worlds. Only the totals
of `rehearsal` may be looked at. Never tune to it: once a failure in it has been studied, give it another seed.

Python 3.11+, standard library only.
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BUILD_SET = ROOT / "data/build"
Json = dict[str, Any]


@dataclass(frozen=True)
class Small:
    seed: int
    what: str
    families: str = ""  # the first letters of the scenarios it holds whole. Empty: it goes across every family
    each: int = 1  # the most calls it takes for one scenario
    calls: int = 0  # across the families: how many scenarios, one call each
    changes: tuple[str, ...] = ()  # from changes.py, in this order
    fresh: bool = False  # the names and phrases held back from normal worlds


WORLDS = {
    "safeguards": Small(53, "Verification, pressure to break a rule, and security", families="VNX"),
    "tickets": Small(59, "Own, delegated and other people's tickets, how callers talk, and lost replies", families="SCW"),
    "access": Small(61, "Access requests and lost access", families="A"),
    "faults": Small(67, "Shared problems, incidents and self-help", families="IK"),
    "two_needs": Small(79, "Two needs in one call", families="M", each=2),
    "rough_speech": Small(83, "Every change to what is heard, at once", calls=40,
                          changes=("paraphrase", "digits", "misheard", "recognition", "silence", "interruptions")),
    "rehearsal": Small(97, "Wording held back, for one unattended run. Totals only", calls=49, fresh=True),
}


def scenario(label: Json) -> str:
    """The row of SCENARIOS.md a call was made from."""
    return str(label["typology"]).split("_")[0]


def across(scenarios: list[str], calls: int, rng: random.Random) -> list[str]:
    """`calls` scenarios, from every family by its share of them all. A family is never left out."""
    families: dict[str, list[str]] = {}
    for each in sorted(scenarios):
        families.setdefault(each[0], []).append(each)
    share = {family: len(held) * calls / len(scenarios) for family, held in families.items()}
    take = {family: max(1, int(part)) for family, part in share.items()}
    for family in sorted(share, key=lambda f: (int(share[f]) - share[f], f)):  # the largest remainders first
        if sum(take.values()) >= calls:
            break
        take[family] += 1
    return sorted(s for family, held in families.items() for s in rng.sample(held, take[family]))


def take(world: Json, labels: Json, name: str) -> tuple[Json, Json]:
    """The small world `name`, cut from a whole one."""
    small = WORLDS[name]
    held: dict[str, list[str]] = {}
    for call, label in sorted(labels.items()):
        held.setdefault(scenario(label), []).append(call)
    if small.families:
        missing = sorted(set(small.families) - {s[0] for s in held})
        if missing:
            raise ValueError(f"{name}: no call for the families {missing}")
        chosen = [s for s in held if s[0] in small.families]
    else:
        chosen = across(list(held), small.calls, random.Random(f"{small.seed}:{name}"))
    keep = sorted(call for s in chosen for call in held[s][: small.each])
    calls = {c["call_id"]: c for c in world["calls"]}
    cut = world | {"calls": [calls[c] for c in keep], "scripts": {c: world["scripts"][c] for c in keep}}
    return cut, {c: labels[c] for c in keep}


def _tool(script: str, *options: str) -> None:
    done = subprocess.run([sys.executable, "-B", str(HERE / script), *options], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise SystemExit(f"{script} failed:\n{(done.stdout + done.stderr)[-2000:]}")


def write(name: str, data: Path, labels_file: Path) -> Json:
    """Generates the whole world, checks it, and leaves only the small one. Returns its labels."""
    small = WORLDS[name]
    where = ["--data", str(data), "--labels", str(labels_file)]
    changed = [word for change in small.changes for word in ("--change", change)]
    _tool("make_policy_set.py", "--seed", str(small.seed), *(["--fresh"] if small.fresh else []), *changed, *where)
    _tool("check_policy_set.py", *where, *(["--verification-changed"] if "verification" in small.changes else []))
    dataset = data / "dataset.json"
    world, labels = take(*(json.loads(p.read_text(encoding="utf-8")) for p in (dataset, labels_file)), name)
    for path, body in ((dataset, world), (labels_file, labels)):
        path.write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return labels


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", choices=[*WORLDS, "all"])
    ap.add_argument("--data", type=Path, help="by default .state/worlds/NAME")
    ap.add_argument("--labels", type=Path, help="by default labels.json in the data folder")
    a = ap.parse_args()
    if a.name == "all" and (a.data or a.labels):
        ap.error("all writes each world to its own folder under .state/worlds")
    if a.data and a.data.resolve() == BUILD_SET.resolve():
        ap.error("--data must not be the folder the build set is in")
    for name in WORLDS if a.name == "all" else [a.name]:
        data = a.data or ROOT / ".state/worlds" / name
        labels = write(name, data, a.labels or data / "labels.json")
        rows = Counter(scenario(g) for g in labels.values())
        print(f"{name}: {len(labels)} calls of {len(rows)} scenarios, seed {WORLDS[name].seed}, in {data}")


if __name__ == "__main__":
    main()
