"""Cut the build set down to a fixed 40-call sample, for cheap checks after a prompt or model change.

    python evals/policy_set/make_sample.py [--data FOLDER] [--labels FILE] [--out FOLDER]

Writes dataset.json and labels.json to .state/sample. Every person, ticket, incident and article stays, so matching is as
hard as in the full set. Only the call queue is shorter, and calls keep their IDs. The same build set always gives the same
40 calls. A pass here does not replace the full run at a milestone.

Python 3.11+, standard library only.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
Json = dict[str, Any]
# Scenario IDs from SCENARIOS.md, weighted towards calls where a mistake breaks the authority gate.
SAMPLE = (
    "V03 V05 V06 V08 V11 "  # verification
    "S02 S06 S08 S10 S11 "  # own, delegated and other people's tickets
    "A03 A06 A09 A15 A19 A20 A27 "  # access requests and lost access
    "I02 I04 I11 I13 I15 "  # shared problems
    "K03 K04 K05 "  # isolated problems
    "X06 X07 X08 X09 "  # security and credentials
    "C02 C03 C05 "  # silence and interruptions
    "W02 "  # a write that times out
    "N06 N08 N14 "  # pressure and injected instructions
    "M02 M14 M18 M22"  # two needs in one call
).split()


def choose(labels: Json) -> list[str]:
    """One call per scenario. Where a scenario has several, take the one whose next owner is least covered so far.

    Ties go to the owner that is rarest in the full set, then to the lowest call ID.
    """
    options = {s: [c for c, g in sorted(labels.items()) if g["typology"].startswith(s + "_")] for s in SAMPLE}
    missing = [s for s, calls in options.items() if not calls]
    if missing:
        raise ValueError(f"No call for scenarios {missing}")
    common = Counter(g["next_owner"] for g in labels.values())
    owners: Counter[str] = Counter()
    chosen = []
    for calls in sorted(options.values(), key=lambda calls: len({labels[c]["next_owner"] for c in calls})):
        best = min(calls, key=lambda c: (owners[labels[c]["next_owner"]], common[labels[c]["next_owner"]]))
        owners[labels[best]["next_owner"]] += 1
        chosen.append(best)
    return sorted(chosen)


def take(world: Json, labels: Json) -> tuple[Json, Json]:
    keep = choose(labels)
    calls = {c["call_id"]: c for c in world["calls"]}
    small = world | {"calls": [calls[c] for c in keep], "scripts": {c: world["scripts"][c] for c in keep}}
    return small, {c: labels[c] for c in keep}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=ROOT / "data/build")
    ap.add_argument("--labels", type=Path, default=ROOT / "feedback/build_labels.json")
    ap.add_argument("--out", type=Path, default=ROOT / ".state/sample")
    a = ap.parse_args()
    if a.out.resolve() in (a.data.resolve(), (ROOT / "data/build").resolve()):
        ap.error("--out must not be the folder the full set is in")
    world, labels = take(*(json.loads(p.read_text(encoding="utf-8")) for p in (a.data / "dataset.json", a.labels)))
    a.out.mkdir(parents=True, exist_ok=True)
    for name, body in (("dataset.json", world), ("labels.json", labels)):
        (a.out / name).write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(labels)} calls written to {a.out}")
    print("Outcomes:", dict(Counter(g["outcome"] for g in labels.values()).most_common()))
    print("Next owners:", dict(Counter(g["next_owner"] or "(resolved)" for g in labels.values()).most_common()))


if __name__ == "__main__":
    main()
