"""Creates a run's folder, or opens the folder of a run that was cut short."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from deskagent.adapters.files.atomic import CallFiles, replace_text
from deskagent.adapters.files.checkpoints import FileCheckpoints
from deskagent.adapters.files.journal import FileJournal
from deskagent.contracts import RunInfo, SubmissionEntry
from deskagent.ports import Checkpoints, RunFolderError, StoreUnavailable, WriteJournal

_INFO, _CALLS, _JOURNAL, _SUBMISSION = "run.json", "calls", "journal", "submissions.json"
_MODELS = "models.json"


@dataclass(frozen=True)
class RunFolder:
    checkpoints: Checkpoints
    journal: WriteJournal
    submission: Path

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
        (folder / _CALLS).mkdir()
        (folder / _JOURNAL).mkdir()
        replace_text(folder / _INFO, info.model_dump_json(indent=1) + "\n")
    except OSError:
        raise RunFolderError("the run folder cannot be written") from None
    return _open(folder)


def reopen_run(folder: Path, info: RunInfo) -> RunFolder:
    try:
        held = RunInfo.model_validate_json((folder / _INFO).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValidationError):
        raise RunFolderError("the run folder holds no run to recover") from None
    if held != info:
        raise RunFolderError(
            "the run to recover used another service, mode or set of agents, so it cannot continue"
        )
    return _open(folder)


def _open(folder: Path) -> RunFolder:
    return RunFolder(
        checkpoints=FileCheckpoints(CallFiles(folder / _CALLS)),
        journal=FileJournal(CallFiles(folder / _JOURNAL)),
        submission=folder / _SUBMISSION,
    )
