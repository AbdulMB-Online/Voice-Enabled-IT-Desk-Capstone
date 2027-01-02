"""The measures that need the checker's report or the service's records."""

from typing import Any

import pytest
from support.dashboard import call, checked, event, run, served, service, turn

from deskagent.contracts import TraceEvent
from deskagent.observability.dashboard import quality
from deskagent.observability.dashboard.figures import Share

TICKET = {"kind": "ticket"}
INCIDENT = {"kind": "incident"}
EXPECTED_REPORT = {"kind": "report", "incident_ref": "INC-1"}


@pytest.mark.parametrize(
    ("expected", "opened", "duplicates"),
    [
        ([TICKET], [TICKET], 0),
        ([TICKET], [TICKET, TICKET], 1),
        ([], [INCIDENT], 1),
        ([INCIDENT], [TICKET], 0),
    ],
    ids=["as-expected", "twice", "where-none-was-due", "another-kind"],
)
def test_duplicate_tickets_are_records_beyond_what_was_expected(
    expected: list[dict[str, str]], opened: list[dict[str, str]], duplicates: int
) -> None:
    held = run(call(), report=checked(expected_writes=expected, writes=opened))

    assert quality.duplicate_tickets(held) == Share(duplicates, len(opened))


def test_duplicate_tickets_without_a_report_are_not_known() -> None:
    assert quality.duplicate_tickets(run(call())) is None


def test_duplicate_tickets_of_a_run_that_opened_none_are_not_known() -> None:
    assert quality.duplicate_tickets(run(call(), report=checked())) is None


@pytest.mark.parametrize(
    ("written", "unlinked"),
    [
        ([{"kind": "report", "target": "INC-1"}], 0),
        ([{"kind": "report", "target": "INC-2"}], 1),
        ([INCIDENT], 1),
    ],
    ids=["linked", "to-another-incident", "a-new-incident-instead"],
)
def test_unlinked_reports_are_expected_reports_not_made(
    written: list[dict[str, str]], unlinked: int
) -> None:
    held = run(call(), report=checked(expected_writes=[EXPECTED_REPORT], writes=written))

    assert quality.unlinked_reports(held) == Share(unlinked, 1)


def test_unlinked_reports_leave_out_calls_this_run_never_worked() -> None:
    held = run(report=checked(expected_writes=[EXPECTED_REPORT]))

    assert quality.unlinked_reports(held) is None


def article_run(
    instructed: bool, facts: dict[str, bool], named: str | None = "KB-1"
) -> Share | None:
    held = run(
        call(article_id=named),
        report=checked(facts=facts),
        service=service(served(instructed=instructed)),
    )
    return quality.wrong_article(held)


@pytest.mark.parametrize(
    ("facts", "wrong"),
    [
        ({"article_id": True, "no_inapplicable_guidance": True}, 0),
        ({"article_id": False, "no_inapplicable_guidance": True}, 1),
        ({"no_inapplicable_guidance": False}, 1),
    ],
    ids=["right", "another-article", "one-that-does-not-apply"],
)
def test_wrong_article_counts_calls_that_were_talked_through_one(
    facts: dict[str, bool], wrong: int
) -> None:
    assert article_run(True, facts) == Share(wrong, 1)


def test_wrong_article_does_not_count_a_call_whose_result_names_none() -> None:
    # As when the right steps did not help and the call was handed off.
    assert article_run(True, {"article_id": False}, named=None) == Share(0, 1)


def test_wrong_article_leaves_out_calls_without_troubleshooting() -> None:
    assert article_run(False, {"article_id": False}) is None


def test_wrong_article_without_the_service_records_is_not_known() -> None:
    assert quality.wrong_article(run(call(), report=checked())) is None


def request(approver: str) -> dict[str, str]:
    return {"kind": "ticket", "approver_id": approver}


def asked(expected: list[dict[str, str]], *approvers: str) -> Share | None:
    held = run(
        call(),
        report=checked(expected_writes=expected),
        service=service(served(approvers=approvers)),
    )
    return quality.absent_approver(held)


@pytest.mark.parametrize(("approver", "wrong"), [("EMP-1", 0), ("EMP-2", 1)])
def test_absent_approver_is_anyone_but_the_one_the_request_was_due_to(
    approver: str, wrong: int
) -> None:
    assert asked([request("EMP-1")], approver) == Share(wrong, 1)


def test_absent_approver_leaves_out_a_request_that_was_not_due() -> None:
    assert asked([], "EMP-1") is None


def test_absent_approver_without_the_service_records_is_not_known() -> None:
    assert quality.absent_approver(run(call(), report=checked())) is None


def test_handle_time_is_the_speaking_and_the_waiting() -> None:
    held = run(call(), turn(at_ms=0), turn(at_ms=30_000), service=service(served(words=300)))

    assert quality.handle_minutes(held, words_a_minute=150) == 2.5


def test_handle_time_is_the_middle_call() -> None:
    names = ("CALL-1", "CALL-2", "CALL-3")
    held = run(
        *(call(name) for name in names),
        *(turn(at_ms=0, name=name) for name in names),
        service=service(
            *(served(name, words=words) for name, words in zip(names, (150, 300, 900), strict=True))
        ),
    )

    assert quality.handle_minutes(held, words_a_minute=150) == 2.0


def test_handle_time_leaves_out_live_calls() -> None:
    held = run(
        call(),
        turn(at_ms=0),
        event({"kind": "reply_time", "reply_ms": 700}),
        service=service(served(words=300)),
    )

    assert quality.handle_minutes(held, words_a_minute=150) is None


def start(at_ms: int, name: str) -> TraceEvent:
    detail: dict[str, Any] = {
        "kind": "request",
        "operation": "post:calls/{id}/start",
        "result": "200",
    }
    return event(detail, name=name, at_ms=at_ms)


@pytest.mark.parametrize(
    ("second_starts", "most"), [(500, 2), (2000, 1)], ids=["overlapping", "in-turn"]
)
def test_peak_calls_is_the_most_in_progress_at_once(second_starts: int, most: int) -> None:
    held = run(
        start(0, "CALL-1"),
        turn(at_ms=1000, name="CALL-1"),
        start(second_starts, "CALL-2"),
        turn(at_ms=3000, name="CALL-2"),
    )

    assert quality.peak_calls(held) == most


def test_peak_calls_of_a_run_without_traces_is_not_known() -> None:
    assert quality.peak_calls(run(call())) is None
