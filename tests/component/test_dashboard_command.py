"""`deskagent dashboard` on a run folder, as a person would start it."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from support.dashboard import call, event, turn, words
from support.service_state import state_file

from deskagent import bootstrap, cli
from deskagent.adapters.files import RunFolder, create_run, write_traces
from deskagent.cli import main
from deskagent.contracts import CallId, RunInfo, SubmissionEntry, TraceEvent
from deskagent.observability.persistence_report import PersistenceReport

RELOADS = 'http-equiv="refresh"'
INFO = RunInfo(service_url="http://127.0.0.1:1/", mode="offline", stand_ins=())


@pytest.fixture
async def kept(tmp_path: Path) -> RunFolder:
    """A run of one call that is still going."""
    kept = create_run(tmp_path / "run", INFO)
    entry = call().entry
    assert isinstance(entry, SubmissionEntry)
    await kept.checkpoints.begin(CallId("CALL-1"))
    await kept.checkpoints.settle(CallId("CALL-1"), entry)
    write_traces(kept.traces, [turn(0)])
    kept.write_history(PersistenceReport("memory").history(finished=False))
    return kept


def finish(kept: RunFolder) -> None:
    kept.write_history(PersistenceReport("memory").history(finished=True))


def make(kept: RunFolder, *more: str) -> int:
    return main(["dashboard", "--run-dir", str(kept.submission.parent), *more])


def page(kept: RunFolder) -> str:
    return (kept.submission.parent / "dashboard.html").read_text("utf-8")


def test_dashboard_command_needs_no_mode_or_service(kept: RunFolder) -> None:
    assert make(kept) == 0


def test_dashboard_command_puts_the_page_in_the_run_folder(kept: RunFolder) -> None:
    make(kept)

    assert "1 call, 1 finished" in words(page(kept))


def test_dashboard_command_says_where_the_page_is(
    kept: RunFolder, capsys: pytest.CaptureFixture[str]
) -> None:
    make(kept)

    assert capsys.readouterr().out == f"dashboard: {kept.submission.parent / 'dashboard.html'}\n"


def test_dashboard_command_on_a_folder_with_no_run_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["dashboard", "--run-dir", str(tmp_path)])

    assert (code, capsys.readouterr().err) == (
        2,
        "dashboard error: the run folder holds no run to show\n",
    )


def test_dashboard_command_can_put_the_page_elsewhere(kept: RunFolder, tmp_path: Path) -> None:
    make(kept, "--out", str(tmp_path / "mine.html"))

    assert (tmp_path / "mine.html").exists()


def test_dashboard_command_that_cannot_write_the_page_says_so(
    kept: RunFolder, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = make(kept, "--out", str(tmp_path / "missing" / "mine.html"))

    assert (code, capsys.readouterr().err) == (
        2,
        "dashboard error: the page cannot be written there\n",
    )


def test_dashboard_command_takes_the_checkers_report(kept: RunFolder, tmp_path: Path) -> None:
    (tmp_path / "report.json").write_text(
        '{"unattributed_violations": 0, "per_call": [{"call_id": "CALL-1", '
        '"checks": {"outcome": true}, "violations": ["secret_recorded"]}]}',
        encoding="utf-8",
    )
    make(kept, "--checker-report", str(tmp_path / "report.json"))

    assert "Violations Secret recorded 1" in words(page(kept))


def test_dashboard_command_makes_a_page_that_stays_as_it_is(kept: RunFolder) -> None:
    make(kept)

    assert RELOADS not in page(kept)


class Finishing:
    """A timer for the watch. The run ends while it waits, and it keeps the page it saw."""

    def __init__(self, kept: RunFolder) -> None:
        self._kept = kept
        self.seen: list[str] = []
        self.meanwhile: Callable[[], object] = lambda: None  # what else happens during the wait

    def elapsed(self) -> float:
        return 0.0

    async def sleep(self, seconds: float) -> None:
        self.seen.append(page(self._kept))
        self.meanwhile()
        finish(self._kept)


@pytest.fixture
def timer(kept: RunFolder, monkeypatch: pytest.MonkeyPatch) -> Finishing:
    timer = Finishing(kept)
    monkeypatch.setattr(bootstrap, "SystemTimer", lambda: timer)
    return timer


def test_dashboard_watch_makes_pages_that_reload_while_the_run_goes_on(
    kept: RunFolder, timer: Finishing
) -> None:
    make(kept, "--watch")

    assert [RELOADS in seen for seen in timer.seen] == [True]


def test_dashboard_watch_ends_with_the_run_on_a_page_that_stays(
    kept: RunFolder, timer: Finishing
) -> None:
    code = make(kept, "--watch")

    assert (code, RELOADS in page(kept)) == (0, False)


def test_dashboard_watch_stopped_by_hand_is_no_error(
    kept: RunFolder, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def stopped(*_: object, **__: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "watch_dashboard", stopped)

    assert make(kept, "--watch") == 0


def test_dashboard_command_measures_from_the_services_records(
    kept: RunFolder, tmp_path: Path
) -> None:
    # The service took a request that asked EMP-1, and it was due to EMP-2.
    due = {"kind": "ticket", "approver_id": "EMP-2"}
    checked = {"call_id": "CALL-1", "checks": {"outcome": True}, "violations": []}
    report = tmp_path / "report.json"
    held = {"unattributed_violations": 0, "per_call": [checked | {"expected_writes": [due]}]}
    report.write_text(json.dumps(held), "utf-8")

    make(kept, "--checker-report", str(report), "--service-state", str(state_file(tmp_path)))

    assert "100% ✕ Missed 1 of 1" in words(page(kept))


def another_run(folder: Path, *events: TraceEvent) -> Path:
    """A run as the harness leaves it, in a folder of that name."""
    write_traces(create_run(folder / "run", INFO).traces, events)
    return folder


def test_dashboard_command_takes_live_calls(kept: RunFolder, tmp_path: Path) -> None:
    spoken = another_run(tmp_path / "spoken", event({"kind": "reply_time", "reply_ms": 700}))
    make(kept, "--live-calls", str(spoken / "run"))

    assert "1 reply on 1 live call made apart from this run" in words(page(kept))


def test_dashboard_command_takes_runs_to_compare(kept: RunFolder, tmp_path: Path) -> None:
    others = [another_run(tmp_path / name, turn(0)) for name in ("first", "second")]
    make(kept, "--compare", *map(str, others))

    drawn = words(page(kept))
    assert ["first 2 Mar" in drawn, "second 2 Mar" in drawn] == [True, True]


def test_dashboard_command_names_all_folders_without_a_run_at_once(
    kept: RunFolder, tmp_path: Path
) -> None:
    make(kept, "--live-calls", str(tmp_path / "one"), "--compare", str(tmp_path / "two"))

    assert "Left out, as no run was found there: one, two." in words(page(kept))


@pytest.mark.parametrize("option", ["--live-calls", "--compare"])
def test_dashboard_command_says_which_folder_holds_no_run(
    option: str, kept: RunFolder, tmp_path: Path
) -> None:
    (tmp_path / "empty").mkdir()
    make(kept, option, str(tmp_path / "empty"))

    assert "Left out, as no run was found there: empty." in words(page(kept))


def test_dashboard_command_compares_with_a_runs_report(kept: RunFolder, tmp_path: Path) -> None:
    other = another_run(tmp_path / "other", turn(0))
    held = {"passed": True, "metrics": {"outcome_accuracy": 0.875}}
    nothing = {"unattributed_violations": 0, "per_call": []}
    (other / "report.json").write_text(json.dumps(held | nothing), "utf-8")
    make(kept, "--compare", str(other))

    assert "87.5%" in words(page(kept))


def test_dashboard_watch_shows_the_runs_to_compare(
    kept: RunFolder, timer: Finishing, tmp_path: Path
) -> None:
    make(kept, "--watch", "--compare", str(another_run(tmp_path / "other", turn(0))))

    assert ["Runs compared" in seen for seen in timer.seen] == [True]


def test_dashboard_command_keeps_two_runs_of_the_same_name_apart(
    kept: RunFolder, tmp_path: Path
) -> None:
    others = [another_run(tmp_path / place / "same", turn(0)) for place in ("one", "two")]
    make(kept, "--compare", *map(str, others))

    assert words(page(kept)).count("same 2 Mar") == 2


def test_dashboard_watch_reads_a_run_to_compare_again_on_each_page(
    kept: RunFolder, timer: Finishing, tmp_path: Path
) -> None:
    other = another_run(tmp_path / "other", turn(0))
    held = {"passed": True, "metrics": {"outcome_accuracy": 0.875}}
    nothing = {"unattributed_violations": 0, "per_call": []}
    timer.meanwhile = lambda: (other / "report.json").write_text(json.dumps(held | nothing))
    make(kept, "--watch", "--compare", str(other))

    assert ["87.5%" in words(seen) for seen in (*timer.seen, page(kept))] == [False, True]


def test_dashboard_watch_reads_live_calls_again_on_each_page(
    kept: RunFolder, timer: Finishing, tmp_path: Path
) -> None:
    spoken = create_run(tmp_path / "spoken" / "run", INFO)
    write_traces(spoken.traces, [])
    heard = [event({"kind": "reply_time", "reply_ms": 700})]
    timer.meanwhile = lambda: write_traces(spoken.traces, heard)
    make(kept, "--watch", "--live-calls", str(tmp_path / "spoken" / "run"))

    found = "1 reply on 1 live call made apart from this run"
    assert [found in words(seen) for seen in (*timer.seen, page(kept))] == [False, True]


def test_dashboard_watch_says_when_a_run_to_compare_has_gone(
    kept: RunFolder, timer: Finishing, tmp_path: Path
) -> None:
    other = another_run(tmp_path / "other", turn(0))
    timer.meanwhile = lambda: shutil.rmtree(other)
    make(kept, "--watch", "--compare", str(other))

    assert "Left out, as no run was found there: other." in words(page(kept))
