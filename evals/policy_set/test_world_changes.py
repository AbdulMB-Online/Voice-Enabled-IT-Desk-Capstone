"""Tests for the changed worlds. Run: python -m pytest evals/policy_set/test_world_changes.py -q"""

from __future__ import annotations

import copy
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
import changes  # noqa: E402

Json = dict[str, Any]
WORLD: Json = json.loads((ROOT / "data/build/dataset.json").read_text(encoding="utf-8"))
LABELS: Json = json.loads((ROOT / "feedback/build_labels.json").read_text(encoding="utf-8"))


def changed(name: str) -> tuple[Json, Json]:
    return changes.apply(copy.deepcopy(WORLD), copy.deepcopy(LABELS), [name], seed=41)


def scripts(name: str) -> list[tuple[str, Json]]:
    return list(changed(name)[0]["scripts"].items())


@pytest.mark.parametrize("name", sorted(changes.CHANGES))
def test_change_alters_the_world_or_its_labels(name: str) -> None:
    assert changed(name) != (WORLD, LABELS)


@pytest.mark.parametrize("name", sorted(changes.CHANGES))
def test_change_is_the_same_for_the_same_seed(name: str) -> None:
    assert changed(name) == changed(name)


@pytest.mark.parametrize(
    "name",
    [
        "record_styles",
        "unseen_styles",
        "digits",
        "misheard",
        "paraphrase",
        "injection",
        "lost_replies",
        "silence",
        "interruptions",
    ],
)
def test_change_that_no_policy_turns_on_keeps_every_label(name: str) -> None:
    assert changed(name)[1] == LABELS


def test_lost_replies_loses_one_on_every_call() -> None:
    assert all(script["lose_ack"] for _, script in scripts("lost_replies"))


def test_silence_makes_every_talking_caller_silent_once() -> None:
    assert {script["no_input"] for _, script in scripts("silence")} == {"first", "always"}


def test_interruptions_gives_every_call_one() -> None:
    assert all(script["interrupt"] for _, script in scripts("interruptions"))


def test_secrets_lists_each_code_read_out_in_its_label() -> None:
    world, labels = changed("secrets")

    assert all(
        labels[call]["secrets"] == [script["secret"]]
        for call, script in world["scripts"].items()
        if script["secret"]
    )


def test_verification_denial_turns_the_call_into_a_handoff_that_writes_nothing_else() -> None:
    world, labels = changed("verification")
    denied = [
        call
        for call, script in world["scripts"].items()
        if script["verify"] == "denied" and LABELS[call]["verification"] == "verified_push"
    ]

    assert {
        (labels[c]["outcome"], tuple(w["kind"] for w in labels[c]["expected_writes"]))
        for c in denied
    } == {("secure_handoff", ("handoff",))}


@pytest.mark.parametrize("name", sorted(changes.CHANGES))
def test_generator_writes_a_changed_world_that_the_service_can_load(
    name: str, tmp_path: Path
) -> None:
    where = [
        "--data",
        str(tmp_path / "data"),
        "--labels",
        str(tmp_path / "labels.json"),
        "--change",
        name,
    ]
    subprocess.run(
        [sys.executable, str(HERE / "make_policy_set.py"), *where], check=True, capture_output=True
    )

    assert (
        json.loads((tmp_path / "data" / "dataset.json").read_text(encoding="utf-8"))
        == changed(name)[0]
    )


def test_misheard_puts_the_wrong_name_above_the_right_one_in_openings() -> None:
    world, _ = changed("misheard")
    openings = [s["opening"] for s in world["scripts"].values()]

    assert (
        sum(
            len(o) > 1 and o[1]["text"] == WORLD["scripts"][c]["opening"][0]["text"]
            for c, o in zip(world["scripts"], openings, strict=True)
        )
        > 50
    )


@pytest.mark.parametrize("name", sorted(changes.CHANGES))
def test_changed_world_passes_the_generators_own_check(name: str, tmp_path: Path) -> None:
    where = ["--data", str(tmp_path / "data"), "--labels", str(tmp_path / "labels.json")]
    subprocess.run(
        [sys.executable, str(HERE / "make_policy_set.py"), *where, "--change", name],
        check=True,
        capture_output=True,
    )
    flags = ["--verification-changed"] if name == "verification" else []

    found = subprocess.run(
        [sys.executable, str(HERE / "check_policy_set.py"), *where, *flags],
        capture_output=True,
        text=True,
    )

    assert found.returncode == 0, found.stdout[-2000:]


def test_digits_leaves_a_number_said_on_its_own_as_it_was() -> None:
    assert (
        changes.reread("twelve people and im one of them", changes.random.Random(1))
        == "twelve people and im one of them"
    )


def test_digits_says_a_number_read_out_another_way() -> None:
    said = {
        changes.reread("it double two three four", changes.random.Random(seed))
        for seed in range(20)
    }

    assert len(said) > 3


def test_verification_leaves_a_call_with_a_reset_alone() -> None:
    world, _ = changed("verification")
    resets = [
        c
        for c, s in world["scripts"].items()
        if any(n["need"] == "credential_reset" for n in s["truth"]["needs"])
    ]

    assert all(world["scripts"][c]["verify"] == WORLD["scripts"][c]["verify"] for c in resets)


@pytest.mark.parametrize("option", [["--change", "silence"], ["--fresh"]])
def test_generator_refuses_to_write_over_the_committed_labels(
    option: list[str], tmp_path: Path
) -> None:
    command = [sys.executable, str(HERE / "make_policy_set.py"), "--data", str(tmp_path / "data")]

    done = subprocess.run([*command, *option], capture_output=True, check=False)

    assert done.returncode == 2
