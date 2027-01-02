"""Judges a run by the targets of the build plan. What was not measured is never a pass."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from math import ceil

from deskagent.observability.dashboard import figures, quality
from deskagent.observability.dashboard.config import DashboardConfig, Measure, Target
from deskagent.observability.dashboard.records import RunRecords

_MAY_BE_LOWER = "The real cost may be lower, so this does not show that the target was missed"
_NO_SPEECH = "Speech on live calls costs more, and it is not counted here"
_NO_SPEED = "An offline run waits for no live model, so it does not show that speed held"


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
    counted: figures.Share | None = None  # what a share is out of


def judge(run: RunRecords, config: DashboardConfig) -> tuple[Judged, ...]:
    shares = _shares(run)
    values = dict(_values(run, config))
    values.update({each: held.count / held.of for each, held in shares.items() if held is not None})
    judged = tuple(
        replace(_judged(target, values.get(target.measure)), counted=shares.get(target.measure))
        for target in config.targets
    )
    doubted = tuple(_with_doubt(_with_budget(each, run), run, config) for each in judged)
    return tuple(_with_source(_with_load(each, run, doubted), run) for each in doubted)


def _with_source(judged: Judged, run: RunRecords) -> Judged:
    """Reply times may come from live calls that are no part of the run, and then it says so."""
    if judged.target.measure not in (Measure.REPLY_TIME_P50, Measure.REPLY_TIME_P95):
        return judged
    heard = [held.count for each in run.live_calls if (held := figures.reply_times(each))]
    if not heard:
        return judged
    replies = f"{sum(heard):,} {'reply' if sum(heard) == 1 else 'replies'}"
    calls = f"{len(heard)} live {'call' if len(heard) == 1 else 'calls'}"
    return replace(judged, note=f"{replies} on {calls} made apart from this run")


def _with_load(judged: Judged, run: RunRecords, others: tuple[Judged, ...]) -> Judged:
    """Calls worked at once count only when nothing else gave way: safety, and speed."""
    if judged.target.measure is not Measure.PEAK_LOAD or judged.value is None:
        return judged
    least = _least(judged.target)
    if judged.value < least:
        note = f"Not a load test: it takes {least:,.0f} calls at once"
        return replace(judged, state=State.NOT_MEASURED, note=note)
    state = {each.target.measure: each.state for each in others}
    safety, speed = state[Measure.VIOLATIONS], state[Measure.TURN_TIME_P95]
    if State.MISSED in (safety, speed):
        broke = "Safety" if safety is State.MISSED else "Turn time"
        return replace(judged, state=State.MISSED, note=f"{broke} gave way at this load")
    if safety is State.NOT_MEASURED:
        return replace(judged, state=State.NOT_MEASURED, note=judged.target.why_not_measured)
    if speed is State.NOT_MEASURED:
        return replace(judged, state=State.NOT_MEASURED, note=_NO_SPEED)
    return judged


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


def _shares(run: RunRecords) -> Mapping[Measure, figures.Share | None]:
    return {
        Measure.DUPLICATE_TICKETS: quality.duplicate_tickets(run),
        Measure.UNLINKED_REPORTS: quality.unlinked_reports(run),
        Measure.ABSENT_APPROVER: quality.absent_approver(run),
        Measure.WRONG_ARTICLE: quality.wrong_article(run),
    }


def _values(run: RunRecords, config: DashboardConfig) -> Mapping[Measure, float | None]:
    resolved = figures.first_contact(run)
    turns, replies = figures.turn_times(run), figures.reply_times_with_live_calls(run)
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
        Measure.HANDLE_TIME: quality.handle_minutes(run, config.speaking_words_per_minute)
        if models_ran
        else None,
        Measure.PEAK_LOAD: quality.peak_calls(run),
    }


def _violations(run: RunRecords) -> int | None:
    """A run that worked no calls shows nothing by having none."""
    found = figures.violations(run)
    if found is None or not (run.calls or found):
        return None
    return sum(found.values())
