"""One line about each run, to set a run beside others."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from deskagent.observability.dashboard import figures
from deskagent.observability.dashboard.config import DashboardConfig, Measure
from deskagent.observability.dashboard.records import NamedRun, RunRecords
from deskagent.observability.dashboard.targets import Judged, State, judge


@dataclass(frozen=True)
class RunRow:
    """What the page says of one run. A figure is None when the run holds nothing to tell it by."""

    name: str
    this_run: bool
    began: datetime | None  # in UTC, as the traces are
    mode: str
    calls: int
    same_calls: bool  # as the run the page is about. If not, the two are not alike
    right_outcome: float | None
    right_writes: float | None
    first_contact: Judged
    turn_p95: int | None
    cost: figures.Cost | None
    violations: int | None
    gates_passed: bool | None
    met: int
    measured: int


def compare(
    run: RunRecords, others: Sequence[NamedRun], config: DashboardConfig, *, name: str
) -> tuple[RunRow, ...]:
    """The run and the others, in the order they were made."""
    rows = [_row(NamedRun(name, run), run, config, this_run=True)]
    rows += [_row(each, run, config, this_run=False) for each in others]
    return tuple(sorted(rows, key=lambda row: (row.began is not None, row.began or datetime.min)))


def _row(named: NamedRun, page: RunRecords, config: DashboardConfig, *, this_run: bool) -> RunRow:
    # Live calls made apart from a run are no part of it, and the other runs are shown without.
    run = replace(named.run, live_calls=())
    judged = {each.target.measure: each for each in judge(run, config)}
    states = [each.state for each in judged.values()]
    turns = figures.turn_times(run) if run.info.mode != "offline" else None
    violations = judged[Measure.VIOLATIONS].value
    metrics = run.report.metrics if run.report is not None else {}
    return RunRow(
        name=named.name,
        this_run=this_run,
        began=min((event.at for event in run.events), default=None),
        mode=run.info.mode,
        calls=len(run.calls),
        same_calls=_calls(run) == _calls(page),
        right_outcome=metrics.get("outcome_accuracy"),
        right_writes=metrics.get("write_correctness"),
        first_contact=judged[Measure.FIRST_CONTACT_RESOLUTION],
        turn_p95=turns.p95 if turns is not None else None,
        cost=figures.cost(run.events, config.prices),
        violations=None if violations is None else round(violations),
        gates_passed=run.report.passed if run.report is not None else None,
        met=states.count(State.MET),
        measured=len(states) - states.count(State.NOT_MEASURED),
    )


def _calls(run: RunRecords) -> frozenset[object]:
    """Two sets of calls may share their names, so what each call should write counts too."""
    if run.report is None:
        return frozenset((call.call_id, ()) for call in run.calls)
    return frozenset((call.call_id, call.expected_writes) for call in run.report.per_call)
