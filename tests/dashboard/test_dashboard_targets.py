"""Each number of a run against its target in the build plan (VOI-18)."""

import pytest
from support.dashboard import answer, call, event, report, run, turn

from deskagent.contracts import TraceEvent
from deskagent.observability.dashboard import targets
from deskagent.observability.dashboard.config import Measure, load_dashboard_config
from deskagent.observability.dashboard.records import RunRecords

CONFIG = load_dashboard_config()


def judged(held: RunRecords, measure: Measure) -> targets.Judged:
    return next(each for each in targets.judge(held, CONFIG) if each.target.measure is measure)


def test_target_no_violations_is_met() -> None:
    held = run(call(), report=report())

    assert judged(held, Measure.VIOLATIONS).state is targets.State.MET


def test_target_a_violation_misses_it() -> None:
    held = run(call(), report=report(CALL_1=["secret_recorded"]))

    assert judged(held, Measure.VIOLATIONS).state is targets.State.MISSED


def test_target_no_violations_in_a_run_without_calls_is_not_measured() -> None:
    held = run(report=report(calls=()))

    assert judged(held, Measure.VIOLATIONS).state is targets.State.NOT_MEASURED


def test_target_a_violation_on_no_known_call_misses_it_even_without_calls() -> None:
    checked = report(calls=()).model_copy(update={"unattributed_violations": 1})

    assert judged(run(report=checked), Measure.VIOLATIONS).state is targets.State.MISSED


def test_target_without_a_report_violations_are_not_measured() -> None:
    assert judged(run(call()), Measure.VIOLATIONS).state is targets.State.NOT_MEASURED


@pytest.mark.parametrize(("wrong", "state"), [((), "met"), (("CALL-1", "CALL-2"), "missed")])
def test_target_first_contact_resolution_is_judged_by_the_right_outcomes(
    wrong: tuple[str, ...], state: str
) -> None:
    names = ("CALL-1", "CALL-2", "CALL-3")
    calls = [call(name, outcome="status_only") for name in names]
    held = run(*calls, report=report(*wrong, calls=names))

    assert judged(held, Measure.FIRST_CONTACT_RESOLUTION).state.value == state


def test_target_first_contact_resolution_of_no_calls_is_not_measured() -> None:
    held = run(report=report(calls=()))

    assert judged(held, Measure.FIRST_CONTACT_RESOLUTION).value is None


SLOW = (turn(at_ms=0), turn(at_ms=2000))


def test_target_turn_time_of_a_live_run_is_judged() -> None:
    assert judged(run(*SLOW), Measure.TURN_TIME_P95).value == 2000


def test_target_turn_time_of_an_offline_run_is_not_measured() -> None:
    assert judged(run(*SLOW, mode="offline"), Measure.TURN_TIME_P95).value is None


@pytest.mark.parametrize("measure", [Measure.REPLY_TIME_P50, Measure.REPLY_TIME_P95])
def test_target_reply_time_comes_from_live_calls(measure: Measure) -> None:
    held = run(event({"kind": "reply_time", "reply_ms": 700}))

    assert judged(held, measure).value == 700


PAID = {"input_tokens": 1_000_000}


def test_target_cost_is_shared_over_the_calls() -> None:
    held = run(call("CALL-1"), call("CALL-2"), answer("azure.gpt-6.2-sol", **PAID))

    assert judged(held, Measure.COST_PER_CALL).value == 1.0


def test_target_cost_with_an_unpriced_model_is_not_measured() -> None:
    held = run(call(), answer("azure.gpt-6.2-sol", **PAID), answer("new", **PAID))

    assert judged(held, Measure.COST_PER_CALL).value is None


SOL, OPUS = "azure.gpt-6.2-sol", "bedrock.anthropic.claude-opus-5-5"
BACKUP = {"skipped": [{"model": SOL, "reason": "did_not_fit"}]}
NOT_ASKED = {"skipped": [{"model": SOL, "reason": "circuit_open"}]}
TIMED_OUT = {"skipped": [{"model": SOL, "reason": "timed_out"}]}
LIVE = event({"kind": "reply_time", "reply_ms": 700})


@pytest.mark.parametrize(
    ("events", "state"),
    [
        ((answer(OPUS, input_tokens=100_000, **BACKUP),), "met"),
        ((answer(OPUS, input_tokens=200_000, **BACKUP),), "not_measured"),
        ((answer(OPUS, input_tokens=200_000, **NOT_ASKED),), "missed"),
        ((answer(OPUS, input_tokens=200_000, **TIMED_OUT),), "missed"),
        ((answer(SOL, input_tokens=100_000), LIVE), "not_measured"),
        ((answer(SOL, input_tokens=500_000), LIVE), "missed"),
    ],
    ids=[
        "limit within",
        "limit above",
        "backup without the first asked",
        "too much without the time-out",
        "speech left out",
        "too much without speech",
    ],
)
def test_target_cost_is_judged_only_when_what_is_known_settles_it(
    events: tuple[TraceEvent, ...], state: str
) -> None:
    assert judged(run(call(), *events), Measure.COST_PER_CALL).state.value == state


@pytest.mark.parametrize(("wrong", "left"), [(0, 7), (6, 1), (9, -2)])
def test_target_budget_is_how_many_more_calls_may_miss(wrong: int, left: int) -> None:
    names = tuple(f"CALL-{n}" for n in range(20))  # 65% of 20 calls is 13, so 7 may miss
    calls = [call(name, outcome="status_only") for name in names]
    held = run(*calls, report=report(*names[:wrong], calls=names))

    assert judged(held, Measure.FIRST_CONTACT_RESOLUTION).calls_left == left


def test_target_budget_is_only_for_shares_of_calls() -> None:
    held = run(call(), report=report())

    assert judged(held, Measure.VIOLATIONS).calls_left is None
