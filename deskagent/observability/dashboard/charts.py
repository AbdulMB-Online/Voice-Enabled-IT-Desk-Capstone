"""The page's graphics, in HTML and CSS alone. Every word that is drawn is escaped here.

Each mark says its figures when it is pointed at, through a `data-tip` that the style sheet shows.
The figures are also on the page as text, so nothing is read from a graphic alone.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from html import escape
from math import ceil, floor, log10

_MOST_COLUMNS = 12  # sized from nothing, so one more may be needed
_MOST_TICKS = 6
_ROOM_FOR_A_SHARE = 0.1  # a narrower part of a tall bar prints nothing


@dataclass(frozen=True)
class Part:
    """One part of a whole. Its colour goes with its name, never with its size."""

    name: str
    count: int
    colour: str  # a class of the style sheet


@dataclass(frozen=True)
class Bins:
    """Columns of one width, each holding the values from its start up to the next one's."""

    start: float
    step: float
    counts: tuple[int, ...]

    @property
    def places(self) -> int:
        """The decimal places an edge needs to be told from the next."""
        return max(0, -floor(log10(self.step)))

    @property
    def edges(self) -> tuple[float, ...]:
        return tuple(self.start + at * self.step for at in range(len(self.counts) + 1))


def bins(values: Sequence[float]) -> Bins:
    """Sorts values that are not negative into columns of a round width."""
    step = _round_step(max(values) / _MOST_COLUMNS)
    first = _steps(min(values), step)
    counts = [0] * (_steps(max(values), step) - first + 1)
    for value in values:
        counts[_steps(value, step) - first] += 1
    return Bins(first * step, step, tuple(counts))


def _steps(value: float, step: float) -> int:
    """Whole steps up to the value. Rounded first, so a value on an edge is not put below it."""
    return floor(round(value / step, 9))


def _round_step(least: float) -> float:
    """The smallest of 1, 2 and 5 times a power of ten that is no smaller than this."""
    if least <= 0:
        return 1.0
    power = 10.0 ** floor(log10(least))
    return next((times * power for times in (1, 2, 5) if times * power >= least), 10 * power)


def tip(said: str) -> str:
    return f' data-tip="{escape(said)}"'


def bars(counts: Sequence[tuple[str, int]]) -> str:
    """One bar for each name, in the order given, with its count beside it."""
    most = max(count for _, count in counts)
    total = sum(count for _, count in counts)
    rows = "".join(
        f'<tr><th scope="row">{escape(name)}</th>'
        f'<td class="bar"><div{tip(_of(name, count, total))}>'
        f'<span style="width:{_percent(count / most)}"></span></div></td>'
        f'<td class="number">{count:,}</td></tr>'
        for name, count in counts
    )
    return f'<table class="bars">{rows}</table>'


def split(parts: Sequence[Part], *, tall: bool = False) -> str:
    """One whole as a bar of parts. A tall one prints each share that has room for it."""
    total = sum(part.count for part in parts) or 1
    drawn, before = [], 0
    for part in parts:
        if not part.count:
            continue
        share = part.count / total
        late = " late" if 2 * before + part.count > total else ""  # its tooltip opens leftwards
        label = f"{share:.0%}" if tall and share >= _ROOM_FOR_A_SHARE else ""
        drawn.append(
            f'<span class="seg {part.colour}{late}" style="flex-grow:{part.count}"'
            f"{tip(_of(part.name, part.count, total))}>{label}</span>"
        )
        before += part.count
    said = ", ".join(f"{part.name} {part.count:,}" for part in parts)
    kind = "tall" if tall else "thin"
    return (
        f'<span class="split {kind}" role="img" aria-label="{escape(said)}">{"".join(drawn)}</span>'
    )


def legend(parts: Sequence[Part], *, counts: bool = False) -> str:
    items = "".join(
        f'<li><i class="key {part.colour}"></i>{escape(part.name)}'
        f"{f' <b>{part.count:,}</b>' if counts else ''}</li>"
        for part in parts
    )
    return f'<ul class="legend">{items}</ul>'


def meter(filled: float, goal: float, state: str, said: str) -> str:
    """A track filled as far as the run got, with a line where the goal is."""
    return (
        f'<span class="meter {state}"{tip(said)}>'
        f'<span class="fill" style="width:{_percent(filled)}"></span>'
        f'<span class="goal" style="left:{_percent(goal)}"></span></span>'
    )


def columns(counts: Sequence[int], names: Sequence[str], ticks: Sequence[str], said: str) -> str:
    """One column for each count, the tallest with its count on top.

    `names` says what each column holds, and `ticks` names each edge between two columns.
    """
    most = max(counts)
    labelled = counts.index(most)
    marks = "".join(
        _column(count, most, name, late=2 * at >= len(counts), labelled=at == labelled)
        for at, (count, name) in enumerate(zip(counts, names, strict=True))
    )
    return (
        f'<div class="columns" role="img" aria-label="{escape(said)}">'
        f'<div class="plot">{marks}</div><div class="axis">{_axis(ticks)}</div></div>'
    )


def _column(count: int, most: int, name: str, *, late: bool, labelled: bool) -> str:
    cap = f"<b>{count:,}</b>" if labelled else ""
    mark = f'<span style="height:{_percent(count / most)}">{cap}</span>' if count else ""
    return f'<div class="col{" late" if late else ""}"{tip(name)}>{mark}</div>'


def _axis(ticks: Sequence[str]) -> str:
    """A few of the edges, evenly apart. The first one is always named."""
    last = len(ticks) - 1
    every = ceil(len(ticks) / _MOST_TICKS)
    ends = {0: ' class="first"', last: ' class="last"'}
    return "".join(
        f'<span{ends.get(at, "")} style="left:{_percent(at / last)}">{escape(tick)}</span>'
        for at, tick in enumerate(ticks)
        if at % every == 0
    )


def _of(name: str, count: int, total: int) -> str:
    return f"{name}: {count:,} of {total:,} ({count / total:.0%})"


def _percent(share: float) -> str:
    return f"{100 * min(1.0, max(0.0, share)):.1f}%"
