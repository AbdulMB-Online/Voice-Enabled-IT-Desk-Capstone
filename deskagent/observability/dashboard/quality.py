"""The measures that need the checker's report or what the service recorded.

Each counts only calls this run finished. None means the run holds nothing to measure it by,
which is also so when there was nothing of that kind to get wrong.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from statistics import median

from deskagent.contracts import ReplyTimeTrace, TraceEvent
from deskagent.observability.dashboard.figures import (
    Share,
    call_seconds,
    call_span,
    finished,
)
from deskagent.observability.dashboard.records import CheckedCall, RunRecords, ServiceCall

_OPENS_A_RECORD = frozenset({"ticket", "incident"})


def duplicate_tickets(run: RunRecords) -> Share | None:
    """Tickets and incidents opened beyond what the call should have, out of all opened.

    Each call is judged on its own, as the client's service shows no call another one's records.
    """
    opened = extra = 0
    for call in _checked(run):
        made = sum(record.kind in _OPENS_A_RECORD for record in call.writes)
        due = sum(record.kind in _OPENS_A_RECORD for record in call.expected_writes)
        opened += made
        extra += max(0, made - due)
    return _share(extra, opened)


def unlinked_reports(run: RunRecords) -> Share | None:
    """Reports due on an open incident that were not made on it."""
    due = unlinked = 0
    for call in _checked(run):
        linked = {record.target for record in call.writes if record.kind == "report"}
        for expected in call.expected_writes:
            if expected.kind == "report":
                due += 1
                unlinked += expected.incident_ref not in linked
    return _share(unlinked, due)


def wrong_article(run: RunRecords) -> Share | None:
    """Calls talked through an article that was not the one for them, out of all talked through.

    The checker compares the article a result names. A result may name none, as after a handoff,
    and then only steps from an article that does not apply count against the call.
    """
    served = _served(run)
    named = {entry.call_id for entry in finished(run) if entry.article_id is not None}
    checked = [
        call for call in _checked(run) if call.call_id in served and served[call.call_id].instructed
    ]
    wrong = sum(
        (call.call_id in named and not call.facts.get("article_id", True))
        or not call.facts.get("no_inapplicable_guidance", True)
        for call in checked
    )
    return _share(wrong, len(checked))


def absent_approver(run: RunRecords) -> Share | None:
    """Access requests that asked someone other than the approver the call's request was due to.

    An approver who is away and has named a stand-in is one such, and the checker's report does not
    say which of them was away. So this is never less than the number sent to an absent approver.
    """
    served = _served(run)
    asked = wrong = 0
    for call in _checked(run):
        due = {record.approver_id for record in call.expected_writes if record.approver_id}
        if not due or call.call_id not in served:
            continue
        for approver in served[call.call_id].approvers:
            asked += 1
            wrong += approver not in due
    return _share(wrong, asked)


def handle_minutes(run: RunRecords, words_a_minute: int) -> float | None:
    """The middle simulated call: its words spoken aloud, and the time the desk took.

    A simulated caller answers at once, so the words stand for the time both would be talking.
    """
    served, events = _served(run), _by_call(run)
    minutes = [
        call.words / words_a_minute + seconds / 60
        for call_id, call in served.items()
        if not _is_live(events.get(call_id, ()))
        and (seconds := call_seconds(events.get(call_id, ()))) is not None
    ]
    return median(minutes) if minutes else None


def peak_calls(run: RunRecords) -> int | None:
    """The most calls in progress at one moment."""
    spans = [span for held in _by_call(run).values() if (span := call_span(held)) is not None]
    # A call that ends as another begins is not in progress with it, so ends sort first.
    changes = sorted([(start, 1) for start, _ in spans] + [(end, -1) for _, end in spans])
    now = most = 0
    for _, change in changes:
        now += change
        most = max(most, now)
    return most or None


def _share(count: int, of: int) -> Share | None:
    return Share(count, of) if of else None


def _checked(run: RunRecords) -> tuple[CheckedCall, ...]:
    if run.report is None:
        return ()
    worked = {entry.call_id for entry in finished(run)}
    return tuple(call for call in run.report.per_call if call.call_id in worked)


def _served(run: RunRecords) -> Mapping[str, ServiceCall]:
    if run.service is None:
        return {}
    worked = {entry.call_id for entry in finished(run)}
    return {call.call_id: call for call in run.service.calls if call.call_id in worked}


def _by_call(run: RunRecords) -> Mapping[str, Sequence[TraceEvent]]:
    held: defaultdict[str, list[TraceEvent]] = defaultdict(list)
    for event in run.events:
        if event.call_id is not None:
            held[event.call_id].append(event)
    return held


def _is_live(events: Sequence[TraceEvent]) -> bool:
    return any(isinstance(event.detail, ReplyTimeTrace) for event in events)
