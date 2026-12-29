"""The page itself (VOI-18)."""

import re
from typing import Any

import pytest
from support.dashboard import answer, call, event, report, run, turn, words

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
        ((call(),), "41% At least 65% Not measured Needs the checker report"),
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
    held = shown(*calls, report=report(*names[:6], calls=names))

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
