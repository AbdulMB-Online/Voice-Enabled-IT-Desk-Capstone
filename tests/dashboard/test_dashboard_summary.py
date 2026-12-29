"""What the page is given: everything it may show, and nothing else (VOI-18)."""

import pytest
from support.dashboard import call, report, run

from deskagent.contracts import CallCheckpoint, CallId
from deskagent.observability.dashboard import summary
from deskagent.observability.dashboard.config import load_dashboard_config
from deskagent.observability.persistence_report import RunHistory

CONFIG = load_dashboard_config()
WHOLE = RunHistory(run_id="r1", storage="memory", finished=True, complete=True, lost={}, notes=())


def test_summary_holds_nothing_private() -> None:
    held = run(call(outcome="status_only", reference="IT-4242"), history=WHOLE)
    said = repr(summary.summarise(held, CONFIG))

    assert [
        private for private in ("EMP-7777", "IT-4242", "Private words") if private in said
    ] == []


def test_summary_of_a_whole_run_warns_of_nothing() -> None:
    assert summary.summarise(run(call(), history=WHOLE), CONFIG).warnings == ()


@pytest.mark.parametrize(
    ("change", "warning"),
    [
        ({"finished": False, "complete": False}, "still going"),
        ({"complete": False, "lost": {"trace": 3}}, "could not be kept"),
    ],
)
def test_summary_warns_when_the_history_is_not_whole(
    change: dict[str, object], warning: str
) -> None:
    held = run(call(), history=WHOLE.model_copy(update=change))

    assert [warning in said for said in summary.summarise(held, CONFIG).warnings] == [True]


def test_summary_warns_of_unfinished_calls_when_the_run_is_over() -> None:
    held = run(call(), CallCheckpoint(call_id=CallId("CALL-9")), history=WHOLE)

    assert summary.summarise(held, CONFIG).warnings == ("1 call has no result.",)


def test_summary_warns_of_calls_that_were_never_worked() -> None:
    held = run(call(), history=WHOLE, report=report(calls=("CALL-1", "CALL-2", "CALL-3")))

    assert summary.summarise(held, CONFIG).warnings == (
        "2 calls in the checker's report were not worked in this run. They count as missed.",
    )


def test_summary_passes_on_what_could_not_be_read() -> None:
    held = run(call(), history=WHOLE, problems=("a file is damaged",))

    assert summary.summarise(held, CONFIG).warnings == ("a file is damaged",)
