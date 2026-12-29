"""`deskagent dashboard` on a run folder, as a person would start it."""

from pathlib import Path

import pytest
from support.dashboard import call, turn, words

from deskagent import bootstrap, cli
from deskagent.adapters.files import RunFolder, create_run, write_traces
from deskagent.cli import main
from deskagent.contracts import CallId, RunInfo, SubmissionEntry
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

    def elapsed(self) -> float:
        return 0.0

    async def sleep(self, seconds: float) -> None:
        self.seen.append(page(self._kept))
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
