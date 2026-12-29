"""python -m harness evals: the changed worlds, worked with the answer key (VOI-26)."""

import json
from pathlib import Path

import pytest

from harness.__main__ import main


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

    assert run(tmp_path) == 1
