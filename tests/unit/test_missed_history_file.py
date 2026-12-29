"""What the database missed waits in the run folder, whole, until it can be added (VOI-11)."""

import os
import stat
from datetime import datetime
from pathlib import Path
from uuid import UUID

import pytest
from support.gateway import STARTED

from deskagent.adapters.files import MissedHistoryFile
from deskagent.contracts import (
    Agent,
    ArticleId,
    AttemptResult,
    CallId,
    CallRecord,
    CaseSignature,
    CaseType,
    IncidentSignal,
    InstructStep,
    ModelRole,
    ModelTrace,
    Outcome,
    ResolutionStep,
    ServiceId,
    SiteId,
    StepKind,
    StepResult,
    TraceEvent,
)
from deskagent.ports import (
    MissedCall,
    MissedEntry,
    MissedSignal,
    MissedStep,
    MissedTrace,
    StoreUnavailable,
)

CALL = CallId("CALL-1")
STEP = MissedStep(
    call_id=CALL,
    step=ResolutionStep(
        seq=7,
        at=datetime(2026, 9, 3, 13, 4, 5, 678901),
        actor=Agent.CONVERSATION,
        detail=InstructStep(
            kind=StepKind.INSTRUCT,
            article_id=ArticleId("KB-1"),
            step=2,
            test=AttemptResult.STILL_FAILING,
        ),
        evidence_ids=("KB-1",),
        result=StepResult.OK,
    ),
)
RECORD = MissedCall(
    record=CallRecord(
        call_id=CALL,
        started_at=datetime(2026, 9, 3, 13, 4),
        references=("IT-1001",),
        signature=CaseSignature(
            case_type=CaseType.INCIDENT, outcome=Outcome.OPEN_INCIDENT, resolved=False
        ),
    )
)
TRACE = MissedTrace(
    event_id=UUID(int=5),
    event=TraceEvent(
        call_id=CALL,
        client=Agent.TRIAGE,
        at=STARTED,
        duration_ms=1234,
        detail=ModelTrace(
            role=ModelRole.TRIAGE,
            prompt="symptom",
            prompt_version="1",
            prompt_hash="abc",
            input_tokens=12,
        ),
    ),
)
SIGNAL = MissedSignal(
    signal=IncidentSignal(
        call_id=CALL,
        started_at=datetime(2026, 9, 3, 13, 4),
        service_id=ServiceId("SVC-1"),
        site_id=SiteId("SITE-1"),
        symptom_code="save_failure",
        affected_count=1,
    )
)
ALL = (STEP, RECORD, TRACE, SIGNAL)


def started(folder: Path) -> MissedHistoryFile:
    file = MissedHistoryFile()
    file.start(folder / "missed.jsonl")
    return file


@pytest.mark.parametrize("entry", ALL, ids=lambda entry: entry.kind)
def test_missed_history_gives_back_exactly_what_was_saved(
    tmp_path: Path, entry: MissedEntry
) -> None:
    started(tmp_path).save(entry)

    assert started(tmp_path).entries() == ((entry,), 0)


def test_missed_history_keeps_the_order_things_were_missed_in(tmp_path: Path) -> None:
    file = started(tmp_path)

    assert ([file.save(entry) for entry in ALL], file.entries()) == ([True] * 4, (ALL, 0))


def test_missed_history_leaves_no_file_when_nothing_was_missed(tmp_path: Path) -> None:
    started(tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_missed_history_from_before_there_was_a_folder_is_written_once_there_is(
    tmp_path: Path,
) -> None:
    file = MissedHistoryFile()
    kept = file.save(TRACE)
    file.start(tmp_path / "missed.jsonl")

    assert (kept, file.entries()) == (True, ((TRACE,), 0))


def test_missed_history_that_cannot_be_written_says_so(tmp_path: Path) -> None:
    file = MissedHistoryFile()
    file.start(tmp_path / "missing" / "missed.jsonl")

    assert file.save(STEP) is False


def test_missed_history_from_before_the_folder_that_cannot_be_written_stops_the_run(
    tmp_path: Path,
) -> None:
    file = MissedHistoryFile()
    file.save(STEP)

    with pytest.raises(StoreUnavailable):
        file.start(tmp_path / "missing" / "missed.jsonl")


def test_missed_history_goes_on_after_a_line_a_crash_cut_short(tmp_path: Path) -> None:
    started(tmp_path).save(STEP)
    with (tmp_path / "missed.jsonl").open("a", encoding="utf-8") as file:
        file.write('{"kind":"call_re')

    again = started(tmp_path)
    again.save(TRACE)

    assert again.entries() == ((STEP, TRACE), 0)


def test_missed_history_a_write_that_stopped_halfway_does_not_spoil_the_next(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = started(tmp_path)
    file.save(STEP)

    real_open = Path.open
    calls = iter([True])

    def once(path: Path, *args: object, **kwargs: object) -> object:
        if next(calls, False):
            with real_open(path, "ab") as real:
                real.write(b'{"kind":"tra')
            raise OSError("no space left on device")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", once)
    lost = file.save(RECORD)
    file.save(TRACE)

    assert (lost, file.entries()) == (False, ((STEP, TRACE), 0))


def test_missed_history_counts_a_line_it_cannot_read(tmp_path: Path) -> None:
    file = started(tmp_path)
    file.save(STEP)
    with (tmp_path / "missed.jsonl").open("a", encoding="utf-8") as damaged:
        damaged.write('{"kind":"other"}\n')

    assert file.entries() == ((STEP,), 1)


class Synced:
    """What had reached the disk each time the system was asked to write it out."""

    path: Path

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.files: dict[int, bytes] = {}
        self.folders: set[int] = set()
        monkeypatch.setattr(os, "fsync", self.fsync)

    def fsync(self, descriptor: int) -> None:
        found = os.fstat(descriptor)
        if stat.S_ISDIR(found.st_mode):
            self.folders.add(found.st_ino)
        else:
            self.files[found.st_ino] = self.path.read_bytes()


@pytest.mark.parametrize("entries", [1, 2])
def test_missed_history_saved_is_on_the_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entries: int
) -> None:
    """history.json is, so without this a power cut could leave it with nothing to add."""
    synced = Synced(monkeypatch)
    synced.path = tmp_path / "missed.jsonl"
    file = started(tmp_path)

    for entry in ALL[:entries]:
        file.save(entry)

    assert synced.files == {synced.path.stat().st_ino: synced.path.read_bytes()}


@pytest.mark.parametrize("cleared_before", [False, True])
def test_missed_history_a_new_file_s_name_is_on_the_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cleared_before: bool
) -> None:
    file = started(tmp_path)
    if cleared_before:
        file.save(STEP)
        file.clear()
    synced = Synced(monkeypatch)
    synced.path = tmp_path / "missed.jsonl"

    file.save(TRACE)

    assert synced.folders == {tmp_path.stat().st_ino}


def test_missed_history_that_may_not_reach_the_disk_is_not_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails(_: int) -> None:
        raise OSError("input/output error")

    monkeypatch.setattr(os, "fsync", fails)

    assert started(tmp_path).save(STEP) is False


def test_missed_history_cleared_leaves_no_file(tmp_path: Path) -> None:
    file = started(tmp_path)
    file.save(STEP)

    file.clear()

    assert (file.entries(), list(tmp_path.iterdir())) == (((), 0), [])
