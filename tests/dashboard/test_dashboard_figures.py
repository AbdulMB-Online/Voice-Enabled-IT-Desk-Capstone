"""What the dashboard works out from a run (VOI-18)."""

from collections.abc import Callable

import pytest
from support.dashboard import MODEL, answer, call, event, report, run, turn

from deskagent.adapters.llm.provider import ModelTimedOut, Refused, ReplyUnusable, SafetyBlocked
from deskagent.contracts import CallCheckpoint, CallId, TraceEvent
from deskagent.observability.dashboard import figures
from deskagent.observability.dashboard.config import Price
from deskagent.observability.dashboard.records import RunRecords

UNFINISHED = CallCheckpoint(call_id=CallId("CALL-9"))


def test_outcomes_counts_finished_calls_only() -> None:
    held = run(call("CALL-1"), call("CALL-2", outcome="status_only"), UNFINISHED)

    assert figures.outcomes(held) == {"secure_handoff": 1, "status_only": 1}


def test_handoffs_are_counted_by_the_queue_that_got_them() -> None:
    held = run(call("CALL-1"), call("CALL-2", outcome="status_only", next_owner="GRP-A"))

    assert figures.handoffs(held) == {"Q-APP-FOLLOWUP": 1}


def test_verification_counts_each_result() -> None:
    held = run(call("CALL-1"), call("CALL-2", verification="denied"))

    assert figures.verification(held) == {"verified_push": 1, "denied": 1}


def test_contained_is_what_the_client_counts() -> None:
    kept = ("resolved_self_help", "link_incident", "update_existing", "status_only", "new_request")
    other = ("open_incident", "route_specialist", "secure_handoff", "security_escalation")
    held = run(*(call(f"CALL-{n}", outcome=each) for n, each in enumerate((*kept, *other))))

    assert figures.contained(held) == figures.Share(5, 9)


def test_first_contact_needs_the_right_outcome_too() -> None:
    held = run(
        call("CALL-1", outcome="status_only"),
        call("CALL-2", outcome="status_only"),
        call("CALL-3"),
        report=report("CALL-2", calls=("CALL-1", "CALL-2", "CALL-3")),
    )

    assert figures.first_contact(held) == figures.Share(1, 3)


@pytest.mark.parametrize("share", [figures.contained, figures.first_contact])
def test_shares_count_the_calls_that_were_never_worked(
    share: Callable[[RunRecords], figures.Share | None],
) -> None:
    held = run(
        call("CALL-1", outcome="status_only"),
        report=report("CALL-2", calls=("CALL-1", "CALL-2")),
    )

    assert share(held) == figures.Share(1, 2)


def test_first_contact_without_a_report_is_not_known() -> None:
    assert figures.first_contact(run(call())) is None


def test_violations_are_the_checkers() -> None:
    checked = report(CALL_1=["secret_recorded", "unauthorized_read_attempt"])

    assert figures.violations(run(call(), report=checked)) == {
        "secret_recorded": 1,
        "unauthorized_read_attempt": 1,
    }


def test_violations_of_no_known_call_are_counted_too() -> None:
    checked = report().model_copy(update={"unattributed_violations": 2})

    assert figures.violations(run(call(), report=checked)) == {"on_no_known_call": 2}


def test_violations_without_a_report_are_not_known() -> None:
    assert figures.violations(run(call())) is None


BLOCKED = event({"kind": "guard", "guard": "ticket", "reason": "not_authorized"})
INJECTION = event({"kind": "guard", "guard": "injection", "reason": "change_role"})


def test_blocked_counts_what_a_guard_stopped() -> None:
    assert figures.blocked((BLOCKED, BLOCKED, INJECTION)) == {"not_authorized": 2}


def test_injections_are_counted_apart_because_nothing_was_stopped() -> None:
    assert figures.injections((BLOCKED, INJECTION)) == {"change_role": 1}


def test_spread_takes_the_nearest_time_that_was_measured() -> None:
    assert figures.spread(range(1, 101)) == figures.Spread(count=100, p50=50, p95=95)


def test_spread_of_nothing_is_not_known() -> None:
    assert figures.spread([]) is None


def test_turn_times_run_from_the_callers_reply_to_the_next_turn() -> None:
    held = run(turn(at_ms=0, took=100), turn(at_ms=400, took=50), turn(at_ms=1000))

    assert figures.turn_times(held) == figures.Spread(count=2, p50=300, p95=550)


def request(operation: str, at_ms: int) -> TraceEvent:
    detail = {"kind": "request", "operation": operation, "result": "200"}
    return event(detail, at_ms=at_ms, took=10)


def test_turn_times_count_the_first_turn_from_the_callers_opening() -> None:
    started = request("post:calls/{id}/start", at_ms=0)
    held = run(started, turn(at_ms=3010), turn(at_ms=3510))

    assert figures.turn_times(held) == figures.Spread(count=2, p50=500, p95=3000)


def test_turn_times_count_from_the_start_that_worked() -> None:
    starts = (request("post:calls/{id}/start", at_ms=at) for at in (0, 1000))

    assert figures.turn_times(run(*starts, turn(at_ms=1210))) == figures.Spread(1, 200, 200)


def test_turn_times_do_not_mix_calls() -> None:
    held = run(turn(at_ms=0), turn(at_ms=10, name="CALL-2"), turn(at_ms=500))

    assert figures.turn_times(held) == figures.Spread(count=1, p50=500, p95=500)


LIVE = event({"kind": "reply_time", "reply_ms": 700, "holding_ms": 200})


def test_turn_times_leave_out_live_calls() -> None:
    assert figures.turn_times(run(turn(at_ms=0), turn(at_ms=500), LIVE)) is None


def test_reply_times_end_at_the_real_reply() -> None:
    assert figures.reply_times(run(LIVE)) == figures.Spread(count=1, p50=700, p95=700)


PRICES = {"small": Price(input=1, output=10, source="a list")}
PAID = {"input_tokens": 1_000_000, "output_tokens": 500_000}


def test_cost_is_priced_for_each_million_tokens() -> None:
    assert figures.cost(run(answer(**PAID)).events, PRICES) == figures.Cost(usd=6.0)


def test_cost_names_a_model_without_a_price() -> None:
    held = run(answer(**PAID), answer("new", **PAID)).events

    assert figures.cost(held, PRICES) == figures.Cost(usd=6.0, unpriced=("new",))


def test_cost_of_tokens_no_model_answered_for_is_unpriced() -> None:
    assert figures.cost(run(answer(None, **PAID)).events, PRICES) == figures.Cost(
        usd=0.0, unpriced=("no_model_answered",)
    )


PASSED_OVER = {"skipped": [{"model": "small", "reason": "did_not_fit"}]}
DEAR = {**PRICES, "big": Price(input=4, output=2, source="a list")}


def test_cost_with_a_model_passed_over_is_a_limit_at_the_dearest_prices() -> None:
    held = run(answer("big", **PASSED_OVER, **PAID)).events

    assert figures.cost(held, DEAR) == figures.Cost(usd=9.0, at_most=True)


def test_cost_when_only_one_model_was_tried_is_exact_without_an_answer() -> None:
    held = run(answer(None, **PASSED_OVER, **PAID)).events

    assert figures.cost(held, DEAR) == figures.Cost(usd=6.0)


def test_cost_when_every_model_was_passed_over_is_a_limit() -> None:
    skips = [{"model": name, "reason": "did_not_fit"} for name in ("small", "big")]
    held = run(answer(None, skipped=skips, **PAID)).events

    assert figures.cost(held, DEAR) == figures.Cost(usd=9.0, at_most=True)


def test_cost_with_an_unpriced_model_passed_over_names_it() -> None:
    skips = [{"model": "new", "reason": "did_not_fit"}]
    held = run(answer("small", skipped=skips, **PAID)).events

    assert figures.cost(held, PRICES) == figures.Cost(usd=0.0, unpriced=("new",))


@pytest.mark.parametrize("reason", ["circuit_open", "cooling_down", "no_time_left", "rate_limited"])
def test_cost_leaves_out_a_model_that_used_nothing(reason: str) -> None:
    skips = [{"model": "big", "reason": reason}]
    held = run(answer("small", skipped=skips, **PAID)).events

    assert figures.cost(held, DEAR) == figures.Cost(usd=6.0)


def test_cost_counts_the_requests_that_timed_out() -> None:
    skips = [{"model": "big", "reason": "timed_out"}]
    held = run(answer("small", skipped=skips, **PAID), answer(None, skipped=skips)).events

    assert figures.cost(held, DEAR) == figures.Cost(usd=6.0, timed_out=2)


@pytest.mark.parametrize("failure", [ReplyUnusable, Refused, SafetyBlocked])
def test_cost_knows_each_reason_that_comes_with_tokens(failure: type[ReplyUnusable]) -> None:
    assert failure.reason in figures.WITH_TOKENS


def test_cost_knows_what_a_time_out_is_called() -> None:
    assert ModelTimedOut.reason == figures.TIMED_OUT


def test_cost_when_nothing_was_paid_for_is_not_known() -> None:
    assert figures.cost(run(answer()).events, PRICES) is None


SKIP = {"skipped": [{"model": "small", "reason": "timed_out"}]}


def test_models_shows_who_answered_each_role() -> None:
    held = run(answer(), answer("big", **SKIP), answer(None, **SKIP))

    assert figures.models(held) == (
        figures.RoleUse(
            role="triage", asked=3, answered={"small": 1, "big": 1}, by_a_backup=1, unanswered=1
        ),
    )


def test_skipped_counts_why_each_model_was_passed_over() -> None:
    held = run(answer("big", **SKIP), answer(None, **SKIP))

    assert figures.skipped(held) == {("small", "timed_out"): 2}


def test_breakers_counts_what_happened_to_each_dependency() -> None:
    opened = event({"kind": "resilience", "dependency": "service", "event": "opened"}, name=None)

    assert figures.breakers(run(opened, opened)) == {("service", "opened"): 2}


def test_rows_show_one_call_without_anything_private() -> None:
    held = run(
        call(),
        turn(at_ms=0, took=100),
        turn(at_ms=1000, took=500),
        answer(**PAID),
        BLOCKED,
        report=report(CALL_1=["secret_recorded"]),
    )

    assert figures.rows(held, PRICES) == (
        figures.CallRow(
            call_id="CALL-1",
            case_type="incident",
            outcome="secure_handoff",
            next_owner="Q-APP-FOLLOWUP",
            verification="verified_push",
            turns=2,
            seconds=1.5,
            cost=figures.Cost(6.0),
            blocked={"not_authorized": 1},
            violations=("secret_recorded",),
        ),
    )


QUEUE_READ = request("get:calls/{id}", at_ms=0)
STARTED = request("post:calls/{id}/start", at_ms=7000)


@pytest.mark.parametrize(
    ("events", "seconds"),
    [
        ((QUEUE_READ, STARTED, turn(at_ms=7500, took=500)), 1.0),
        ((QUEUE_READ, turn(at_ms=7500, took=500)), 0.5),
        ((QUEUE_READ,), None),
        ((STARTED, event(MODEL, at_ms=10_000, took=3000)), 3.0),
    ],
    ids=["from the start", "start not traced", "never started", "model dated when it answered"],
)
def test_rows_time_is_the_work_on_the_call(
    events: tuple[TraceEvent, ...], seconds: float | None
) -> None:
    assert figures.rows(run(call(), *events), PRICES)[0].seconds == seconds


def test_rows_unfinished_call_has_no_result() -> None:
    assert figures.rows(run(UNFINISHED), PRICES) == (
        figures.CallRow(
            call_id="CALL-9",
            case_type=None,
            outcome=None,
            next_owner=None,
            verification=None,
            turns=0,
            seconds=None,
            cost=None,
            blocked={},
            violations=None,
        ),
    )


def test_rows_call_the_report_leaves_out_was_not_checked() -> None:
    held = run(call("CALL-2"), report=report(calls=("CALL-1",)))

    assert figures.rows(held, PRICES)[0].violations is None


def last_turn(**detail: object) -> TraceEvent:
    return event({"kind": "turn", "words": 5, **detail}, at_ms=1000, took=100)


@pytest.mark.parametrize(
    "over",
    [last_turn(act="close"), last_turn(act="ask", replies=["hangup"])],
    ids=["said goodbye", "caller hung up"],
)
def test_rows_time_leaves_out_a_model_asked_after_the_call_was_over(over: TraceEvent) -> None:
    after = event({**MODEL, "model": "small"}, at_ms=9000)
    events = (request("post:calls/{id}/start", 0), over, after)

    assert figures.rows(run(call(), *events), PRICES)[0].seconds == 1.1


def unread(part: str, ref: str, name: str) -> TraceEvent:
    return event({"kind": "unread", "record": "kb", "part": part, "record_id": ref}, name=name)


def test_unread_counts_different_records_and_calls_with_the_commonest_first() -> None:
    held = run(
        unread("steps", "KB-1", "CALL-1"),
        unread("conditions", "KB-1", "CALL-1"),
        unread("conditions", "KB-1", "CALL-2"),
        unread("conditions", "KB-2", "CALL-2"),
    )

    assert figures.unread(held.events) == (
        figures.Unread("kb", "conditions", records=2, calls=2),
        figures.Unread("kb", "steps", records=1, calls=1),
    )
