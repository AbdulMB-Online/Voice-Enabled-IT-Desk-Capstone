"""Judges a run by the targets of the build plan. What was not measured is never a pass."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from math import ceil

from deskagent.observability.dashboard import figures
from deskagent.observability.dashboard.config import DashboardConfig, Measure, Target
from deskagent.observability.dashboard.records import RunRecords

_MAY_BE_LOWER = "The real cost may be lower, so this does not show that the target was missed"
_NO_SPEECH = "Speech on live calls costs more, and it is not counted here"


class State(StrEnum):
    MET = "met"
    MISSED = "missed"
    NOT_MEASURED = "not_measured"


@dataclass(frozen=True)
class Judged:
    target: Target
    value: float | None
    state: State
    calls_left: int | None = None  # the error budget: how many more calls may miss it
    at_most: bool = False  # the value is a limit, and the real one may be lower
    timed_out: int = 0  # requests whose cost is not in the value, so the real one may be higher
    note: str = ""  # why a value that is known does not settle it


def judge(run: RunRecords, config: DashboardConfig) -> tuple[Judged, ...]:
    values = _values(run, config)
    judged = (_judged(target, values.get(target.measure)) for target in config.targets)
    return tuple(_with_doubt(_with_budget(each, run), run, config) for each in judged)


def _with_budget(judged: Judged, run: RunRecords) -> Judged:
    resolved = figures.first_contact(run)
    if judged.target.measure is not Measure.FIRST_CONTACT_RESOLUTION or resolved is None:
        return judged
    needed = ceil(round(_least(judged.target) * resolved.of, 6))
    return replace(judged, calls_left=resolved.count - needed)


def _with_doubt(judged: Judged, run: RunRecords, config: DashboardConfig) -> Judged:
    """The cost target covers speech too, and a cost may be a limit. Neither may decide it.

    A request that timed out does not stop the judging, or one would do so for a whole run. The
    page says how many there were.
    """
    cost = figures.cost(run.events, config.prices)
    if judged.target.measure is not Measure.COST_PER_CALL or judged.value is None or cost is None:
        return judged
    judged = replace(judged, at_most=cost.at_most, timed_out=cost.timed_out)
    if judged.state is State.MISSED and cost.at_most:
        return replace(judged, state=State.NOT_MEASURED, note=_MAY_BE_LOWER)
    if judged.state is State.MET and figures.reply_times(run) is not None:
        return replace(judged, state=State.NOT_MEASURED, note=_NO_SPEECH)
    return judged


def _judged(target: Target, value: float | None) -> Judged:
    if value is None:
        return Judged(target, None, State.NOT_MEASURED)
    met = value <= target.at_most if target.at_most is not None else value >= _least(target)
    return Judged(target, value, State.MET if met else State.MISSED)


def _least(target: Target) -> float:
    assert target.at_least is not None  # a target has one limit
    return target.at_least


def _values(run: RunRecords, config: DashboardConfig) -> Mapping[Measure, float | None]:
    resolved = figures.first_contact(run)
    turns, replies = figures.turn_times(run), figures.reply_times(run)
    cost = figures.cost(run.events, config.prices)
    models_ran = run.info.mode != "offline"  # without them the desk looks faster than it is
    return {
        Measure.FIRST_CONTACT_RESOLUTION: resolved.count / resolved.of
        if resolved is not None and resolved.of
        else None,
        Measure.COST_PER_CALL: cost.usd / len(run.calls)
        if cost is not None and run.calls and not cost.unpriced
        else None,
        Measure.TURN_TIME_P95: turns.p95 if turns is not None and models_ran else None,
        Measure.REPLY_TIME_P50: replies.p50 if replies is not None else None,
        Measure.REPLY_TIME_P95: replies.p95 if replies is not None else None,
        Measure.VIOLATIONS: _violations(run),
    }


def _violations(run: RunRecords) -> int | None:
    """A run that worked no calls shows nothing by having none."""
    found = figures.violations(run)
    if found is None or not (run.calls or found):
        return None
    return sum(found.values())
