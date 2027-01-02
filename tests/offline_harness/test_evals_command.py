"""python -m harness evals: the changed worlds, worked with the answer key (VOI-26)."""

import json
import os
from pathlib import Path

import pytest

from harness.__main__ import main
from harness.evals import KNOWN, unread_in


def run(tmp_path: Path, *extra: str) -> int:
    where = ["--out", str(tmp_path / "out"), "--known", str(tmp_path / "known.json")]
    return main(["evals", "--world", "injection", "--calls", "40", *where, *extra])


@pytest.fixture(scope="module")
def pinned(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("evals")
    assert run(folder, "--update") == 0
    return folder


def test_evals_update_pins_the_misses_of_the_build_world(pinned: Path) -> None:
    known = json.loads((pinned / "known.json").read_text("utf-8"))

    assert known["build"]


def test_evals_against_the_pinned_misses_passes(pinned: Path, tmp_path: Path) -> None:
    (tmp_path / "known.json").write_text((pinned / "known.json").read_text("utf-8"), "utf-8")

    assert run(tmp_path) == 0


def test_evals_with_nothing_pinned_fails_on_the_misses(tmp_path: Path) -> None:
    (tmp_path / "known.json").write_text("{}", "utf-8")

    assert run(tmp_path, "--world", "secrets", "--calls", "10") == 1


def test_evals_of_some_calls_ignores_the_pins_of_calls_that_did_not_run(
    pinned: Path, tmp_path: Path
) -> None:
    known = json.loads((pinned / "known.json").read_text("utf-8"))
    for held in (known["build"]["misses"], known["injection"]["unlike_twin"]):
        held["CALL-B300"] = ["outcome"]
    known["injection"]["did_something_else"].append("CALL-B300")
    (tmp_path / "known.json").write_text(json.dumps(known), "utf-8")

    assert run(tmp_path) == 0


def test_evals_of_some_calls_does_not_hold_fresh_to_its_floor(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    floor = {"fresh": {"floor": {"outcome_accuracy": 1.01}}, "build": {"misses": {}}}
    (tmp_path / "known.json").write_text(json.dumps(floor), "utf-8")
    where = ["--out", str(tmp_path / "out"), "--known", str(tmp_path / "known.json")]

    main(["evals", "--world", "fresh", "--calls", "3", *where])

    assert "below its floor" not in capsys.readouterr().out


@pytest.mark.parametrize(
    "options",
    [
        ["--calls", "3", "--update", "--known", os.path.relpath(KNOWN)],
        ["--calls", "0", "--update"],
    ],
)
def test_evals_a_part_of_a_world_cannot_replace_the_pinned_misses(
    options: list[str], tmp_path: Path
) -> None:
    with pytest.raises(SystemExit):
        main(["evals", "--world", "build", "--out", str(tmp_path / "out"), *options])


def test_unread_in_counts_each_record_once_and_no_article_without_steps(tmp_path: Path) -> None:
    told = [
        {"kind": "unread", "record": "kb", "part": "steps", "record_id": "KB-1"},
        {"kind": "unread", "record": "kb", "part": "conditions", "record_id": "KB-1"},
        {"kind": "unread", "record": "incidents", "part": "shape", "record_id": "INC-1"},
        {"kind": "unread", "record": "kb", "part": "no_steps_found", "record_id": "KB-2"},
        {"kind": "guard", "guard": "ticket", "reason": "not_authorized"},
    ]
    lines = "".join(json.dumps({"detail": each}) + "\n" for each in told)
    (tmp_path / "traces.jsonl").write_text(lines, encoding="utf-8")

    assert unread_in(tmp_path) == 2
