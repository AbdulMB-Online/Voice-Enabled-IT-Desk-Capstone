"""Loads a run's folder into Phoenix, and labels its calls with the client's checker's results.

An event gets the ID it had if it was sent while the run went on, so a run that was sent then is
only filled in: Phoenix keeps the first copy of a span and takes no second.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from deskagent.adapters.files.run_folder import TRACES, submitted_calls
from deskagent.adapters.files.run_records import read_run
from deskagent.adapters.files.trace_file import placed_events
from deskagent.adapters.phoenix.client import Phoenix
from deskagent.contracts import CallId
from deskagent.observability.persistence_report import RunHistory
from deskagent.observability.phoenix_spans import (
    Label,
    checker_labels,
    project_name,
    run_spans,
)
from deskagent.ports import RunFolderError, StoreUnavailable


@dataclass(frozen=True)
class Loaded:
    project: str
    spans: int  # sent, whether or not Phoenix held them already
    calls: int  # with a span of their own, because they are closed
    open_calls: int  # still to be finished, so without one
    labelled: int | None  # calls given the checker's results. None without its report
    not_labelled: int = 0  # in the report, but without a span to label


class _Lenient(BaseModel):
    """The checker is the client's, so what it adds later is ignored."""

    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)


class _Checked(_Lenient):
    call_id: str
    passed: bool
    checks: dict[str, bool]
    violations: tuple[str, ...]


class _Report(_Lenient):
    per_call: tuple[_Checked, ...]


async def load_run(
    phoenix: Phoenix,
    batch: int,
    folder: Path,
    checker_report: Path | None = None,
    *,
    complete: bool | None = None,
) -> Loaded:
    """Raises RunFolderError before anything is sent, and afterwards what `Phoenix.send` raises.

    It can be run again: what Phoenix holds already is not added twice. `complete` is the word
    of a run that is just ending, whose folder does not say so yet. Without it the folder is read.
    """
    run = read_run(folder)
    if run.history is None or not run.history.run_id:
        raise RunFolderError(
            "the run folder does not say which run it is, so its traces have no IDs to load"
        )
    report = _read_report(checker_report) if checker_report is not None else None
    try:
        placed = list(placed_events(folder / TRACES))
    except StoreUnavailable:
        raise RunFolderError("the run's traces cannot be read") from None
    run_id, project = run.history.run_id, project_name(run.info.mode, run.history.run_id)
    closed = {call.call_id for call in run.calls if call.closed}
    if complete is None:
        complete = _is_complete(folder, run.history, closed)
    spans = run_spans(run_id, placed, closed, complete=complete)
    for start in range(0, len(spans), batch):
        await phoenix.send(project, spans[start : start + batch])
    in_calls = {event.call_id for _, event in placed if event.call_id is not None}
    with_span = in_calls & closed
    labels = _labels(run_id, report.per_call, with_span) if report is not None else None
    if labels:
        await phoenix.label([label for of_call in labels for label in of_call])
    return Loaded(
        project=project,
        spans=len(spans),
        calls=len(with_span),
        open_calls=len(in_calls - closed),
        labelled=None if labels is None else len(labels),
        not_labelled=0 if report is None or labels is None else len(report.per_call) - len(labels),
    )


def _is_complete(folder: Path, history: RunHistory, closed: set[CallId]) -> bool:
    """Whether a recovery could still add to the run: it ended, and no call is left to finish."""
    submitted = submitted_calls(folder)
    return history.finished and submitted is not None and set(submitted) <= closed


def _read_report(path: Path) -> _Report:
    try:
        return _Report.model_validate_json(path.read_bytes())
    except (OSError, ValidationError):
        raise RunFolderError("the checker's report could not be read") from None


def _labels(run_id: str, checked: Sequence[_Checked], with_span: set[CallId]) -> list[list[Label]]:
    """For the calls that have a span of their own. Phoenix would drop a label for any other."""
    return [
        checker_labels(
            run_id,
            CallId(call.call_id),
            passed=call.passed,
            checks=call.checks,
            violations=call.violations,
        )
        for call in checked
        if call.call_id in with_span
    ]
