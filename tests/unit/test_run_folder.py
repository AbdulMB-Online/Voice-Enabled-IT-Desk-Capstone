"""What is on disk after a run, and what a second run may do with it."""

import json
import os
from pathlib import Path

import pytest

from deskagent.adapters.files import create_run, held_history, reopen_run
from deskagent.contracts import CallId, JournalState, RunInfo, WriteKind
from deskagent.domain.call.report import unworked_entry
from deskagent.ports import RunFolderError, StoreUnavailable

CALL = CallId("CALL-1")
INFO = RunInfo(service_url="http://127.0.0.1:8770/", mode="offline", stand_ins=())


async def test_run_folder_reopened_still_holds_the_results(tmp_path: Path) -> None:
    first = create_run(tmp_path / "run", INFO)
    await first.checkpoints.begin(CALL)
    await first.checkpoints.settle(CALL, unworked_entry(CALL))

    held = await reopen_run(tmp_path / "run", INFO).checkpoints.all()

    assert held[0].entry == unworked_entry(CALL)


async def test_run_folder_reopened_still_holds_the_journal(tmp_path: Path) -> None:
    first = create_run(tmp_path / "run", INFO)
    await first.journal.begin(CALL, "note:it-1", WriteKind.NOTE, "IT-1")
    await first.journal.settle(CALL, "note:it-1", JournalState.UNKNOWN)

    entries = await reopen_run(tmp_path / "run", INFO).journal.entries(CALL)

    assert entries[0].state is JournalState.UNKNOWN


def test_run_folder_already_used_is_not_started_again(tmp_path: Path) -> None:
    create_run(tmp_path / "run", INFO)

    with pytest.raises(RunFolderError):
        create_run(tmp_path / "run", INFO)


def test_run_folder_missing_cannot_be_recovered(tmp_path: Path) -> None:
    with pytest.raises(RunFolderError):
        reopen_run(tmp_path / "run", INFO)


@pytest.mark.parametrize("change", [{"service_url": "http://other/"}, {"mode": "live"}])
def test_run_folder_of_a_different_run_cannot_be_recovered(
    tmp_path: Path, change: dict[str, str]
) -> None:
    create_run(tmp_path / "run", INFO)

    with pytest.raises(RunFolderError):
        reopen_run(tmp_path / "run", INFO.model_copy(update=change))


@pytest.mark.parametrize("call_id", ["../../escaped", "..", "a/b", "CALL 1"])
async def test_run_folder_odd_call_ids_stay_inside_the_folder(tmp_path: Path, call_id: str) -> None:
    run = create_run(tmp_path / "run", INFO)

    await run.checkpoints.begin(CallId(call_id))

    assert [path for path in tmp_path.rglob("*") if tmp_path / "run" not in path.parents] == [
        tmp_path / "run"
    ]


async def test_run_folder_two_calls_differing_only_in_case_are_kept_apart(tmp_path: Path) -> None:
    run = create_run(tmp_path / "run", INFO)

    await run.checkpoints.begin(CallId("call-a"))
    await run.checkpoints.begin(CallId("CALL-A"))

    assert len(await reopen_run(tmp_path / "run", INFO).checkpoints.all()) == 2


async def test_run_folder_a_failed_replace_leaves_the_old_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = create_run(tmp_path / "run", INFO)
    await run.checkpoints.begin(CALL)

    def full(*_: object) -> None:
        raise OSError

    monkeypatch.setattr(os, "replace", full)
    with pytest.raises(StoreUnavailable):
        await run.checkpoints.settle(CALL, unworked_entry(CALL))
    monkeypatch.undo()

    assert (await reopen_run(tmp_path / "run", INFO).checkpoints.all())[0].entry is None


async def test_run_folder_a_damaged_file_is_not_read_as_an_empty_one(tmp_path: Path) -> None:
    run = create_run(tmp_path / "run", INFO)
    await run.checkpoints.begin(CALL)
    for path in (tmp_path / "run" / "calls").iterdir():
        path.write_text("{", encoding="utf-8")

    with pytest.raises(StoreUnavailable):
        await reopen_run(tmp_path / "run", INFO).checkpoints.all()


def test_run_folder_submission_is_a_list_of_entries(tmp_path: Path) -> None:
    run = create_run(tmp_path / "run", INFO)

    path = run.write_submission([unworked_entry(CALL)])

    assert [entry["call_id"] for entry in json.loads(path.read_text("utf-8"))] == [CALL]


def test_run_folder_submission_that_cannot_be_written_is_reported(tmp_path: Path) -> None:
    run = create_run(tmp_path / "run", INFO)
    run.submission.mkdir()

    with pytest.raises(StoreUnavailable):
        run.write_submission([unworked_entry(CALL)])


def test_run_folder_that_cannot_be_made_is_refused(tmp_path: Path) -> None:
    (tmp_path / "run").write_text("a file, not a folder", encoding="utf-8")

    with pytest.raises(RunFolderError):
        create_run(tmp_path / "run", INFO)


def test_run_folder_with_no_run_has_no_history_to_go_on_with(tmp_path: Path) -> None:
    with pytest.raises(RunFolderError):
        held_history(tmp_path / "run")


def test_run_folder_with_a_damaged_history_cannot_be_recovered(tmp_path: Path) -> None:
    """Unlike one with no history: the run may have records in a database, under an ID now lost."""
    create_run(tmp_path / "run", INFO)
    (tmp_path / "run" / "history.json").write_text('{"run_id"', "utf-8")

    with pytest.raises(RunFolderError):
        held_history(tmp_path / "run")
