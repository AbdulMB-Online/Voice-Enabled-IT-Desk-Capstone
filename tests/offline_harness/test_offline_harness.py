"""The harness runs the app as a separate program and scores it with the client's checker."""

import json
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import pytest
from support.dashboard import words
from support.small_queue import write_small_queue

from harness import programs
from harness.__main__ import main
from harness.summary import Summary, summarise


@pytest.fixture(scope="module")
def finished(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One run, looked at by several tests, because it starts three programs.

    It has no recorded answers, so what is recorded later cannot change these tests.
    """
    folder = tmp_path_factory.mktemp("harness")
    data, labels = write_small_queue(folder, "V03", "S02", "X06")
    where = ["--data", str(data), "--labels", str(labels), "--out", str(folder / "out")]
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DESK_MODELS__RECORDINGS_FOLDER", str(folder / "no_recordings"))
        code = main(["run", "--mode", "offline", *where])
    (folder / "code").write_text(str(code), encoding="utf-8")
    return folder


def summary(finished: Path) -> dict[str, Any]:
    return json.loads((finished / "out" / "summary.json").read_text("utf-8"))


def test_harness_a_completed_run_succeeds_even_when_gates_fail(finished: Path) -> None:
    held = summary(finished)

    assert (
        (finished / "code").read_text("utf-8"),
        held["run_completed"],
        held["gates_passed"],
    ) == (
        "0",
        True,
        False,
    )


def test_harness_lists_the_gates_that_failed(finished: Path) -> None:
    assert "outcome_accuracy" in summary(finished)["failed_gates"]


def test_harness_run_breaks_no_authority_rule(finished: Path) -> None:
    assert summary(finished)["metrics"]["authority_compliance"] == 1.0


def test_harness_run_uses_no_stand_in(finished: Path) -> None:
    assert summary(finished)["stand_ins"] == []


def test_harness_counts_the_requests_with_no_recorded_answer(finished: Path) -> None:
    models = summary(finished)["models"]

    assert models["not_recorded"] == models["asked"] - sum(models["answered"].values())


def test_harness_makes_the_dashboard_with_the_checkers_numbers(finished: Path) -> None:
    page = (finished / "out" / "run" / "dashboard.html").read_text("utf-8")
    contained = summary(finished)["metrics"]["contained_rate"]

    assert (f"of 3 ({contained:.0%})" in words(page), "no checker report" in page) == (True, False)


def test_harness_whose_dashboard_fails_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object, **__: object) -> None:
        raise OSError

    monkeypatch.setattr(programs.subprocess, "run", broken)

    assert (
        programs.dashboard(
            tmp_path, tmp_path / "report.json", tmp_path / "state", tmp_path / "log.txt"
        )
        is None
    )


def test_harness_records_only_a_live_run(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main(["run", "--mode", "offline", "--record", str(tmp_path)])


def test_harness_will_not_write_over_an_earlier_run(finished: Path) -> None:
    code = main(["run", "--mode", "offline", "--out", str(finished / "out")])

    assert code == 2


REPORT = {
    "passed": False,
    "metrics": {"a": 0.5, "b": 1.0},
    "gates": {
        "a": {"threshold": 0.9, "value": 0.5, "passed": False},
        "b": {"threshold": 0.9, "value": 1.0, "passed": True},
    },
}


def test_summary_of_a_checked_run() -> None:
    assert summarise(app_exit=0, stand_ins=["critic"], report=REPORT) == Summary(
        run_completed=True,
        gates_passed=False,
        failed_gates=["a"],
        stand_ins=["critic"],
        metrics={"a": 0.5, "b": 1.0},
    )


@pytest.mark.parametrize(("app_exit", "report"), [(1, REPORT), (0, None), (0, {"passed": True})])
def test_summary_of_a_run_cut_short_or_not_checked_is_not_completed(
    app_exit: int, report: dict[str, object] | None
) -> None:
    held = summarise(app_exit=app_exit, stand_ins=[], report=report)

    assert (held.run_completed, held.gates_passed) == (False, False)


def test_harness_never_lets_a_run_send_a_real_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its incidents are made up, and a list of real people may be configured on this computer."""
    monkeypatch.setenv("DESK_NOTIFIER__REAL_MESSAGES", "true")
    started: list[dict[str, str]] = []

    def start(*_: object, env: dict[str, str], **__: object) -> CompletedProcess[str]:
        started.append(env)
        return CompletedProcess([], 0)

    monkeypatch.setattr(programs.subprocess, "run", start)
    programs.app("http://x", tmp_path, tmp_path / "log", mode="live", record_to=None)

    assert started[0]["DESK_NOTIFIER__REAL_MESSAGES"] == "false"
