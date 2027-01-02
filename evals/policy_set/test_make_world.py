"""Tests for the small worlds. Run: python -m pytest evals/policy_set/test_make_world.py -q -p no:cacheprovider"""

from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import changes  # noqa: E402
import check_policy_set as check  # noqa: E402
import make_world  # noqa: E402

Json = dict[str, Any]
WORLD: Json = json.loads((ROOT / "data/build/dataset.json").read_text(encoding="utf-8"))
LABELS: Json = json.loads((ROOT / "feedback/build_labels.json").read_text(encoding="utf-8"))
WHOLE = [name for name, small in make_world.WORLDS.items() if small.families]
ACROSS = [name for name, small in make_world.WORLDS.items() if not small.families]


def taken(name: str) -> tuple[Json, Json]:
    """The small world `name`, cut from the build set: what is kept does not depend on the seed."""
    return make_world.take(WORLD, LABELS, name)


def scenarios(labels: Json) -> Counter[str]:
    return Counter(g["typology"].split("_")[0] for g in labels.values())


def test_worlds_are_the_seven_that_were_agreed() -> None:
    assert list(make_world.WORLDS) == [
        "safeguards", "tickets", "access", "faults", "two_needs", "rough_speech", "rehearsal",
    ]  # fmt: skip


def test_worlds_each_have_a_seed_of_their_own_that_is_not_the_build_sets() -> None:
    seeds = [small.seed for small in make_world.WORLDS.values()]

    assert len({*seeds, 41}) == len(seeds) + 1


@pytest.mark.parametrize("name", list(make_world.WORLDS))
def test_world_has_thirty_to_fifty_calls(name: str) -> None:
    assert 30 <= len(taken(name)[1]) <= 50


def test_worlds_of_whole_families_hold_every_scenario_between_them() -> None:
    held = set().union(*(scenarios(taken(name)[1]) for name in WHOLE))

    assert held == set(scenarios(LABELS))


@pytest.mark.parametrize("name", WHOLE)
def test_world_of_whole_families_holds_no_other_scenario(name: str) -> None:
    assert {s[0] for s in scenarios(taken(name)[1])} == set(make_world.WORLDS[name].families)


@pytest.mark.parametrize("name", list(make_world.WORLDS))
def test_world_has_no_more_calls_for_a_scenario_than_it_allows(name: str) -> None:
    assert max(scenarios(taken(name)[1]).values()) <= make_world.WORLDS[name].each


def test_two_needs_takes_a_second_call_where_the_scenario_has_one() -> None:
    assert 2 in scenarios(taken("two_needs")[1]).values()


@pytest.mark.parametrize("name", ACROSS)
def test_world_across_the_families_has_the_calls_it_names(name: str) -> None:
    assert len(taken(name)[1]) == make_world.WORLDS[name].calls


@pytest.mark.parametrize("name", ACROSS)
def test_world_across_the_families_holds_some_of_each(name: str) -> None:
    assert {s[0] for s in scenarios(taken(name)[1])} == {s[0] for s in scenarios(LABELS)}


@pytest.mark.parametrize("name", list(make_world.WORLDS))
def test_world_and_labels_name_the_same_calls(name: str) -> None:
    world, labels = taken(name)

    assert [c["call_id"] for c in world["calls"]] == list(world["scripts"]) == list(labels)


@pytest.mark.parametrize("name", list(make_world.WORLDS))
def test_world_labels_are_copied_unchanged(name: str) -> None:
    labels = taken(name)[1]

    assert labels == {call: LABELS[call] for call in labels}


@pytest.mark.parametrize("name", list(make_world.WORLDS))
def test_world_keeps_every_record(name: str) -> None:
    def records(w: Json) -> Json:
        return {k: v for k, v in w.items() if k not in ("calls", "scripts")}

    assert records(taken(name)[0]) == records(WORLD)


@pytest.mark.parametrize("name", list(make_world.WORLDS))
def test_world_is_the_same_each_time(name: str) -> None:
    assert taken(name) == taken(name)


def test_the_two_worlds_across_the_families_do_not_hold_the_same_scenarios() -> None:
    first, second = (set(scenarios(taken(name)[1])) for name in ACROSS)

    assert first != second


def test_take_when_a_family_has_no_call_raises() -> None:
    without = {c: g for c, g in LABELS.items() if not g["typology"].startswith("A")}

    with pytest.raises(ValueError, match="access"):
        make_world.take(WORLD, without, "access")


def test_rough_speech_makes_every_change_to_what_is_heard() -> None:
    assert set(make_world.WORLDS["rough_speech"].changes) == {
        "digits", "misheard", "paraphrase", "recognition", "silence", "interruptions",
    }  # fmt: skip


def test_worlds_name_only_changes_that_exist() -> None:
    named = {change for small in make_world.WORLDS.values() for change in small.changes}

    assert named <= set(changes.CHANGES)


def test_only_the_rehearsal_uses_the_wording_held_back() -> None:
    assert [name for name, small in make_world.WORLDS.items() if small.fresh] == ["rehearsal"]


@pytest.fixture(scope="module")
def written(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("two_needs")
    where = ["--data", str(folder), "--labels", str(folder / "labels.json")]
    subprocess.run(
        [sys.executable, "-B", str(HERE / "make_world.py"), "two_needs", *where],
        check=True,
        capture_output=True,
    )
    return folder


def test_written_world_holds_only_its_own_scenarios(written: Path) -> None:
    labels = json.loads((written / "labels.json").read_text(encoding="utf-8"))

    assert {g["typology"][0] for g in labels.values()} == {"M"}


def test_written_world_passes_the_real_service_and_checker(written: Path) -> None:
    world, labels = (
        json.loads((written / f).read_text(encoding="utf-8")) for f in ("dataset.json", "labels.json")
    )

    assert check.check_service(written, world, labels)["metrics"]["call_pass_rate"] == 1.0


def test_written_world_is_not_the_build_set_cut_down(written: Path) -> None:
    world = json.loads((written / "dataset.json").read_text(encoding="utf-8"))

    assert world["employees"] != WORLD["employees"]


def test_main_when_the_folder_is_the_build_sets_refuses() -> None:
    done = subprocess.run(
        [sys.executable, "-B", str(HERE / "make_world.py"), "access", "--data", str(ROOT / "data/build")],
        capture_output=True,
        check=False,
    )

    assert done.returncode == 2


def test_main_with_a_name_that_is_no_world_refuses(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-B", str(HERE / "make_world.py"), "holdout", "--data", str(tmp_path)],
        capture_output=True,
        check=False,
    )

    assert done.returncode == 2
