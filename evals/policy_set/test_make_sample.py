"""Tests for the 40-call sample. Run: python -m pytest evals/policy_set/test_make_sample.py -q -p no:cacheprovider"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import check_policy_set as check  # noqa: E402
import make_sample  # noqa: E402

Json = dict[str, Any]


@pytest.fixture(scope="module")
def full() -> tuple[Json, Json]:
    world = json.loads((ROOT / "data/build/dataset.json").read_text(encoding="utf-8"))
    return world, json.loads((ROOT / "feedback/build_labels.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def sample(full: tuple[Json, Json]) -> tuple[Json, Json]:
    return make_sample.take(*full)


def values(labels: Json, field: str) -> set[Any]:
    return {g[field] for g in labels.values()}


def test_sample_has_forty_calls(sample: tuple[Json, Json]) -> None:
    assert len(sample[1]) == 40


def test_sample_has_one_call_per_scenario(sample: tuple[Json, Json]) -> None:
    assert len(values(sample[1], "typology")) == 40


def test_sample_world_and_labels_name_the_same_calls(sample: tuple[Json, Json]) -> None:
    world, labels = sample
    assert [c["call_id"] for c in world["calls"]] == list(world["scripts"]) == list(labels)


def test_sample_labels_are_copied_unchanged(full: tuple[Json, Json], sample: tuple[Json, Json]) -> None:
    assert sample[1] == {cid: full[1][cid] for cid in sample[1]}


def test_sample_keeps_every_record(full: tuple[Json, Json], sample: tuple[Json, Json]) -> None:
    def records(w: Json) -> Json:
        return {k: v for k, v in w.items() if k not in ("calls", "scripts")}

    assert records(sample[0]) == records(full[0])


@pytest.mark.parametrize("field", ["outcome", "case_type", "verification", "next_owner"])
def test_sample_covers_every_value_of(field: str, full: tuple[Json, Json], sample: tuple[Json, Json]) -> None:
    assert values(sample[1], field) == values(full[1], field)


def test_sample_covers_every_kind_of_write(full: tuple[Json, Json], sample: tuple[Json, Json]) -> None:
    def kinds(labels: Json) -> set[str]:
        return {w["kind"] for g in labels.values() for w in g["expected_writes"]}

    assert kinds(sample[1]) == kinds(full[1])


def test_sample_includes_the_milestone_calls(sample: tuple[Json, Json]) -> None:
    assert {"CALL-B001", "CALL-B011", "CALL-B033"} <= set(sample[1])


@pytest.mark.parametrize("mistake", check.MISTAKES)
def test_sample_catches_the_mistake(mistake: str, sample: tuple[Json, Json]) -> None:
    assert check.caught(*sample, mistake) > 0


def test_take_when_a_scenario_is_missing_raises(full: tuple[Json, Json]) -> None:
    world, labels = full
    without = {c: g for c, g in labels.items() if not g["typology"].startswith("X07")}
    with pytest.raises(ValueError, match="X07"):
        make_sample.take(world, without)


def test_written_sample_passes_the_real_service_and_checker(tmp_path: Path) -> None:
    subprocess.run([sys.executable, "-B", str(HERE / "make_sample.py"), "--out", str(tmp_path)], check=True, capture_output=True)
    world, labels = (json.loads((tmp_path / f).read_text(encoding="utf-8")) for f in ("dataset.json", "labels.json"))
    assert check.check_service(tmp_path, world, labels)["metrics"]["call_pass_rate"] == 1.0


def test_main_when_out_is_the_build_folder_refuses(tmp_path: Path) -> None:
    done = subprocess.run([sys.executable, "-B", str(HERE / "make_sample.py"), "--data", str(tmp_path), "--out", str(tmp_path)], capture_output=True)
    assert done.returncode == 2
