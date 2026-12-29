"""Turns a summary into one HTML page. It needs no network, no script and no other file."""

from collections.abc import Iterable, Mapping, Sequence
from html import escape
from typing import TypeVar

from deskagent.observability.dashboard.config import Target
from deskagent.observability.dashboard.figures import CallRow, Cost, RoleUse
from deskagent.observability.dashboard.summary import Summary
from deskagent.observability.dashboard.targets import Judged, State

KeyT = TypeVar("KeyT")
# A mark and a word as well as a colour, so the colour is never needed.
_MARKS = {State.MET: "✓", State.MISSED: "✕", State.NOT_MEASURED: "–"}  # noqa: RUF001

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
        _targets(summary.targets),
        _counts("How calls ended", summary.outcomes),
        _counts("Who took over", summary.handoffs, named=False),
        _counts("Checking who the caller is", summary.verification),
        _violations(summary.violations),
        *from_traces,
        _rows(summary.rows),
    )
    reload = f'<meta http-equiv="refresh" content="{reload_seconds}">' if reload_seconds else ""
    return _PAGE.format(
        reload=reload,
        style=_STYLE,
        body=f"<h1>Desk dashboard</h1>{_intro(summary)}<main>{''.join(sections)}</main>",
    )


def _intro(summary: Summary) -> str:
    contained = summary.contained
    share = f" ({contained.count / contained.of:.0%})" if contained.of else ""
    warnings = "".join(f'<p class="warning">{escape(each)}</p>' for each in summary.warnings)
    return (
        f"<p>{_calls(summary.calls)}, {summary.finished} finished. "
        f"Mode: {escape(summary.mode)}.</p>{warnings}"
        f"<p>Contained: {contained.count} of {contained.of}{share}. Handoffs do not count, and "
        "neither does a new incident or a ticket for a specialist group. The outcome of a "
        "contained call may still be wrong.</p>"
    )


def _targets(judged: Sequence[Judged]) -> str:
    heads = ("Target", "Today", "Goal", "This run", "Result", "Note")
    rows = "".join(
        f'<tr><th scope="row">{escape(each.target.name)}</th>'
        f"<td>{escape(each.target.baseline)}</td><td>{escape(_goal(each.target))}</td>"
        f"<td>{escape(_measured(each))}</td>"
        f'<td class="state {each.state.value}">{_result(each.state)}</td>'
        f"<td>{escape(_note(each))}</td></tr>"
        for each in judged
    )
    top = "".join(f'<th scope="col">{head}</th>' for head in heads)
    return _section(
        "Targets", f"<table><thead><tr>{top}</tr></thead><tbody>{rows}</tbody></table>", wide=True
    )


def _result(state: State) -> str:
    return f"{_MARKS[state]} {_in_words(state.value)}"


def _goal(target: Target) -> str:
    if target.at_most is not None:
        return f"At most {_amount(target.at_most, target)}"
    return f"At least {_amount(target.at_least or 0, target)}"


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
        return _section("Speed", "<p>Not measured.</p>")
    offline = "<p>An offline run waits for no live model, so real calls are slower than this.</p>"
    table = _table(("", "Median", "95th percentile", "Measured"), rows)
    return _section("Speed", table + (offline if summary.mode == "offline" else ""), wide=True)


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
    heads = ("Role", "Asked", "Answered by", "By a backup", "No answer")
    return _section("Models", _table(heads, [_role(each) for each in roles]), wide=True)


def _role(use: RoleUse) -> tuple[str, ...]:
    by = ", ".join(f"{name} {count:,}" for name, count in sorted(use.answered.items()))
    answered = sum(use.answered.values())
    share = f" ({use.by_a_backup / answered:.0%})" if answered else ""
    backup = f"{use.by_a_backup:,}{share}"
    return (_in_words(use.role), f"{use.asked:,}", by or "None", backup, f"{use.unanswered:,}")


def _rows(calls: Sequence[CallRow]) -> str:
    heads = ("Call", "Type", "Outcome", "Next owner", "Caller check", "Turns", "Time", "Cost")
    return _section("Calls", _table((*heads, "Stopped", "Violations"), map(_row, calls)), wide=True)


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
        "Not checked"
        if call.violations is None
        else ", ".join(map(_in_words, call.violations)) or "None",
    )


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
    most = max(counts.values())
    rows = "".join(
        f'<tr><th scope="row">{escape(_in_words(code) if named else code)}</th>'
        f'<td class="bar"><span style="width:{100 * count / most:.1f}%"></span></td>'
        f'<td class="number">{count}</td></tr>'
        for code, count in _by_count(counts)
    )
    return _section(title, f"<table>{rows}</table>")


def _pairs(title: str, heads: tuple[str, str], counts: Mapping[tuple[str, str], int]) -> str:
    if not counts:
        return _section(title, "<p>None.</p>")
    rows = [(name, _in_words(what), str(count)) for (name, what), count in _by_count(counts)]
    return _section(title, _table((*heads, "Times"), rows))


def _table(heads: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    top = "".join(f'<th scope="col">{escape(head)}</th>' for head in heads)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + "</tr>" for row in rows
    )
    return f"<table><thead><tr>{top}</tr></thead><tbody>{body}</tbody></table>"


def _section(title: str, content: str, *, wide: bool = False) -> str:
    opening = '<section class="wide">' if wide else "<section>"
    return f"{opening}<h2>{escape(title)}</h2>{content}</section>"


def _by_count(counts: Mapping[KeyT, int]) -> list[tuple[KeyT, int]]:
    return sorted(counts.items(), key=lambda each: (-each[1], str(each[0])))


def _in_words(code: str) -> str:
    return code.replace("_", " ").capitalize()


_STYLE = """
:root { color-scheme: light dark; --surface: #ffffff; --page: #f7f7f7; --text: #191919;
  --quiet: #666666; --line: #e2e2e2; --bar: #257de0; --good: #0aac23; --bad: #dc3c3d;
  --warn: #fbb315; }
@media (prefers-color-scheme: dark) { :root { --surface: #191919; --page: #101010;
  --text: #efefef; --quiet: #9c9c9c; --line: #383838; --bar: #338ced; } }
body { margin: 0 auto; max-width: 76rem; padding: 1.5rem; background: var(--page);
  color: var(--text); font: 15px/1.45 system-ui, sans-serif; }
main { display: grid; gap: 1rem; grid-template-columns: repeat(auto-fit, minmax(20rem, 1fr)); }
section { background: var(--surface); border: 1px solid var(--line); border-radius: 8px;
  padding: 1rem; overflow-x: auto; min-width: 0; }
section.wide { grid-column: 1 / -1; } .wide table { min-width: 44rem; }
h1 { margin: 0; } h2 { font-size: 1rem; margin: 0 0 .5rem; }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: .3rem .6rem .3rem 0; vertical-align: top; }
thead th { color: var(--quiet); font-weight: 500; border-bottom: 1px solid var(--line); }
tbody th { font-weight: 400; }
.number { text-align: right; font-variant-numeric: tabular-nums; }
.bar { width: 45%; vertical-align: middle; }
.bar span { display: block; height: 12px; min-width: 2px; background: var(--bar);
  border-radius: 0 4px 4px 0; }
.state { white-space: nowrap; border-left: 4px solid var(--line); padding-left: .5rem; }
.met { border-color: var(--good); } .missed { border-color: var(--bad); }
.warning { border-left: 4px solid var(--warn); padding-left: .6rem; }
"""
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
