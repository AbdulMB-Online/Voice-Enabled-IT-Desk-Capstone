"""A run beside others: microphone calls that fill in its reply times, and runs to compare."""

from dataclasses import replace
from typing import Any

import pytest
from support.dashboard import START, answer, call, event, report, run, turn, words

from deskagent.contracts import TraceEvent
from deskagent.observability.dashboard import comparison, figures, page, targets
from deskagent.observability.dashboard.config import Measure, load_dashboard_config
from deskagent.observability.dashboard.records import Expected, NamedRun, RunRecords
from deskagent.observability.dashboard.summary import summarise

CONFIG = load_dashboard_config()
PAID = answer("azure.gpt-6.2-sol", input_tokens=100_000)


def reply(ms: int) -> TraceEvent:
    return event({"kind": "reply_time", "reply_ms": ms})


def judged(held: RunRecords, measure: Measure) -> targets.Judged:
    return next(each for each in targets.judge(held, CONFIG) if each.target.measure is measure)


SPOKEN = (run(call(), reply(700), reply(900)), run(call(), reply(1600)), run(call()))


def test_live_calls_give_a_run_its_reply_times() -> None:
    assert judged(run(call(), live_calls=SPOKEN), Measure.REPLY_TIME_P50).value == 900


def test_live_calls_are_named_as_the_source_of_the_reply_times() -> None:
    held = judged(run(call(), live_calls=SPOKEN), Measure.REPLY_TIME_P95)

    assert held.note == "3 replies on 2 live calls made apart from this run"


def test_live_calls_that_heard_no_reply_leave_the_target_unmeasured() -> None:
    held = judged(run(call(), live_calls=(run(call()),)), Measure.REPLY_TIME_P50)

    assert (held.state, held.note) == (targets.State.NOT_MEASURED, "")


def test_live_calls_leave_the_cost_of_the_run_as_it_was() -> None:
    held = run(call(), PAID, live_calls=SPOKEN)

    assert judged(held, Measure.COST_PER_CALL).state is targets.State.MET


def test_live_calls_join_the_reply_times_of_the_run_itself() -> None:
    held = run(call(), reply(100), live_calls=SPOKEN)

    assert figures.reply_times_with_live_calls(held) == figures.Spread(4, 700, 1600)


def compared(**more: Any) -> comparison.RunRow:
    """The row of a run of two calls that took half a second and one and a half."""
    names = ("CALL-1", "CALL-2")
    calls = [call(name, outcome="status_only") for name in names]
    checked = report("CALL-2", calls=names, CALL_2=["secret_recorded"]).model_copy(
        update={"passed": False, "metrics": {"outcome_accuracy": 0.5, "write_correctness": 0.9}}
    )
    held = run(*calls, turn(0), turn(1500), PAID, report=checked, **more)
    return comparison.compare(held, (), CONFIG, name="mine")[0]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "mine"),
        ("this_run", True),
        ("same_calls", True),
        ("began", START),
        ("mode", "live"),
        ("calls", 2),
        ("right_outcome", 0.5),
        ("right_writes", 0.9),
        ("turn_p95", 1500),
        ("cost", figures.Cost(0.2)),
        ("violations", 1),
        ("gates_passed", False),
        ("met", 1),
        ("measured", 4),
    ],
)
def test_comparison_row_holds_each_figure(field: str, value: object) -> None:
    assert getattr(compared(), field) == value


def test_comparison_row_counts_no_target_that_only_live_calls_measure() -> None:
    assert compared(live_calls=SPOKEN).measured == compared().measured


def test_comparison_row_of_a_run_without_a_report_or_traces_knows_neither() -> None:
    row = comparison.compare(run(call()), (), CONFIG, name="mine")[0]

    assert (row.began, row.right_outcome, row.violations, row.gates_passed) == (None,) * 4


def test_comparison_row_of_an_offline_run_has_no_turn_time() -> None:
    assert compared(mode="offline").turn_p95 is None


def later(hours: int) -> TraceEvent:
    return turn(hours * 3_600_000)


def test_comparison_lists_the_runs_in_the_order_they_were_made() -> None:
    others = (NamedRun("newest", run(later(3))), NamedRun("oldest", run(later(1))))
    rows = comparison.compare(run(later(2)), others, CONFIG, name="mine")

    assert [row.name for row in rows] == ["oldest", "mine", "newest"]


def test_comparison_puts_a_run_without_a_time_first() -> None:
    rows = comparison.compare(run(later(1)), (NamedRun("none", run()),), CONFIG, name="mine")

    assert [row.name for row in rows] == ["none", "mine"]


def due(incident: str, **more: str) -> RunRecords:
    """A run of one call that the labels expect a report from, and whatever else they say of it."""
    held = report()
    expected = (Expected.model_validate({"kind": "report", "incident_ref": incident, **more}),)
    checked = held.per_call[0].model_copy(update={"expected_writes": expected})
    return run(call(), report=held.model_copy(update={"per_call": (checked,)}))


@pytest.mark.parametrize(
    ("other", "same"),
    [(due("INC-1"), True), (due("INC-2"), False), (run(call("CALL-2")), False)],
    ids=["same", "same-name-other-answer", "other-name"],
)
def test_comparison_says_whether_a_run_worked_the_same_calls(other: RunRecords, same: bool) -> None:
    rows = comparison.compare(due("INC-1"), (NamedRun("other", other),), CONFIG, name="mine")

    assert [row.same_calls for row in rows if row.name == "other"] == [same]


@pytest.mark.parametrize("field", ["ticket_ref", "queue", "requester_id", "affected_count"])
def test_comparison_tells_calls_apart_by_everything_the_labels_expect(field: str) -> None:
    mine, other = due("INC-1", **{field: "one"}), due("INC-1", **{field: "another"})

    rows = comparison.compare(mine, (NamedRun("other", other),), CONFIG, name="mine")

    assert [row.same_calls for row in rows if row.name == "other"] == [False]


def test_comparison_takes_calls_with_the_same_labels_in_full_as_the_same() -> None:
    mine, other = due("INC-1", queue="Q-1"), due("INC-1", queue="Q-1")

    rows = comparison.compare(mine, (NamedRun("other", other),), CONFIG, name="mine")

    assert [row.same_calls for row in rows if row.name == "other"] == [True]


def shown(held: RunRecords, *others: NamedRun) -> str:
    return page.render(summarise(held, CONFIG, name="mine", compared=others))


def test_page_without_runs_to_compare_has_no_such_section() -> None:
    assert "Runs compared" not in shown(run(call()))


def test_page_compares_runs_in_a_table() -> None:
    drawn = words(shown(run(call()), NamedRun("other", run(later(5), mode="offline"))))

    assert "other 2 Mar 2026, 14:00 UTC Offline 0, not the same calls" in drawn


def test_page_names_the_run_it_is_about_among_those_compared() -> None:
    assert "mine (this run)" in words(shown(run(call()), NamedRun("other", run())))


def test_page_shows_the_name_of_a_compared_run_as_text() -> None:
    assert "<b>x" not in shown(run(call()), NamedRun("<b>x", run()))


def test_page_says_what_was_wrong_with_a_compared_run() -> None:
    other = NamedRun("other", replace(run(), problems=("A file is damaged.",)))

    assert "other: A file is damaged." in words(shown(run(call()), other))


def test_page_speed_counts_the_live_calls() -> None:
    drawn = words(shown(run(call(), turn(0), live_calls=SPOKEN)))

    assert "Caller's wait, live calls 900 ms 1,600 ms 3" in drawn
