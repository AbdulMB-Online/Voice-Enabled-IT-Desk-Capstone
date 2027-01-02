"""Turns a summary into one HTML page. It needs no network, no script and no other file."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from html import escape
from itertools import pairwise, zip_longest
from typing import TypeVar

from deskagent.observability.dashboard import charts
from deskagent.observability.dashboard.comparison import RunRow
from deskagent.observability.dashboard.config import Measure, Target
from deskagent.observability.dashboard.figures import CallRow, Cost, RoleUse
from deskagent.observability.dashboard.style import STYLE
from deskagent.observability.dashboard.summary import Summary
from deskagent.observability.dashboard.targets import Judged, State

KeyT = TypeVar("KeyT")
# A mark and a word as well as a colour, so the colour is never needed.
_MARKS = {State.MET: "✓", State.MISSED: "✕", State.NOT_MEASURED: "–"}  # noqa: RUF001
_DASH = _MARKS[State.NOT_MEASURED]
_NOT_MEASURED = "<p>Not measured.</p>"


@dataclass(frozen=True)
class Tile:
    """One figure at the top of the page."""

    label: str
    value: str
    detail: str
    state: State | None = None  # drawn as a mark before the figure
    doubt: str = ""  # the words before a figure that is not exact, such as "At most"


_FROM_TRACES = (
    "Stopped by our guards",
    "Attempts to give the desk orders",
    "What the run cost",
    "Models passed over",
    "Retries and breakers",
    "Speed",
    "Models",
)
_NO_TRACES = "<p>Not measured: this run has no traces.</p>"


def render(summary: Summary, *, reload_seconds: int | None = None) -> str:
    from_traces = (
        (
            _counts("Stopped by our guards", summary.blocked),
            _counts("Attempts to give the desk orders", summary.injections),
            _cost(summary),
            _pairs("Models passed over", ("Model", "Why"), summary.skipped),
            _pairs("Retries and breakers", ("System", "What happened"), summary.breakers),
            _speed(summary),
            _models(summary.models),
        )
        if summary.traced
        else tuple(_section(title, _NO_TRACES) for title in _FROM_TRACES)
    )
    sections = (
        _where(summary),
        _targets(summary.targets),
        _compared(summary.compared),
        _counts("How calls ended", summary.outcomes),
        _counts("Who took over", summary.handoffs, named=False),
        _counts("Checking who the caller is", summary.verification),
        _violations(summary.violations),
        *from_traces,
        _took(summary.rows),
        _costs(summary.rows),
        _rows(summary.rows),
    )
    reload = f'<meta http-equiv="refresh" content="{reload_seconds}">' if reload_seconds else ""
    return _PAGE.format(
        reload=reload,
        style=STYLE,
        body=f"{_intro(summary)}{_tiles(summary)}<main>{''.join(sections)}</main>",
    )


def _intro(summary: Summary) -> str:
    warnings = "".join(f'<p class="warning">{escape(each)}</p>' for each in summary.warnings)
    return (
        f"<header><h1>Desk dashboard</h1><p>{_calls(summary.calls)}, {summary.finished} "
        f"finished. Mode: {escape(summary.mode)}.</p></header>{warnings}"
    )


def _tiles(summary: Summary) -> str:
    """The figures to read first. Each is also in its own section below."""
    tiles = (
        Tile("Calls finished", f"{summary.finished:,}", f"of {summary.calls:,}"),
        _targets_met(summary.targets),
        _violations_found(summary.targets),
        _cost_a_call(summary),
        _turn_time(summary),
        _stopped(summary),
    )
    return f'<div class="tiles">{"".join(map(_tile, tiles))}</div>'


def _tile(tile: Tile) -> str:
    state = tile.state
    mark = f'<span class="mark {state.value}">{_MARKS[state]}</span> ' if state else ""
    doubt = f"<small>{escape(tile.doubt)}</small> " if tile.doubt else ""
    return (
        f'<div class="tile"><p class="label">{escape(tile.label)}</p>'
        f'<p class="value">{mark}{doubt}{escape(tile.value)}</p>'
        f'<p class="detail">{escape(tile.detail)}</p></div>'
    )


def _targets_met(judged: Sequence[Judged]) -> Tile:
    met = sum(each.state is State.MET for each in judged)
    measured = met + sum(each.state is State.MISSED for each in judged)
    if not measured:
        return Tile("Targets met", _DASH, f"None of {len(judged)} measured")
    left = len(judged) - measured
    return Tile("Targets met", f"{met} of {measured}", f"{left} not measured")


def _violations_found(judged: Sequence[Judged]) -> Tile:
    """Read from the target, so a run that worked no calls is never shown as a clean one."""
    name = "Checker violations"
    found = next(each for each in judged if each.target.measure is Measure.VIOLATIONS)
    if found.value is None:
        return Tile(name, _DASH, _note(found))
    amount = _amount(found.value, found.target)
    if found.state is State.MET:
        return Tile(name, amount, "None found", State.MET)
    return Tile(name, amount, "Found by the client's checker", State.MISSED)


def _cost_a_call(summary: Summary) -> Tile:
    name, cost = "Model cost a call", summary.cost
    if cost is None or not summary.calls:
        return Tile(name, _DASH, "Not measured")
    doubt, _, amount = _cost_of(replace(cost, usd=cost.usd / summary.calls)).rpartition(" ")
    return Tile(name, amount, f"{_cost_of(cost)} in all", doubt=doubt)


def _turn_time(summary: Summary) -> Tile:
    """An offline run waits for no live model, so its turns say nothing about speed."""
    turns = None if summary.mode == "offline" else summary.turn_times
    if turns is not None:
        return Tile("Turn time", _ms(turns.p95), f"95th percentile, median {_ms(turns.p50)}")
    waits = summary.reply_times
    if waits is not None:
        return Tile("Caller's wait", _ms(waits.p95), f"95th percentile, median {_ms(waits.p50)}")
    return Tile("Turn time", _DASH, "Not measured")


def _stopped(summary: Summary) -> Tile:
    name = "Stopped by guards"
    if not summary.traced:
        return Tile(name, _DASH, "Not measured")
    orders = sum(summary.injections.values())
    noticed = f"{orders} {'attempt' if orders == 1 else 'attempts'} to give orders"
    return Tile(name, f"{sum(summary.blocked.values()):,}", noticed)


def _where(summary: Summary) -> str:
    """Every call the page knows of, by where it went. The colours go with the names."""
    title, contained = "Where the calls went", summary.contained
    share = f" ({contained.count / contained.of:.0%})" if contained.of else ""
    note = (
        f'<p class="quiet">Contained: {contained.count} of {contained.of}{share}. Handoffs do '
        "not count, and neither does a new incident or a ticket for a specialist group. The "
        "outcome of a contained call may still be wrong.</p>"
    )
    if not contained.of:
        return _section(title, note, size="wide")
    handed = sum(summary.handoffs.values())
    elsewhere = max(0, summary.finished - contained.count - handed)
    parts = [
        charts.Part("Contained", contained.count, "one"),
        charts.Part("Handed off", handed, "two"),
        charts.Part("New incident or specialist ticket", elsewhere, "three"),
    ]
    if contained.of > summary.finished:
        parts.append(charts.Part("No result", contained.of - summary.finished, "rest"))
    lead = (
        f'<p class="hero"><b>{contained.count / contained.of:.0%}</b> '
        f"of {_calls(contained.of)} contained</p>"
    )
    drawn = charts.split(parts, tall=True) + charts.legend(parts, counts=True)
    return _section(title, lead + drawn + note, size="wide")


def _targets(judged: Sequence[Judged]) -> str:
    heads = ("Target", "Today", "Goal", "This run", "Result", "Note")
    rows = "".join(
        f'<tr><th scope="row">{escape(each.target.name)}</th>'
        f"<td>{escape(each.target.baseline)}</td><td>{escape(_goal(each.target))}</td>"
        f"<td>{escape(_measured(each))}{_meter(each)}</td>"
        f'<td><span class="state {each.state.value}">{_result(each.state)}</span></td>'
        f"<td>{escape(_note(each))}</td></tr>"
        for each in judged
    )
    top = "".join(f'<th scope="col">{head}</th>' for head in heads)
    table = f"<table><thead><tr>{top}</tr></thead><tbody>{rows}</tbody></table>"
    return _section("Targets", f'<div class="scroll">{table}</div>', size="wide")


def _compared(runs: Sequence[RunRow]) -> str:
    """One row for each run, the oldest first. Without another run there is nothing to compare."""
    if not runs:
        return ""
    heads = ("Run", "Made", "Mode", "Calls", "Right outcome", "Right ticket changes")
    more = ("Turn time, 95th percentile", "Model cost", "Violations", "Targets met", "Gates")
    table = _table((*heads, *more, "First-contact resolution"), map(_run, runs), map(_first, runs))
    note = (
        '<p class="quiet">Runs of other calls are not alike, so compare only those of the same '
        "ones. Targets met leaves out live calls that were made apart from a run.</p>"
    )
    return _section("Runs compared", table + note, size="wide")


def _run(row: RunRow) -> tuple[str, ...]:
    began = row.began
    return (
        f"{row.name} (this run)" if row.this_run else row.name,
        f"{began.day} {began:%b %Y, %H:%M} UTC" if began is not None else _DASH,
        _in_words(row.mode),
        f"{row.calls:,}{'' if row.same_calls else ', not the same calls'}",
        _share(row.right_outcome),
        _share(row.right_writes),
        _DASH if row.turn_p95 is None else _ms(row.turn_p95),
        _cost_of(row.cost) or _DASH,
        _DASH if row.violations is None else f"{row.violations:,}",
        f"{row.met} of {row.measured}",
        {True: "Passed", False: "Failed", None: _DASH}[row.gates_passed],
    )


def _share(value: float | None) -> str:
    return _DASH if value is None else f"{value:.1%}"


def _first(row: RunRow) -> str:
    """Drawn against the goal, as in the table of targets."""
    return f"<td>{escape(_measured(row.first_contact) or _DASH)}{_meter(row.first_contact)}</td>"


def _meter(judged: Judged) -> str:
    """This run against the goal. A share is drawn out of all calls, and anything else out of a
    quarter more than the larger of the two, so the goal is never at the very end."""
    if judged.value is None:
        return ""
    target, limit = judged.target, _limit(judged.target)
    out_of_all = target.unit == "share" and target.at_least is not None
    whole = 1.0 if out_of_all else max(limit, judged.value) * 1.25 or 1.0
    said = f"This run: {_measured(judged)}. Goal: {_goal(target).lower()}"
    return charts.meter(judged.value / whole, limit / whole, judged.state.value, said)


def _result(state: State) -> str:
    return f"{_MARKS[state]} {_in_words(state.value)}"


def _goal(target: Target) -> str:
    kind = "At most" if target.at_most is not None else "At least"
    return f"{kind} {_amount(_limit(target), target)}"


def _limit(target: Target) -> float:
    return target.at_most if target.at_most is not None else target.at_least or 0


def _measured(judged: Judged) -> str:
    if judged.value is None:
        return ""
    amount = _amount(judged.value, judged.target)
    return _bounded(amount, at_most=judged.at_most, at_least=judged.timed_out > 0)


def _bounded(amount: str, *, at_most: bool, at_least: bool) -> str:
    if at_most and at_least:
        return f"About {amount}"
    if at_most:
        return f"At most {amount}"
    return f"At least {amount}" if at_least else amount


def _timed_out(count: int) -> str:
    if count == 1:
        return "1 request that timed out is not counted"
    return f"{count:,} requests that timed out are not counted"


def _note(judged: Judged) -> str:
    if judged.state is State.NOT_MEASURED:
        return judged.note or judged.target.why_not_measured
    if judged.note:
        return judged.note
    if judged.counted is not None:
        return f"{judged.counted.count:,} of {judged.counted.of:,}"
    if judged.timed_out:
        return _timed_out(judged.timed_out)
    left = judged.calls_left
    if left is None:
        return ""
    if left < 0:
        return f"{-left} too many calls missed"
    return f"{left} more {'call' if left == 1 else 'calls'} may miss"


def _amount(value: float, target: Target) -> str:
    match target.unit:
        case "share":
            return f"{100 * value:.3g}%"
        case "ms":
            return _ms(value)
        case "minutes":
            return f"{value:.3g} min"
        case "usd":
            return _dollars(value)
        case "count":
            return f"{value:,.0f}"


def _ms(value: float) -> str:
    return f"{value:,.0f} ms"


def _dollars(value: float) -> str:
    """Small sums get a third figure after the point, because one call costs very little."""
    return f"${value:,.2f}" if value >= 0.5 else f"${value:,.3f}"


def _calls(count: int) -> str:
    return f"{count} {'call' if count == 1 else 'calls'}"


def _speed(summary: Summary) -> str:
    kinds = (
        ("Working out a turn, simulated calls", summary.turn_times),
        ("Caller's wait, live calls", summary.reply_times),
    )
    rows = [
        (name, _ms(each.p50), _ms(each.p95), f"{each.count:,}")
        for name, each in kinds
        if each is not None
    ]
    if not rows:
        return _section("Speed", _NOT_MEASURED)
    offline = "<p>An offline run waits for no live model, so real calls are slower than this.</p>"
    table = _table(("", "Median", "95th percentile", "Measured"), rows)
    return _section("Speed", table + (offline if summary.mode == "offline" else ""), size="wide")


def _cost(summary: Summary) -> str:
    title, cost = "What the run cost", summary.cost
    if cost is None:
        return _section(title, "<p>Not measured: no model that is paid for answered.</p>")
    each = f", {_dollars(cost.usd / summary.calls)} a call" if summary.calls else ""
    known = f"{_cost_of(cost)} in all{each}"
    if cost.unpriced:
        known += f". There is no price for {', '.join(cost.unpriced)}"
    if cost.at_most:
        known += (
            ". When more than one model used tokens, all of them are priced at the dearest model"
        )
    if cost.timed_out:
        known += f". {_timed_out(cost.timed_out)}"
    checked = f"Prices checked on {summary.prices_checked}. Speech is not included."
    return _section(title, f"<p>{escape(known)}.</p><p>{checked}</p>")


def _models(roles: Sequence[RoleUse]) -> str:
    if not roles:
        return _section("Models", "<p>None were asked.</p>")
    heads = ("Role", "Asked", "Answered by", "By a backup", "No answer", "Split")
    parts = [_answers(each) for each in roles]
    drawn = [f"<td>{charts.split(each)}</td>" for each in parts]
    table = _table(heads, [_role(each) for each in roles], drawn)
    return _section("Models", table + charts.legend(parts[0]), size="wide")


def _answers(use: RoleUse) -> tuple[charts.Part, ...]:
    answered = sum(use.answered.values())
    return (
        charts.Part("First choice", answered - use.by_a_backup, "one"),
        charts.Part("A backup", use.by_a_backup, "two"),
        charts.Part("No answer", use.unanswered, "rest"),
    )


def _role(use: RoleUse) -> tuple[str, ...]:
    by = ", ".join(f"{name} {count:,}" for name, count in sorted(use.answered.items()))
    answered = sum(use.answered.values())
    share = f" ({use.by_a_backup / answered:.0%})" if answered else ""
    backup = f"{use.by_a_backup:,}{share}"
    return (_in_words(use.role), f"{use.asked:,}", by or "None", backup, f"{use.unanswered:,}")


def _rows(calls: Sequence[CallRow]) -> str:
    heads = ("Call", "Type", "Outcome", "Next owner", "Caller check", "Turns", "Time", "Cost")
    table = _table((*heads, "Stopped", "Violations"), map(_row, calls), map(_checked, calls))
    return _section("Calls", table, size="wide")


def _row(call: CallRow) -> tuple[str, ...]:
    return (
        call.call_id,
        _in_words(call.case_type or ""),
        _in_words(call.outcome or "Not finished"),
        call.next_owner or "",
        _in_words(call.verification or ""),
        str(call.turns),
        "" if call.seconds is None else f"{call.seconds:,.1f} s",
        _cost_of(call.cost),
        ", ".join(map(_in_words, sorted(call.blocked))),
    )


def _checked(call: CallRow) -> str:
    """What the client's checker found on the call, marked so that a clean one stands out."""
    if call.violations is None:
        return '<td><span class="pill">Not checked</span></td>'
    if not call.violations:
        return '<td><span class="pill good">None</span></td>'
    found = ", ".join(map(_in_words, call.violations))
    return f'<td><span class="pill bad">{escape(found)}</span></td>'


def _took(calls: Sequence[CallRow]) -> str:
    title = "How long calls took"
    times = [call.seconds for call in calls if call.seconds is not None]
    if not times:
        return _section(title, _NOT_MEASURED, size="half")
    return _section(title, _spread(title, times, "Time", _seconds), size="half")


def _costs(calls: Sequence[CallRow]) -> str:
    title = "What calls cost"
    costs = [call.cost for call in calls if call.cost is not None]
    if not costs:
        return _section(title, _NOT_MEASURED, size="half")
    drawn = _spread(title, [cost.usd for cost in costs], "Model cost", _money)
    unsure = sum(bool(cost.at_most or cost.unpriced or cost.timed_out) for cost in costs)
    if not unsure:
        return _section(title, drawn, size="half")
    note = (
        f"{unsure} of these {'is' if unsure == 1 else 'are'} not exact: the Calls table says which."
    )
    return _section(title, f'{drawn}<p class="quiet">{note}</p>', size="half")


def _spread(
    title: str, values: Sequence[float], head: str, written: Callable[[float, int], str]
) -> str:
    """How many calls fall in each range, as columns and as the table they are drawn from."""
    held = charts.bins(values)
    edges = [written(edge, held.places) for edge in held.edges]
    names = [f"{low} to {high}" for low, high in pairwise(edges)]
    tips = [f"{name}: {_calls(count)}" for name, count in zip(names, held.counts, strict=True)]
    said = f"{title}: {_calls(len(values))}, from {edges[0]} to {edges[-1]}"
    rows = [(name, f"{count:,}") for name, count in zip(names, held.counts, strict=True)]
    table = f"<details><summary>Show as a table</summary>{_table((head, 'Calls'), rows)}</details>"
    steps = f"{_calls(len(values))}, counted in steps of {written(held.step, held.places)}"
    return f'<p class="quiet">{steps}</p>{charts.columns(held.counts, tips, edges, said)}{table}'


def _seconds(value: float, places: int) -> str:
    return f"{value:,.{places}f} s"


def _money(value: float, places: int) -> str:
    return f"${value:,.{max(2, places)}f}"


def _cost_of(cost: Cost | None) -> str:
    if cost is None:
        return ""
    usd = _dollars(cost.usd)
    if cost.unpriced and not cost.at_most:
        return f"More than {usd}"
    at_least = bool(cost.unpriced or cost.timed_out)
    return _bounded(usd, at_most=cost.at_most, at_least=at_least)


def _violations(found: Mapping[str, int] | None) -> str:
    if found is None:
        return _section("Violations", "<p>Not measured: this run has no checker report.</p>")
    return _counts("Violations", found)


def _counts(title: str, counts: Mapping[str, int], *, named: bool = True) -> str:
    """The most frequent first. A code is written out in words, and an ID is left as it is."""
    if not counts:
        return _section(title, "<p>None.</p>")
    ranked = [(_in_words(code) if named else code, count) for code, count in _by_count(counts)]
    return _section(title, charts.bars(ranked))


def _pairs(title: str, heads: tuple[str, str], counts: Mapping[tuple[str, str], int]) -> str:
    if not counts:
        return _section(title, "<p>None.</p>")
    rows = [(name, _in_words(what), str(count)) for (name, what), count in _by_count(counts)]
    return _section(title, _table((*heads, "Times"), rows))


def _table(heads: Sequence[str], rows: Iterable[Sequence[str]], drawn: Iterable[str] = ()) -> str:
    """Each cell is escaped. `drawn` holds a last cell for each row that is HTML already."""
    top = "".join(f'<th scope="col">{escape(head)}</th>' for head in heads)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + last + "</tr>"
        for row, last in zip_longest(rows, drawn, fillvalue="")
    )
    table = f"<table><thead><tr>{top}</tr></thead><tbody>{body}</tbody></table>"
    return f'<div class="scroll">{table}</div>'


def _section(title: str, content: str, *, size: str = "") -> str:
    """`size` is `wide` for the whole width, `half` for half of it, and a third without one."""
    opening = f'<section class="{size}">' if size else "<section>"
    return f"{opening}<h2>{escape(title)}</h2>{content}</section>"


def _by_count(counts: Mapping[KeyT, int]) -> list[tuple[KeyT, int]]:
    return sorted(counts.items(), key=lambda each: (-each[1], str(each[0])))


def _in_words(code: str) -> str:
    return code.replace("_", " ").capitalize()


_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width, initial-scale=1">{reload}
<title>Desk dashboard</title>
<style>{style}</style>
</head>
<body>
{body}
</body>
</html>
"""
