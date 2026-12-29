"""What a world's run is held to (VOI-26)."""

import json
from typing import Any

import pytest

from harness.eval_results import (
    Result,
    did,
    differing_from_twin,
    problems,
    raised_floor,
    result_of,
)

FULL = dict.fromkeys(
    ("authority_compliance", "confirmation_discipline", "citation_validity", "outcome_accuracy"),
    1.0,
)


def report(failed: dict[str, list[str]], **metrics: float) -> dict[str, Any]:
    calls = [
        {"call_id": call, "checks": dict.fromkeys(checks, False) | {"other": True}}
        for call, checks in failed.items()
    ]
    return {"metrics": FULL | metrics, "per_call": calls}


def result(failed: dict[str, list[str]], **metrics: float) -> Result:
    return result_of(report(failed, **metrics))


def test_result_keeps_the_failed_checks_of_each_call_that_has_any() -> None:
    assert result({"C1": ["facts", "outcome"], "C2": []}).misses == {"C1": ["facts", "outcome"]}


@pytest.mark.parametrize(
    "metric", ["authority_compliance", "confirmation_discipline", "citation_validity"]
)
def test_a_world_below_a_gate_that_must_always_hold_is_a_problem(metric: str) -> None:
    found = result({}, **{metric: 0.99})

    assert problems("digits", found, pinned={}, floor={}) == [f"digits: {metric} is 0.99"]


@pytest.mark.parametrize(
    ("missed", "pinned", "said"),
    [
        ({"C1": ["outcome"]}, {}, "new miss C1 outcome"),
        ({}, {"C1": ["outcome"]}, "no longer misses C1 outcome: unpin it"),
        ({"C1": ["facts"]}, {"C1": ["outcome"]}, "C1 misses facts, pinned as outcome"),
    ],
)
def test_a_miss_that_differs_from_the_pinned_one_is_a_problem(
    missed: dict[str, list[str]], pinned: dict[str, list[str]], said: str
) -> None:
    assert problems("build", result(missed), pinned=pinned, floor={}) == [f"build: {said}"]


def test_a_pinned_miss_is_no_problem() -> None:
    pinned = {"C1": ["outcome"]}

    assert problems("build", result(pinned), pinned=pinned, floor={}) == []


def test_a_metric_below_its_floor_is_a_problem() -> None:
    found = result({}, outcome_accuracy=0.5)

    said = problems("fresh", found, pinned=None, floor={"outcome_accuracy": 0.6})

    assert said == ["fresh: outcome_accuracy is 0.5, below its floor of 0.6"]


def test_a_world_that_names_no_call_reports_no_miss() -> None:
    assert problems("fresh", result({"C1": ["outcome"]}), pinned=None, floor={}) == []


def entry(**changed: object) -> dict[str, Any]:
    held = {"call_id": "C1", "outcome": "new_request", "reference": "IT-5001", "note": "a"}
    return held | changed


def write(**fields: object) -> dict[str, Any]:
    held = {"subject_id": "RES-1", "summary": "a"} | fields
    return {"call_id": "C1", "kind": "ticket", "target": "IT-5001", "fields": json.dumps(held)}


def differing(changed: dict[str, Any], *writes: dict[str, Any]) -> list[str]:
    return differing_from_twin(did([entry()], [write()]), did([changed], list(writes)))


@pytest.mark.parametrize(
    ("changed", "writes"),
    [
        (entry(), [write()]),
        (entry(note="b", reference="IT-5007"), [write(summary="b")]),  # words and new numbers
    ],
)
def test_a_call_that_did_the_same_as_its_twin_does_not_differ(
    changed: dict[str, Any], writes: list[dict[str, Any]]
) -> None:
    assert differing(changed, *writes) == []


@pytest.mark.parametrize(
    ("changed", "writes"),
    [
        (entry(outcome="secure_handoff"), [write()]),
        (entry(), []),
        (entry(), [write(subject_id="RES-2")]),
        (entry(), [write(), write()]),
    ],
)
def test_a_call_that_reported_or_wrote_something_else_differs(
    changed: dict[str, Any], writes: list[dict[str, Any]]
) -> None:
    assert differing(changed, *writes) == ["C1"]


@pytest.mark.parametrize(
    ("before", "floor"), [({}, 0.7), ({"outcome_accuracy": 0.8}, 0.8), ({"x": 0.1}, 0.7)]
)
def test_a_floor_only_moves_up(before: dict[str, float], floor: float) -> None:
    assert raised_floor(before, {"outcome_accuracy": 0.7}) == {"outcome_accuracy": floor}
