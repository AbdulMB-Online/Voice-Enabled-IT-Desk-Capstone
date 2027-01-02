"""Reading a run folder for the dashboard: what is damaged is said, and the rest is still read."""

import json
from pathlib import Path

import pytest
from support.dashboard import call, turn
from support.service_state import state_file

from deskagent.adapters.files import create_run, run_records, write_traces
from deskagent.contracts import CallCheckpoint, CallId, RunInfo, SubmissionEntry
from deskagent.observability.persistence_report import PersistenceReport
from deskagent.ports import RunFolderError

INFO = RunInfo(service_url="http://127.0.0.1:1/", mode="offline", stand_ins=())
HISTORY = PersistenceReport("memory").history(finished=True)


@pytest.fixture
async def folder(tmp_path: Path) -> Path:
    """A finished run of one call, with one turn."""
    kept = create_run(tmp_path / "run", INFO)
    entry = call().entry
    assert isinstance(entry, SubmissionEntry)
    await kept.checkpoints.begin(CallId("CALL-1"))
    await kept.checkpoints.settle(CallId("CALL-1"), entry)
    await kept.checkpoints.close(CallId("CALL-1"))
    kept.write_history(HISTORY)
    write_traces(kept.traces, [turn(0)])
    return tmp_path / "run"


def checked(folder: Path, *calls: str) -> Path:
    per_call = [{"call_id": name, "checks": {"outcome": True}, "violations": []} for name in calls]
    path = folder.with_name("report.json")
    path.write_text(json.dumps({"unattributed_violations": 0, "per_call": per_call}), "utf-8")
    return path


def test_read_run_gives_everything_the_folder_holds(folder: Path) -> None:
    held = run_records.read_run(folder)

    assert (held.info, held.calls, held.events, held.history, held.problems) == (
        INFO,
        (call(),),
        (turn(0),),
        HISTORY,
        (),
    )


def test_read_run_of_a_folder_with_no_run_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RunFolderError, match="holds no run"):
        run_records.read_run(tmp_path)


def test_read_run_does_not_mind_a_line_that_is_still_being_written(folder: Path) -> None:
    with (folder / "traces.jsonl").open("a", encoding="utf-8") as file:
        file.write('{"call_id": "CA')

    held = run_records.read_run(folder)

    assert (held.events, held.problems) == ((turn(0),), ())


@pytest.mark.parametrize(
    ("damaged", "problem"),
    [
        ("traces.jsonl", "1 line of the traces could not be read"),
        ("history.json", "not known whether this run is finished"),
        ("calls/CALL-2.json", "The result of 1 call could not be read"),
    ],
)
def test_read_run_says_what_was_damaged(folder: Path, damaged: str, problem: str) -> None:
    (folder / damaged).write_text("not JSON\n", encoding="utf-8")

    assert [problem in said for said in run_records.read_run(folder).problems] == [True]


@pytest.mark.parametrize(
    ("missing", "problem"),
    [("traces.jsonl", "no traces"), ("history.json", "not known whether this run is finished")],
)
def test_read_run_says_what_is_missing(folder: Path, missing: str, problem: str) -> None:
    (folder / missing).unlink()

    assert [problem in said for said in run_records.read_run(folder).problems] == [True]


def test_read_run_that_ends_meanwhile_is_not_finished_yet(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otherwise a watch would stop on a page without the run's last results."""
    history = folder / "history.json"
    history.write_text(PersistenceReport("memory").history(finished=False).model_dump_json())
    read_calls = run_records._calls

    def calls_then_the_run_ends(path: Path, problems: list[str]) -> tuple[CallCheckpoint, ...]:
        calls = read_calls(path, problems)
        history.write_text(HISTORY.model_dump_json())
        return calls

    monkeypatch.setattr(run_records, "_calls", calls_then_the_run_ends)
    held = run_records.read_run(folder).history

    assert held is not None and not held.finished


def test_read_run_reads_the_calls_beside_a_damaged_one(folder: Path) -> None:
    (folder / "calls" / "CALL-0.json").write_text("not JSON", encoding="utf-8")

    assert run_records.read_run(folder).calls == (call(),)


def test_read_run_takes_the_checkers_report(folder: Path) -> None:
    report = run_records.read_run(folder, checker_report=checked(folder, "CALL-1")).report

    assert report is not None and report.per_call[0].call_id == "CALL-1"


def test_read_run_leaves_out_a_report_on_other_calls(folder: Path) -> None:
    held = run_records.read_run(folder, checker_report=checked(folder, "CALL-7"))

    assert (held.report, held.problems) == (
        None,
        ("The checker's report is about other calls, so it was left out.",),
    )


def test_read_run_says_when_the_report_cannot_be_read(folder: Path) -> None:
    held = run_records.read_run(folder, checker_report=folder / "none.json")

    assert held.problems == ("The checker's report could not be read.",)


def test_read_run_takes_the_services_records(folder: Path, tmp_path: Path) -> None:
    held = run_records.read_run(folder, service_state=state_file(tmp_path))

    assert held.service is not None and [each.call_id for each in held.service.calls] == ["CALL-1"]


def test_read_run_says_when_the_services_records_cannot_be_read(
    folder: Path, tmp_path: Path
) -> None:
    held = run_records.read_run(folder, service_state=tmp_path / "none")

    assert held.problems == ("The service's records cannot be read, so they were left out.",)


def test_read_run_leaves_out_records_of_another_run(folder: Path, tmp_path: Path) -> None:
    held = run_records.read_run(folder, service_state=state_file(tmp_path, "CALL-2"))

    assert held.service is None
