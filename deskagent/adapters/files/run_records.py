"""Reads a run folder for the dashboard. It changes nothing, and the run may still be going."""

from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from deskagent.adapters.files.run_folder import CALLS, HISTORY, INFO, TRACES
from deskagent.contracts import CallCheckpoint, RunInfo, TraceEvent
from deskagent.observability.dashboard.records import CheckerReport, RunRecords
from deskagent.observability.persistence_report import RunHistory
from deskagent.ports import RunFolderError

ModelT = TypeVar("ModelT", bound=BaseModel)


def read_run(folder: Path, *, checker_report: Path | None = None) -> RunRecords:
    """Raises RunFolderError when the folder holds no run."""
    info = _read(folder / INFO, RunInfo)
    if info is None:
        raise RunFolderError("the run folder holds no run to show")
    problems: list[str] = []
    # First, because a run may end meanwhile. A finished one is then never read without its end.
    history = _history(folder / HISTORY, problems)
    calls = _calls(folder / CALLS, problems)
    events = _events(folder / TRACES, problems)
    report = _report(checker_report, calls, problems) if checker_report else None
    return RunRecords(info, calls, events, history, report, tuple(problems))


def _calls(folder: Path, problems: list[str]) -> tuple[CallCheckpoint, ...]:
    paths = sorted(folder.glob("*.json"))
    read = [held for path in paths if (held := _read(path, CallCheckpoint)) is not None]
    if damaged := len(paths) - len(read):
        problems.append(f"The result of {_count(damaged, 'call')} could not be read.")
    return tuple(read)


def _events(path: Path, problems: list[str]) -> tuple[TraceEvent, ...]:
    try:
        # What follows the last line break is half a line, which the run is still writing.
        lines = path.read_bytes().split(b"\n")[:-1]
    except OSError:
        problems.append(
            "The folder has no traces, so nothing is known of speed, cost, models or what was "
            "stopped. A run with a database adds them when it ends."
        )
        return ()
    events = []
    for line in lines:
        try:
            events.append(TraceEvent.model_validate_json(line))
        except ValidationError:
            continue
    if damaged := len(lines) - len(events):
        problems.append(f"{_count(damaged, 'line')} of the traces could not be read.")
    return tuple(events)


def _history(path: Path, problems: list[str]) -> RunHistory | None:
    history = _read(path, RunHistory)
    if history is None:
        problems.append("It is not known whether this run is finished, or kept all its history.")
    return history


def _report(
    path: Path, calls: tuple[CallCheckpoint, ...], problems: list[str]
) -> CheckerReport | None:
    report = _read(path, CheckerReport)
    if report is None:
        problems.append("The checker's report could not be read.")
        return None
    if {call.call_id for call in calls} - {call.call_id for call in report.per_call}:
        problems.append("The checker's report is about other calls, so it was left out.")
        return None
    return report


def _read(path: Path, shape: type[ModelT]) -> ModelT | None:
    try:
        return shape.model_validate_json(path.read_bytes())
    except (OSError, ValidationError):
        return None


def _count(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"
