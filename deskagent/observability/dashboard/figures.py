"""Works out what the page shows. Nothing here has a place for a name, a reference or a note."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise
from math import ceil

from deskagent.contracts import (
    HANDOFF_OUTCOMES,
    CallCheckpoint,
    GuardTrace,
    ModelTrace,
    Outcome,
    ReplyKind,
    ReplyTimeTrace,
    RequestTrace,
    ResilienceTrace,
    SubmissionEntry,
    TraceEvent,
    TurnTrace,
    UnreadTrace,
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
_CALL_STARTED = "post:calls/{id}/start"
_INJECTION = "injection"  # noticed, while the turn goes on as data
# Why a model was passed over, when it had answered and its tokens are in the trace.
WITH_TOKENS = frozenset({"did_not_fit", "refused", "safety_blocked"})
TIMED_OUT = "timed_out"  # it was asked, and nobody told us how many tokens it used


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
    """With an unpriced model, the real cost is more than this. With `at_most`, it may be less.

    A request that timed out may have been paid for, but its cost is not known.
    """

    usd: float
    at_most: bool = False
    unpriced: tuple[str, ...] = ()
    timed_out: int = 0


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


@dataclass(frozen=True)
class Unread:
    """One part of one kind of record that the desk could not read, and how often."""

    record: str
    part: str
    records: int  # different ones, as far as their IDs are known
    calls: int


def finished(run: RunRecords) -> tuple[SubmissionEntry, ...]:
    return tuple(call.entry for call in run.calls if call.entry is not None)


def outcomes(run: RunRecords) -> Mapping[str, int]:
    return Counter(entry.outcome.value for entry in finished(run))


def handoffs(run: RunRecords) -> Mapping[str, int]:
    return Counter(entry.next_owner for entry in finished(run) if entry.outcome in HANDOFF_OUTCOMES)


def verification(run: RunRecords) -> Mapping[str, int]:
    return Counter(entry.verification.value for entry in finished(run))


def not_worked(run: RunRecords) -> int:
    """Calls the checker expected and this run never began, as when the service went down."""
    if run.report is None:
        return 0
    begun = {call.call_id for call in run.calls}
    return sum(call.call_id not in begun for call in run.report.per_call)


def contained(run: RunRecords) -> Share:
    return Share(sum(entry.outcome in _CONTAINED for entry in finished(run)), _expected(run))


def _expected(run: RunRecords) -> int:
    """Every call the checker looked at. Without its report, only the finished ones are known."""
    return len(finished(run)) if run.report is None else len(run.report.per_call)


def first_contact(run: RunRecords) -> Share | None:
    """Contained, and with the outcome the checker expected."""
    if run.report is None:
        return None
    right = {call.call_id for call in run.report.per_call if call.checks.outcome}
    count = sum(entry.outcome in _CONTAINED and entry.call_id in right for entry in finished(run))
    return Share(count, _expected(run))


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


def unread(events: Iterable[TraceEvent]) -> tuple[Unread, ...]:
    """What arrived from the service and could not be read, the part met on most calls first."""
    records, calls = defaultdict(set), defaultdict(set)
    for event in events:
        if isinstance(event.detail, UnreadTrace):
            kind = (event.detail.record, event.detail.part.value)
            records[kind].add(event.detail.record_id)
            calls[kind].add(event.call_id)
    found = (Unread(*kind, len(records[kind]), len(calls[kind])) for kind in records)
    return tuple(sorted(found, key=lambda each: (-each.calls, each.record, each.part)))


def spread(times: Iterable[int]) -> Spread | None:
    held = sorted(times)
    if not held:
        return None

    def nearest(percent: int) -> int:
        return held[ceil(percent * len(held) / 100) - 1]

    return Spread(count=len(held), p50=nearest(50), p95=nearest(95))


def turn_times(run: RunRecords) -> Spread | None:
    """How long the desk worked on what the caller said, until its next turn, on simulated calls.

    The caller's first words come with the start of the call, so the first turn counts from there.
    """
    live = {event.call_id for event in run.events if isinstance(event.detail, ReplyTimeTrace)}
    by_call = defaultdict(list)
    for event in run.events:
        spoken = isinstance(event.detail, TurnTrace) or _starts_the_call(event)
        if spoken and event.call_id not in live:
            by_call[event.call_id].append(event)
    return spread(
        _between(earlier, later)
        for spoken in by_call.values()
        for earlier, later in pairwise(sorted(spoken, key=lambda each: each.at))
        if isinstance(later.detail, TurnTrace)  # a start that is sent again is not a turn
    )


def _between(earlier: TraceEvent, later: TraceEvent) -> int:
    gap = round((later.at - earlier.at).total_seconds() * 1000)
    return max(0, gap - (earlier.duration_ms or 0))


def reply_times(run: RunRecords) -> Spread | None:
    """How long callers on live calls waited. Empty when the run has no live calls."""
    details = (event.detail for event in run.events)
    return spread(each.reply_ms for each in details if isinstance(each, ReplyTimeTrace))


def cost(events: Iterable[TraceEvent], prices: Mapping[str, Price]) -> Cost | None:
    """None when no tokens were used, as in a run that replays recorded answers.

    A trace holds the tokens of every model that answered, usable or not, added together. So when
    there was more than one, they are all priced at the dearest, and the cost is a limit.
    """
    asked = _asked(events)
    paid = [each for each in asked if each.input_tokens or each.output_tokens]
    if not paid:
        return None
    usd, at_most, unpriced = 0.0, False, set[str]()
    for each in paid:
        used = _with_tokens(each)
        missing = used - prices.keys()
        if missing:
            unpriced |= missing
            continue
        dearest_input = max(prices[model].input for model in used)
        dearest_output = max(prices[model].output for model in used)
        tokens = each.input_tokens * dearest_input + each.output_tokens * dearest_output
        usd += tokens / 1_000_000
        at_most = at_most or len(used) > 1
    timed_out = sum(skip.reason == TIMED_OUT for each in asked for skip in each.skipped)
    return Cost(usd, at_most, tuple(sorted(unpriced)), timed_out)


def _with_tokens(asked: ModelTrace) -> set[str]:
    """The models whose tokens the trace holds."""
    used = {skip.model for skip in asked.skipped if skip.reason in WITH_TOKENS}
    if asked.model is not None:
        used.add(asked.model)
    return used or {_NO_MODEL}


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
    """From the call's start. The queue is read before that, and then the call waits its turn."""
    began = _began(events)
    if began is None:
        return None
    return (_call_ended(events) - began).total_seconds()


def _call_ended(events: Sequence[TraceEvent]) -> datetime:
    """The last thing done on the call. A model may still be asked about a call that is over,
    which is no part of its time."""
    over = min((_ended(event) for event in events if _ends_the_call(event)), default=None)
    after_it = (ModelTrace, ResilienceTrace)
    return max(
        _ended(event)
        for event in events
        if over is None or event.at <= over or not isinstance(event.detail, after_it)
    )


def _ends_the_call(event: TraceEvent) -> bool:
    """The goodbye, or a turn the caller answered by hanging up."""
    detail = event.detail
    if not isinstance(detail, TurnTrace):
        return False
    return detail.act == "close" or ReplyKind.HANGUP in detail.replies


def _began(events: Sequence[TraceEvent]) -> datetime | None:
    starts = [event.at for event in events if _starts_the_call(event)]
    turns = [event.at for event in events if isinstance(event.detail, TurnTrace)]
    return min(starts or turns, default=None)


def _starts_the_call(event: TraceEvent) -> bool:
    return isinstance(event.detail, RequestTrace) and event.detail.operation == _CALL_STARTED


def _ended(event: TraceEvent) -> datetime:
    """A model's trace is dated when it answered, and every other one when it began."""
    if isinstance(event.detail, ModelTrace):
        return event.at
    return event.at + timedelta(milliseconds=event.duration_ms or 0)
