"""Everything the page may show. It has no field for a name, a number, a reference or a note."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date

from deskagent.observability.dashboard import figures
from deskagent.observability.dashboard.config import DashboardConfig
from deskagent.observability.dashboard.records import RunRecords
from deskagent.observability.dashboard.targets import Judged, judge


@dataclass(frozen=True)
class Summary:
    mode: str
    calls: int
    finished: int
    traced: bool  # without traces, nothing below that comes from them is known
    warnings: tuple[str, ...]
    targets: tuple[Judged, ...]
    contained: figures.Share
    outcomes: Mapping[str, int]
    handoffs: Mapping[str, int]
    verification: Mapping[str, int]
    violations: Mapping[str, int] | None
    blocked: Mapping[str, int]
    injections: Mapping[str, int]
    unread: tuple[figures.Unread, ...]
    turn_times: figures.Spread | None
    reply_times: figures.Spread | None
    cost: figures.Cost | None
    prices_checked: date
    models: tuple[figures.RoleUse, ...]
    skipped: Mapping[tuple[str, str], int]
    breakers: Mapping[tuple[str, str], int]
    rows: tuple[figures.CallRow, ...]


def summarise(run: RunRecords, config: DashboardConfig) -> Summary:
    return Summary(
        mode=run.info.mode,
        calls=len(run.calls),
        finished=len(figures.finished(run)),
        traced=bool(run.events),
        warnings=tuple(_warnings(run)),
        targets=judge(run, config),
        contained=figures.contained(run),
        outcomes=figures.outcomes(run),
        handoffs=figures.handoffs(run),
        verification=figures.verification(run),
        violations=figures.violations(run),
        blocked=figures.blocked(run.events),
        injections=figures.injections(run.events),
        unread=figures.unread(run.events),
        turn_times=figures.turn_times(run),
        reply_times=figures.reply_times(run),
        cost=figures.cost(run.events, config.prices),
        prices_checked=config.prices_checked,
        models=figures.models(run),
        skipped=figures.skipped(run),
        breakers=figures.breakers(run),
        rows=figures.rows(run, config.prices),
    )


def _warnings(run: RunRecords) -> Iterator[str]:
    yield from run.problems
    if left_out := figures.not_worked(run):
        yield (
            f"{left_out} {'call' if left_out == 1 else 'calls'} in the checker's report "
            f"{'was' if left_out == 1 else 'were'} not worked in this run. "
            f"{'It counts' if left_out == 1 else 'They count'} as missed."
        )
    if run.history is None:
        return
    if not run.history.finished:
        yield "This run is still going, or was cut short. The numbers cover it so far."
        return
    if not run.history.complete:
        yield "Some of the run's history could not be kept, so these numbers may be too low."
    missing = len(run.calls) - len(figures.finished(run))
    if missing:
        yield f"{missing} {'call has' if missing == 1 else 'calls have'} no result."
