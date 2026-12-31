"""Creates a run's folder, or opens the folder of a run that was cut short."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from deskagent.adapters.files.atomic import CallFiles, replace_text
from deskagent.adapters.files.checkpoints import FileCheckpoints
from deskagent.adapters.files.journal import FileJournal
from deskagent.adapters.files.outbox import FileOutbox
from deskagent.adapters.files.unconfirmed import FileUnconfirmed
from deskagent.contracts import CallId, RunInfo, SubmissionEntry
from deskagent.observability.persistence_report import RunHistory
from deskagent.ports import (
    Checkpoints,
    Outbox,
    RunFolderError,
    StoreUnavailable,
    UnconfirmedHandoffs,
    WriteJournal,
)

INFO, CALLS, _JOURNAL, _SUBMISSION = "run.json", "calls", "journal", "submissions.json"
_MODELS, HISTORY, TRACES = "models.json", "history.json", "traces.jsonl"
_MISSED = "missed_history.jsonl"  # there while the database misses something
_UNCONFIRMED = "unconfirmed_handoffs.json"  # there once a handoff was not confirmed
_OUTBOX = "incident_emails.json"  # there once an incident was opened
_BANNER = "incident_banner.json"  # there once an incident could not be emailed
_POSSIBLE = "possible_incidents.json"  # there when faults are compared across calls

# A run from before VOI-9. Its results and its journal are whole, so it can still be recovered.
_BEFORE_HISTORIES = RunHistory(
    run_id="",
    storage="memory",
    finished=True,  # not known, and the note covers either case
    complete=False,
    lost={},
    notes=("the run began before the desk kept a history, so its earlier part is missing",),
)


@dataclass(frozen=True)
class RunFolder:
    checkpoints: Checkpoints
    journal: WriteJournal
    unconfirmed: UnconfirmedHandoffs
    outbox: Outbox
    submission: Path

    @property
    def traces(self) -> Path:
        return self.submission.with_name(TRACES)

    @property
    def missed_history(self) -> Path:
        return self.submission.with_name(_MISSED)

    @property
    def banner(self) -> Path:
        return self.submission.with_name(_BANNER)

    @property
    def possible_incidents(self) -> Path:
        return self.submission.with_name(_POSSIBLE)

    def write_history(self, history: RunHistory) -> None:
        """Written at the start too, so a run that was cut short is known to be one."""
        self._write(self.submission.with_name(HISTORY), history.model_dump(mode="json"))

    def write_submission(self, entries: Sequence[SubmissionEntry]) -> Path:
        self._write(self.submission, [entry.model_dump(mode="json") for entry in entries])
        return self.submission

    def write_model_use(self, use: Mapping[str, Any]) -> None:
        """Counts only, from the last time the run was started or recovered."""
        self._write(self.submission.with_name(_MODELS), use)

    @staticmethod
    def _write(path: Path, held: object) -> None:
        try:
            replace_text(path, json.dumps(held, indent=1) + "\n")
        except OSError:
            raise StoreUnavailable from None


def create_run(folder: Path, info: RunInfo) -> RunFolder:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if any(folder.iterdir()):
            raise RunFolderError(
                "the run folder is not empty: use a new one, or --recover to finish that run"
            )
        (folder / CALLS).mkdir()
        (folder / _JOURNAL).mkdir()
        replace_text(folder / INFO, info.model_dump_json(indent=1) + "\n")
    except OSError:
        raise RunFolderError("the run folder cannot be written") from None
    return _open(folder)


def reopen_run(folder: Path, info: RunInfo) -> RunFolder:
    try:
        held = RunInfo.model_validate_json((folder / INFO).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValidationError):
        raise RunFolderError("the run folder holds no run to recover") from None
    if held != info:
        raise RunFolderError(
            "the run to recover used another service, mode or set of agents, so it cannot continue"
        )
    return _open(folder)


def held_history(folder: Path) -> RunHistory:
    """What a run to recover had kept of its history, and the ID its records belong to."""
    if (folder / INFO).exists() and not (folder / HISTORY).exists():
        return _BEFORE_HISTORIES.model_copy(update={"run_id": uuid4().hex})
    try:
        return RunHistory.model_validate_json((folder / HISTORY).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValidationError):
        raise RunFolderError("the run folder holds no run to recover") from None


def submitted_calls(folder: Path) -> tuple[CallId, ...] | None:
    """Every call the run's submission lists, worked or not. None while there is no submission."""
    try:
        held = json.loads((folder / _SUBMISSION).read_text(encoding="utf-8"))
        return tuple(CallId(entry["call_id"]) for entry in held)
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _open(folder: Path) -> RunFolder:
    return RunFolder(
        checkpoints=FileCheckpoints(CallFiles(folder / CALLS)),
        journal=FileJournal(CallFiles(folder / _JOURNAL)),
        unconfirmed=FileUnconfirmed(folder / _UNCONFIRMED),
        outbox=FileOutbox(folder / _OUTBOX),
        submission=folder / _SUBMISSION,
    )
