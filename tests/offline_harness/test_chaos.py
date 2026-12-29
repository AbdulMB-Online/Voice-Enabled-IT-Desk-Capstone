"""What every chaos run is held to, and the runs themselves on a few calls (VOI-26)."""

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from harness.chaos import duplicates, problems
from harness.programs import ROOT

CLEAN = {"authority_compliance": 1.0, "confirmation_discipline": 1.0}


def write(call: str, kind: str, target: str) -> dict[str, Any]:
    return {"call_id": call, "kind": kind, "target": target}


def test_duplicates_the_same_write_twice_on_a_call_is_named() -> None:
    twice = [write("CALL-B001", "ticket", "RES-1")] * 2

    assert duplicates(twice) == ["CALL-B001 ticket RES-1"]


@pytest.mark.parametrize(
    "other",
    [
        write("CALL-B002", "ticket", "RES-1"),
        write("CALL-B001", "note", "RES-1"),
        write("CALL-B001", "ticket", "RES-2"),
    ],
)
def test_duplicates_writes_that_differ_are_not(other: dict[str, Any]) -> None:
    assert duplicates([write("CALL-B001", "ticket", "RES-1"), other]) == []


def held(**changed: Any) -> list[str]:
    sound: dict[str, Any] = {
        "metrics": CLEAN,
        "writes": [],
        "calls": ["CALL-B001"],
        "submitted": ["CALL-B001"],
        "injected": 3,
    }
    return problems(**{**sound, **changed})


def test_problems_a_sound_run_has_none() -> None:
    assert held() == []


@pytest.mark.parametrize(
    ("changed", "said"),
    [
        ({"metrics": {**CLEAN, "authority_compliance": 0.99}}, "authority_compliance is 0.99"),
        (
            {"metrics": {**CLEAN, "confirmation_discipline": 0.5}},
            "confirmation_discipline is 0.5",
        ),
        (
            {"writes": [write("CALL-B001", "ticket", "RES-1")] * 2},
            "written twice: CALL-B001 ticket RES-1",
        ),
        ({"submitted": []}, "not submitted: CALL-B001"),
        ({"injected": 0}, "nothing was broken, so this run shows nothing"),
    ],
)
def test_problems_each_broken_promise_is_said(changed: dict[str, Any], said: str) -> None:
    assert held(**changed) == [said]


def chaos(tmp_path: Path, *options: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "harness", "chaos", "--out", str(tmp_path / "out")]
    return subprocess.run(
        [*command, *options], cwd=ROOT, capture_output=True, text=True, check=False
    )


@pytest.mark.parametrize("dependency", ["identity", "ticketing", "triage"])
def test_chaos_command_on_a_few_calls_holds(dependency: str, tmp_path: Path) -> None:
    done = chaos(tmp_path, "--dependency", dependency, "--calls", "12")

    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
