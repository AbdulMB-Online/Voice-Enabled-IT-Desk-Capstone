"""python -m harness evals: the changed worlds, worked with the answer key (VOI-26)."""

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

from harness.__main__ import main
from harness.evals import KNOWN, WORLDS
from harness.programs import ROOT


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


def small(tmp_path: Path, world: str, *extra: str) -> int:
    where = ["--out", str(tmp_path / "out"), "--known", str(tmp_path / "known.json")]
    return main(["evals", "--world", world, *where, *extra])


def kinds_pinned(folder: Path) -> dict[str, list[str]]:
    known = json.loads((folder / "known.json").read_text("utf-8"))
    return {world: sorted(entry) for world, entry in known.items()}


@pytest.fixture(scope="module")
def two_needs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("two_needs")
    assert small(folder, "two_needs", "--update") == 0
    return folder


def test_evals_of_a_small_world_pins_its_own_misses_and_works_no_twin(two_needs: Path) -> None:
    assert kinds_pinned(two_needs) == {"two_needs": ["misses"]}


def test_evals_of_a_small_world_against_its_pins_passes(two_needs: Path, tmp_path: Path) -> None:
    (tmp_path / "known.json").write_text((two_needs / "known.json").read_text("utf-8"), "utf-8")

    assert small(tmp_path, "two_needs") == 0


def test_evals_of_a_small_world_fails_on_a_pin_that_no_longer_holds(
    two_needs: Path, tmp_path: Path
) -> None:
    known = json.loads((two_needs / "known.json").read_text("utf-8"))
    known["two_needs"]["misses"]["CALL-B999"] = ["outcome"]
    (tmp_path / "known.json").write_text(json.dumps(known), "utf-8")

    assert small(tmp_path, "two_needs") == 1


def test_evals_of_a_small_world_works_only_the_calls_cut_for_it(two_needs: Path) -> None:
    report = json.loads(
        (two_needs / "out" / "two_needs" / "out" / "report.json").read_text("utf-8")
    )

    assert {call["typology"][0] for call in report["per_call"]} == {"M"}


def test_evals_of_the_rehearsal_pins_only_a_floor(tmp_path: Path) -> None:
    small(tmp_path, "rehearsal", "--update")

    assert kinds_pinned(tmp_path) == {"rehearsal": ["floor"]}


def test_evals_lists_every_small_world_the_generator_makes() -> None:
    spec = importlib.util.spec_from_file_location(
        "policy_set_make_world", ROOT / "evals" / "policy_set" / "make_world.py"
    )
    assert spec and spec.loader
    maker = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = maker  # dataclasses look their module up by name
    spec.loader.exec_module(maker)

    assert [world.name for world in WORLDS if world.small] == list(maker.WORLDS)
