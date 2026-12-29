"""Has one model read the opening of every call, and judges it against the call scripts."""

import json
import sys
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from harness.opening_scores import Scores, score
from harness.programs import ROOT, HarnessError, openings_app, service

BUILD_SET = ROOT / "data" / "build"
# An offline run replays the first folder, and looks only at the files directly in it.
RECORDINGS = {
    "first": ROOT / "evals" / "recordings",
    "backup": ROOT / "evals" / "recordings" / "backup",
}


def read_and_score(
    data: Path, out: Path, *, mode: str, model: str, recordings: Path, paid: bool, totals: bool
) -> bool:
    """Whether the openings were read. A live run that nobody agreed to pay for is only counted."""
    try:
        out.mkdir(parents=True)
    except OSError:
        raise HarnessError("--out must be a new folder that can be written") from None
    if mode == "live" and not paid:
        counted = _read(data, out, mode="offline", model=model, recordings=recordings)
        missing = counted["models"]["not_recorded"]
        print(f"this would send {missing} paid requests, and one to check the model")
        print("add --yes to send them")
        return False
    held = _read(data, out, mode=mode, model=model, recordings=recordings)
    dataset = json.loads((data / "dataset.json").read_text(encoding="utf-8"))
    people = {
        each["employee_number"]: each["employee_id"] for each in dataset["employees"].values()
    }
    scores = score(dataset["scripts"], held["calls"], people)
    _keep(scores, out / "scores.json", totals=totals)
    _print(scores, held, totals=totals)
    print(f"details:       {out}")
    return True


def _read(data: Path, out: Path, *, mode: str, model: str, recordings: Path) -> dict[str, Any]:
    log = out / "app.txt"
    with service(data, out / "state.sqlite", out / "service.txt") as url:
        held = openings_app(
            url, out / "read.json", log, mode=mode, model=model, recordings=recordings
        )
    if held is None:
        print(log.read_text(encoding="utf-8")[-2000:], file=sys.stderr)
        raise HarnessError("the openings were not read: the app's own words are above")
    return held


def _keep(scores: Scores, path: Path, *, totals: bool) -> None:
    held: dict[str, Any] = {"share_right": scores.share_right, "totals": scores.totals}
    if not totals:
        held["misses"] = [asdict(miss) for miss in scores.misses]
    path.write_text(json.dumps(held, indent=1) + "\n", encoding="utf-8")


def _print(scores: Scores, held: Mapping[str, Any], *, totals: bool) -> None:
    models = held["models"]
    print(f"right:         {scores.share_right:.1%} of what the openings hold")
    for detail, (right, expected) in scores.totals.items():
        print(f"  {detail:<13}{right} of {expected}")
    print(f"answered by:   {models['answered'] or 'no model'}")
    print(f"not recorded:  {models['not_recorded']}")
    failed = models["unanswered"] - models["not_recorded"]
    print(f"failed:        {failed} requests got no usable answer, scored as missed")
    not_started = sum(read is None for read in held["calls"].values())
    print(f"not started:   {not_started} calls, scored as missed")
    if held["late"]:
        print(f"too late:      {held['late']} answers that a call would not have waited for")
    if totals:
        return
    for miss in scores.misses:
        print(f"  {miss.call_id}  {miss.detail:<13}{miss.kind}")
