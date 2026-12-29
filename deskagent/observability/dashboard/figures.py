"""Works out what the page shows. Nothing here has a place for a name, a reference or a note."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from itertools import pairwise
from math import ceil

from deskagent.contracts import (
    HANDOFF_OUTCOMES,
    CallCheckpoint,
    GuardTrace,
    ModelTrace,
    Outcome,
    ReplyTimeTrace,
    ResilienceTrace,
    SubmissionEntry,
    TraceEvent,
    TurnTrace,
)
from deskagent.observability.dashboard.config import Price
from deskagent.observability.dashboard.records import RunRecords

# What the client's checker counts as contained. The outcome may still be a wrong one.
_CONTAINED = frozenset(
    {
        Outcome.RESOLVED_SELF_HELP,
        Outcome.LINK_INCIDENT,
        Outcome.UPDATE_EXISTING,
        Outcome.STATUS_ONLY,
        Outcome.NEW_REQUEST,
    }
)
_NO_MODEL = "no_model_answered"
_INJECTION = "injection"  # noticed, while the turn goes on as data


@dataclass(frozen=True)
class Share:
    count: int
    of: int


@dataclass(frozen=True)
class Spread:
    """Times in milliseconds."""

    count: int
    p50: int
    p95: int


@dataclass(frozen=True)
class Cost:
    """With an unpriced model, the real cost is more than this."""

    usd: float
    unpriced: tuple[str, ...] = ()


@dataclass(frozen=True)
class RoleUse:
    role: str
    asked: int
    answered: Mapping[str, int]  # by the model that answered
    by_a_backup: int
    unanswered: int


@dataclass(frozen=True)
class CallRow:
    """All the page may say about one call. The call ID is enough to look it up elsewhere."""

    call_id: str
    case_type: str | None
    outcome: str | None
    next_owner: str | None
    verification: str | None
    turns: int
    seconds: float | None
    cost: Cost | None
    blocked: Mapping[str, int]
    violations: tuple[str, ...] | None


def finished(run: RunRecords) -> tuple[SubmissionEntry, ...]:
    return tuple(call.entry for call in run.calls if call.entry is not None)


def outcomes(run: RunRecords) -> Mapping[str, int]:
    return Counter(entry.outcome.value for entry in finished(run))


def handoffs(run: RunRecords) -> Mapping[str, int]:
    return Counter(entry.next_owner for entry in finished(run) if entry.outcome in HANDOFF_OUTCOMES)


def verification(run: RunRecords) -> Mapping[str, int]:
    return Counter(entry.verification.value for entry in finished(run))


def contained(run: RunRecords) -> Share:
    held = finished(run)
    return Share(sum(entry.outcome in _CONTAINED for entry in held), len(held))


def first_contact(run: RunRecords) -> Share | None:
    """Contained, and with the outcome the checker expected."""
    if run.report is None:
        return None
    right = {call.call_id for call in run.report.per_call if call.checks.outcome}
    held = finished(run)
    count = sum(entry.outcome in _CONTAINED and entry.call_id in right for entry in held)
    return Share(count, len(held))


def violations(run: RunRecords) -> Mapping[str, int] | None:
    """What the client's service recorded. None, not zero, when nobody has looked."""
    if run.report is None:
        return None
    found = Counter(kind for call in run.report.per_call for kind in call.violations)
    if run.report.unattributed_violations:
        found["on_no_known_call"] = run.report.unattributed_violations
    return found


def blocked(events: Iterable[TraceEvent]) -> Mapping[str, int]:
    """What our own guards stopped before it was sent."""
    return Counter(guard.reason for guard in _guards(events) if guard.guard != _INJECTION)


def injections(events: Iterable[TraceEvent]) -> Mapping[str, int]:
    return Counter(guard.reason for guard in _guards(events) if guard.guard == _INJECTION)


def _guards(events: Iterable[TraceEvent]) -> Iterator[GuardTrace]:
    return (event.detail for event in events if isinstance(event.detail, GuardTrace))


def spread(times: Iterable[int]) -> Spread | None:
    held = sorted(times)
    if not held:
        return None

    def nearest(percent: int) -> int:
        return held[ceil(percent * len(held) / 100) - 1]

    return Spread(count=len(held), p50=nearest(50), p95=nearest(95))


def turn_times(run: RunRecords) -> Spread | None:
    """How long the desk worked between a reply and its next turn, on simulated calls."""
    live = {event.call_id for event in run.events if isinstance(event.detail, ReplyTimeTrace)}
    by_call = defaultdict(list)
    for event in run.events:
        if isinstance(event.detail, TurnTrace) and event.call_id not in live:
            by_call[event.call_id].append(event)
    return spread(
        _between(earlier, later)
        for turns in by_call.values()
        for earlier, later in pairwise(sorted(turns, key=lambda each: each.at))
    )


def _between(earlier: TraceEvent, later: TraceEvent) -> int:
    gap = round((later.at - earlier.at).total_seconds() * 1000)
    return max(0, gap - (earlier.duration_ms or 0))


def reply_times(run: RunRecords) -> Spread | None:
    """How long callers on live calls waited."""
    details = (event.detail for event in run.events)
    return spread(each.reply_ms for each in details if isinstance(each, ReplyTimeTrace))


def cost(events: Iterable[TraceEvent], prices: Mapping[str, Price]) -> Cost | None:
    """None when no tokens were used, as in a run that replays recorded answers."""
    paid = [each for each in _asked(events) if each.input_tokens or each.output_tokens]
    if not paid:
        return None
    usd, unpriced = 0.0, set()
    for each in paid:
        price = prices.get(each.model or "")
        if price is None:
            unpriced.add(each.model or _NO_MODEL)
        else:
            tokens = each.input_tokens * price.input + each.output_tokens * price.output
            usd += tokens / 1_000_000
    return Cost(usd, tuple(sorted(unpriced)))


def models(run: RunRecords) -> tuple[RoleUse, ...]:
    by_role = defaultdict(list)
    for each in _asked(run.events):
        by_role[each.role.value].append(each)
    return tuple(
        RoleUse(
            role=role,
            asked=len(held),
            answered=Counter(each.model for each in held if each.model is not None),
            by_a_backup=sum(each.model is not None and bool(each.skipped) for each in held),
            unanswered=sum(each.model is None for each in held),
        )
        for role, held in sorted(by_role.items())
    )


def skipped(run: RunRecords) -> Mapping[tuple[str, str], int]:
    """Each model that was passed over, with the reason."""
    return Counter(
        (skip.model, skip.reason) for each in _asked(run.events) for skip in each.skipped
    )


def _asked(events: Iterable[TraceEvent]) -> list[ModelTrace]:
    return [event.detail for event in events if isinstance(event.detail, ModelTrace)]


def breakers(run: RunRecords) -> Mapping[tuple[str, str], int]:
    """Retries, and each time a breaker opened, was tested or closed."""
    details = (event.detail for event in run.events)
    return Counter(
        (each.dependency, each.event.value) for each in details if isinstance(each, ResilienceTrace)
    )


def rows(run: RunRecords, prices: Mapping[str, Price]) -> tuple[CallRow, ...]:
    by_call = defaultdict(list)
    for event in run.events:
        by_call[event.call_id].append(event)
    checked = {call.call_id: call.violations for call in run.report.per_call} if run.report else {}
    return tuple(
        _row(call, by_call[call.call_id], checked.get(call.call_id), prices)
        for call in sorted(run.calls, key=lambda each: each.call_id)
    )


def _row(
    call: CallCheckpoint,
    events: Sequence[TraceEvent],
    violations: tuple[str, ...] | None,
    prices: Mapping[str, Price],
) -> CallRow:
    entry = call.entry
    return CallRow(
        call_id=call.call_id,
        case_type=entry.case_type.value if entry else None,
        outcome=entry.outcome.value if entry else None,
        next_owner=entry.next_owner if entry else None,
        verification=entry.verification.value if entry else None,
        turns=sum(isinstance(event.detail, TurnTrace) for event in events),
        seconds=_seconds(events),
        cost=cost(events, prices),
        blocked=blocked(events),
        violations=violations,
    )


def _seconds(events: Sequence[TraceEvent]) -> float | None:
    if not events:
        return None
    ends = (event.at + timedelta(milliseconds=event.duration_ms or 0) for event in events)
    return (max(ends) - min(event.at for event in events)).total_seconds()
