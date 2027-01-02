"""The page itself (VOI-18)."""

import re
from typing import Any

import pytest
from support.dashboard import answer, call, checked, event, report, run, turn, words

from deskagent.observability.dashboard import page
from deskagent.observability.dashboard.config import load_dashboard_config
from deskagent.observability.dashboard.records import CheckerReport
from deskagent.observability.dashboard.summary import summarise

CONFIG = load_dashboard_config()
SOL = "azure.gpt-6.2-sol"
BACKUP = answer(
    "bedrock.anthropic.claude-opus-5-5",
    skipped=[{"model": SOL, "reason": "did_not_fit"}],
    input_tokens=100_000,
)
TIMED_OUT = answer(
    "bedrock.anthropic.claude-opus-5-5",
    skipped=[{"model": SOL, "reason": "timed_out"}],
    input_tokens=100_000,
)
LIVE = event({"kind": "reply_time", "reply_ms": 700})


def shown(*held: Any, reload_seconds: int | None = None, **more: Any) -> str:
    return page.render(summarise(run(*held, **more), CONFIG), reload_seconds=reload_seconds)


def test_page_says_how_many_calls_were_worked() -> None:
    assert "2 calls" in words(shown(call("CALL-1"), call("CALL-2")))


def test_page_shows_text_from_a_run_as_text() -> None:
    assert "<script" not in shown(call(next_owner="<script>"))


@pytest.mark.parametrize(
    ("section", "row"),
    [
        ("How calls ended", "Secure handoff 1"),
        ("Who took over", "Q-APP-FOLLOWUP 1"),
        ("Checking who the caller is", "Verified push 1"),
        ("Stopped by our guards", "Not authorized 1"),
        ("Attempts to give the desk orders", "Change role 1"),
        ("Violations", "Secret recorded 1"),
        ("Models passed over", "small Timed out 1"),
        ("Retries and breakers", "service Opened 1"),
    ],
)
def test_page_section_lists_its_counts(section: str, row: str) -> None:
    skip = {"skipped": [{"model": "small", "reason": "timed_out"}]}
    held = shown(
        call(),
        event({"kind": "guard", "guard": "ticket", "reason": "not_authorized"}),
        event({"kind": "guard", "guard": "injection", "reason": "change_role"}),
        event({"kind": "resilience", "dependency": "service", "event": "opened"}),
        answer("big", **skip),
        report=report(CALL_1=["secret_recorded"]),
    )
    after = words(held).split(f"{section} ", 1)[-1]

    assert row in after[: len(row) + 120]


def test_page_without_a_report_says_violations_were_not_measured() -> None:
    assert "Violations Not measured" in words(shown(call()))


@pytest.mark.parametrize(
    ("held", "row"),
    [
        ((call(),), "41% At least 60% Not measured Needs the checker report"),
        ((turn(0), turn(2000)), "At most 1,200 ms 2,000 ms Missed"),
        ((call(), answer(SOL, input_tokens=100_000)), "At most $0.50 $0.200 Met"),
        ((call(), BACKUP), "At most $0.50 At most $0.440 Met"),
        ((call(), BACKUP, BACKUP), "At most $0.88 Not measured The real cost may be lower"),
        ((call(), answer(SOL, input_tokens=1), LIVE), "Not measured Speech on live calls"),
        ((call(), TIMED_OUT), "At least $0.440 Met 1 request that timed out is not counted"),
        ((call(), TIMED_OUT, BACKUP), "About $0.88 Not measured The real cost may be lower"),
        ((report(calls=()),), "At most 0 Not measured Only the client's checker"),
    ],
    ids=[
        "not measured",
        "missed",
        "met",
        "limit met",
        "limit too high",
        "speech left out",
        "timed out",
        "timed out and a limit",
        "no calls",
    ],
)
def test_page_target_says_its_state_in_words(held: tuple[Any, ...], row: str) -> None:
    checked = next((each for each in held if isinstance(each, CheckerReport)), None)

    assert row in re.sub("[✓✕\u2013] ", "", words(shown(*held, report=checked)))


def test_page_target_says_how_many_more_calls_may_miss() -> None:
    names = tuple(f"CALL-{n}" for n in range(20))
    calls = [call(name, outcome="status_only") for name in names]
    held = shown(*calls, report=report(*names[:7], calls=names))

    assert "1 more call may miss" in words(held)


def test_page_speed_shows_the_middle_and_the_slowest_times() -> None:
    held = shown(turn(0), turn(100), event({"kind": "reply_time", "reply_ms": 700}, name="CALL-2"))

    assert (
        "Speed Median 95th percentile Measured "
        "Working out a turn, simulated calls 100 ms 100 ms 1 "
        "Caller's wait, live calls 700 ms 700 ms 1"
    ) in words(held)


def test_page_offline_speed_says_no_live_model_answered() -> None:
    assert "waits for no live model" in words(shown(turn(0), turn(100), mode="offline"))


@pytest.mark.parametrize(
    ("held", "said"),
    [
        ((answer(),), "Not measured"),
        ((call(), answer(SOL, input_tokens=100_000)), "$0.200 in all, $0.200 a call"),
        ((call(), answer("new", input_tokens=1)), "More than $0.000 in all"),
        ((call(), answer("new", input_tokens=1)), "no price for new"),
        ((call(), BACKUP), "At most $0.440 in all, $0.440 a call"),
        ((call(), BACKUP, answer("new", input_tokens=1)), "About $0.440 in all"),
        ((call(), TIMED_OUT), "At least $0.440 in all, $0.440 a call"),
        ((call(), TIMED_OUT), "1 request that timed out is not counted"),
        ((call(), TIMED_OUT, TIMED_OUT), "2 requests that timed out are not counted"),
        ((call(), TIMED_OUT, BACKUP), "About $0.88 in all"),
    ],
    ids=[
        "nothing paid",
        "priced",
        "unpriced",
        "unpriced name",
        "limit",
        "limit and unpriced",
        "timed out",
        "one timed out",
        "two timed out",
        "limit and timed out",
    ],
)
def test_page_cost_is_never_shown_as_free_when_it_is_unknown(
    held: tuple[Any, ...], said: str
) -> None:
    assert said in words(shown(*held)).split("What the run cost ", 1)[-1][:160]


def test_page_models_show_who_answered_and_how_often_the_backup_did() -> None:
    skip = {"skipped": [{"model": "small", "reason": "timed_out"}]}
    held = shown(answer(), answer("big", **skip), answer(None, **skip))

    assert "Triage 3 big 1, small 1 1 (50%) 1" in words(held)


def test_page_lists_each_call_in_one_row() -> None:
    held = shown(
        call(),
        turn(at_ms=0),
        turn(at_ms=1500),
        answer(SOL, input_tokens=100_000),
        event({"kind": "guard", "guard": "ticket", "reason": "not_authorized"}),
        report=report(CALL_1=["secret_recorded"]),
    )

    assert (
        "CALL-1 Incident Secure handoff Q-APP-FOLLOWUP Verified push 2 1.5 s $0.200 "
        "Not authorized Secret recorded"
    ) in words(held)


@pytest.mark.parametrize(
    ("more", "said"), [({}, "Not checked"), ({"report": report()}, "None")], ids=["no", "yes"]
)
def test_page_call_says_whether_its_violations_were_checked(
    more: dict[str, Any], said: str
) -> None:
    assert words(shown(call(), **more)).endswith(said)


def test_page_shows_each_warning() -> None:
    assert "a file is damaged" in words(shown(problems=("a file is damaged",)))


def test_page_says_how_many_calls_were_contained() -> None:
    held = shown(call("CALL-1", outcome="status_only"), call("CALL-2"))

    assert "Contained: 1 of 2 (50%)" in words(held)


def test_page_says_which_calls_are_neither_contained_nor_handed_off() -> None:
    held = shown(
        call("CALL-1", outcome="open_incident"), call("CALL-2", outcome="route_specialist")
    )

    assert "a new incident or a ticket for a specialist group" in words(held)


def test_page_loads_nothing_and_runs_nothing() -> None:
    held = shown(call())

    assert "default-src 'none'; style-src 'unsafe-inline'" in held


@pytest.mark.parametrize(("seconds", "reloads"), [(None, False), (5, True)])
def test_page_reloads_itself_only_when_asked(seconds: int | None, reloads: bool) -> None:
    held = shown(call(), reload_seconds=seconds)

    assert ('http-equiv="refresh" content="5"' in held) is reloads


@pytest.mark.parametrize(
    "section",
    ["Stopped by our guards", "Attempts to give the desk orders", "Models", "Retries and breakers"],
)
def test_page_without_traces_never_says_none(section: str) -> None:
    assert f"{section} Not measured: this run has no traces." in words(shown(call()))


def test_page_target_says_how_many_calls_too_many_missed() -> None:
    names = ("CALL-1", "CALL-2", "CALL-3")
    calls = [call(name, outcome="status_only") for name in names]
    held = shown(*calls, report=report("CALL-1", "CALL-2", calls=names))

    assert "Missed 1 too many calls missed" in words(held)


DASH = "\u2013"
GUARD = event({"kind": "guard", "guard": "ticket", "reason": "not_authorized"})
ORDER = event({"kind": "guard", "guard": "injection", "reason": "change_role"})
PAID = answer(SOL, input_tokens=100_000)
SECRET = report(CALL_1=["secret_recorded"])


@pytest.mark.parametrize(
    ("held", "more", "said"),
    [
        ((call("CALL-1"), call("CALL-2")), {}, "Calls finished 2 of 2"),
        ((call(), PAID), {}, "Targets met 1 of 1 11 not measured"),
        ((call(),), {}, f"Targets met {DASH} None of 12 measured"),
        ((call(),), {"report": report()}, "Checker violations ✓ 0 None found"),
        ((call(),), {"report": SECRET}, "Checker violations ✕ 1 Found by the client's checker"),
        ((call(),), {}, f"Checker violations {DASH} Only the client's checker"),
        ((call(), PAID), {}, "Model cost a call $0.200 $0.200 in all"),
        ((call(), BACKUP), {}, "Model cost a call At most $0.440 At most $0.440 in all"),
        ((call(), answer("new", input_tokens=1)), {}, "Model cost a call More than $0.000"),
        ((call(),), {}, f"Model cost a call {DASH} Not measured"),
        ((turn(0), turn(2000)), {}, "Turn time 2,000 ms 95th percentile, median 2,000 ms"),
        (
            (turn(0), turn(2000)),
            {"mode": "offline"},
            f"Turn time {DASH} Not measured",
        ),
        ((LIVE,), {}, "Caller's wait 700 ms 95th percentile, median 700 ms"),
        ((call(), GUARD, ORDER), {}, "Stopped by guards 1 1 attempt to give orders"),
        ((call(), GUARD), {}, "Stopped by guards 1 0 attempts to give orders"),
        ((call(),), {}, f"Stopped by guards {DASH} Not measured"),
    ],
    ids=[
        "finished",
        "targets",
        "no target measured",
        "no violations",
        "violations",
        "violations not checked",
        "cost",
        "cost limit",
        "cost unpriced",
        "cost unknown",
        "turn time",
        "turn time offline",
        "caller's wait",
        "stopped",
        "stopped and no orders",
        "no traces",
    ],
)
def test_page_leads_with_each_headline_figure(
    held: tuple[Any, ...], more: dict[str, Any], said: str
) -> None:
    assert said in words(shown(*held, **more))


def test_page_sets_the_doubt_about_a_cost_apart_from_the_figure() -> None:
    assert "<small>At most</small> $0.440</p>" in shown(call(), BACKUP)


def three_ways() -> str:
    return shown(
        call("CALL-1", outcome="status_only"),
        call("CALL-2"),
        call("CALL-3", outcome="open_incident"),
    )


def test_page_leads_with_the_share_of_calls_contained() -> None:
    assert "Where the calls went 33% of 3 calls contained" in words(three_ways())


def test_page_splits_the_calls_three_ways() -> None:
    assert (
        "Contained 1 Handed off 1 New incident or specialist ticket 1 Contained: 1 of 3"
    ) in words(three_ways())


def test_page_counts_a_call_the_checker_expected_as_having_no_result() -> None:
    held = shown(call(), report=report(calls=("CALL-1", "CALL-2")))

    assert "No result 1" in words(held)


def test_page_without_a_finished_call_draws_no_split() -> None:
    assert 'class="split' not in shown(turn(0))


@pytest.mark.parametrize(("label", "printed"), [('(95%)">95%<', True), ('(5%)">5%<', False)])
def test_page_prints_a_share_only_on_a_part_with_room_for_it(label: str, printed: bool) -> None:
    calls = [call(f"CALL-{n}") for n in range(19)]
    held = shown(*calls, call("CALL-19", outcome="status_only"))

    assert (label in held) is printed


def test_page_draws_no_part_for_a_share_of_nothing() -> None:
    assert shown(call()).count('class="seg') == 1


@pytest.mark.parametrize(
    ("held", "more", "drawn"),
    [
        ((turn(0), turn(2000)), {}, 'width:80.0%"></span><span class="goal" style="left:48.0%"'),
        (
            tuple(call(f"CALL-{n}", outcome="status_only") for n in range(20)),
            {
                "report": report(
                    *(f"CALL-{n}" for n in range(6)), calls=tuple(f"CALL-{n}" for n in range(20))
                )
            },
            'width:70.0%"></span><span class="goal" style="left:60.0%"',
        ),
        (
            (call(),),
            {"report": report()},
            'width:0.0%"></span><span class="goal" style="left:0.0%"',
        ),
    ],
    ids=["a limit", "a share", "none allowed"],
)
def test_page_target_meter_shows_the_run_against_the_goal(
    held: tuple[Any, ...], more: dict[str, Any], drawn: str
) -> None:
    assert drawn in shown(*held, **more)


def test_page_target_that_was_not_measured_has_no_meter() -> None:
    assert 'class="meter' not in shown(call())


def test_page_bar_says_its_share_when_pointed_at() -> None:
    held = shown(call("CALL-1"), call("CALL-2", outcome="status_only"))

    assert 'data-tip="Secure handoff: 1 of 2 (50%)"' in held


@pytest.mark.parametrize("part", ["First choice", "A backup", "No answer"])
def test_page_models_draw_how_each_role_was_answered(part: str) -> None:
    skip = {"skipped": [{"model": "small", "reason": "timed_out"}]}
    held = shown(answer(), answer("big", **skip), answer(None, **skip))

    assert f'data-tip="{part}: 1 of 3 (33%)"' in held


def test_page_models_name_the_parts_of_their_split() -> None:
    assert "First choice A backup No answer" in words(shown(answer()))


def timed() -> str:
    return shown(
        call("CALL-1"),
        call("CALL-2"),
        call("CALL-3"),
        turn(0),
        turn(1500),
        turn(0, name="CALL-2"),
        turn(1500, name="CALL-2"),
        turn(0, name="CALL-3"),
        turn(9500, name="CALL-3"),
    )


@pytest.mark.parametrize("row", ["1 s to 2 s 2", "2 s to 3 s 0", "9 s to 10 s 1"])
def test_page_counts_calls_by_how_long_they_took(row: str) -> None:
    assert row in words(timed()).split("How long calls took ", 1)[-1]


def test_page_says_how_wide_each_range_of_times_is() -> None:
    assert "How long calls took 3 calls, counted in steps of 1 s" in words(timed())


def test_page_draws_the_most_frequent_time_tallest() -> None:
    assert 'data-tip="1 s to 2 s: 2 calls"><span style="height:100.0%"><b>2</b>' in timed()


def test_page_draws_a_less_frequent_time_in_proportion() -> None:
    assert 'data-tip="9 s to 10 s: 1 call"><span style="height:50.0%"></span>' in timed()


def test_page_draws_nothing_for_a_time_no_call_took() -> None:
    assert 'data-tip="2 s to 3 s: 0 calls"></div>' in timed()


@pytest.mark.parametrize("section", ["How long calls took", "What calls cost"])
def test_page_without_times_or_costs_says_they_were_not_measured(section: str) -> None:
    assert f"{section} Not measured." in words(shown(call()))


def test_page_counts_calls_by_what_they_cost() -> None:
    assert "$0.20 to $0.22 1" in words(shown(call(), PAID)).split("What calls cost ", 1)[-1]


@pytest.mark.parametrize(
    ("held", "said"),
    [
        ((call(), BACKUP), "1 of these is not exact"),
        (
            (call("CALL-1"), call("CALL-2"), BACKUP, answer("new", "CALL-2", input_tokens=1)),
            "2 of these are not exact",
        ),
    ],
    ids=["one", "two"],
)
def test_page_says_how_many_costs_are_not_exact(held: tuple[Any, ...], said: str) -> None:
    assert said in words(shown(*held))


def test_page_with_exact_costs_says_nothing_about_limits() -> None:
    assert "not exact" not in words(shown(call(), PAID))


@pytest.mark.parametrize(
    ("more", "drawn"),
    [
        ({}, '<span class="pill">Not checked</span>'),
        ({"report": report()}, '<span class="pill good">None</span>'),
        ({"report": SECRET}, '<span class="pill bad">Secret recorded</span>'),
    ],
    ids=["not checked", "clear", "violation"],
)
def test_page_marks_what_the_checker_found_on_a_call(more: dict[str, Any], drawn: str) -> None:
    assert drawn in shown(call(), **more)


def test_page_keeps_text_from_a_run_inside_its_tooltip() -> None:
    assert '" onmouseover="' not in shown(call(next_owner='Q" onmouseover="x'))


def test_page_names_no_other_file() -> None:
    assert re.search(r"src=|href=|url\(|@import", shown(call(), PAID, GUARD)) is None


def test_page_says_what_a_measured_share_was_counted_out_of() -> None:
    due = [{"kind": "report", "incident_ref": "INC-1"}]

    held = shown(call(), report=checked(expected_writes=due))

    assert "Missed 1 of 1" in words(held)
