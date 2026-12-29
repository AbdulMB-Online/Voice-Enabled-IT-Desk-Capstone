"""Whether the caller put a building in a site that it is not in.

A site may also be named for another reason: "I'm normally at Corrievale, but today I'm in
Potter House", or "Corrievale is down and I'm in Potter House".
"""

from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from itertools import product

from deskagent.domain.conversation.names import Match, closest_span
from deskagent.domain.conversation.numbers import NUMBER_WORDS
from deskagent.domain.conversation.wording import denied_from

_PLACING = frozenset({"in", "on", "at", "of", "inside", "over"})
# Words that may join a site and a building into one place.
_JOINING = _PLACING | {
    *("the", "site", "building", "office", "campus", "its", "is", "which", "thats", "and"),
    *("um", "uh"),
    # "Corrievale, third floor, Potter House"
    *("floor", "level", "room", "wing", "ground", "top", "first", "second", "third", "fourth"),
    *("fifth", "sixth", "seventh", "eighth", "ninth", "tenth"),
}
_FILLING = _PLACING | {
    *("the", "here", "today", "now", "currently", "just", "actually", "working", "sitting"),
}
_USUAL = frozenset(
    {"normally", "usually", "mostly", "often", "based", "was", "used", "from", "moved", "we"}
)
_USUAL_WITHIN = 4  # "normally I'm over at"
_NOW = frozenset({"today", "now", "currently", "temporarily", "visiting", "moved"})
# "Corrievale is down" is about the site, not about where the caller is.
_ABOUT_THE_SITE = frozenset({"is", "isnt", "has", "hasnt", "cant", "are", "people", "users"})


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    alike: float

    def meets(self, other: "_Span") -> bool:
        return self.start < other.end and other.start < self.end


def put_elsewhere(
    spoken: Sequence[str], building: str, own: str, sites: Collection[Match], minimum: float
) -> bool:
    """Whether the building was said to be in one of the sites, other than its own."""
    buildings = list(_spans(spoken, building, minimum))
    said = [(site, span) for site in sites for span in _spans(spoken, site.name, minimum)]
    for site, span in said:
        rivals = [*buildings, *(other for each, other in said if each != site)]
        misheard = any(span.meets(other) and other.alike >= span.alike for other in rivals)
        denied = denied_from(spoken, span.start, place=True) is not None
        if site.key == own or misheard or denied:
            continue
        if any(_one_place(spoken, *pair) for pair in product([span], buildings)):
            return True
    return False


def _spans(spoken: Sequence[str], name: str, minimum: float, offset: int = 0) -> Iterator[_Span]:
    """Every place where the name was said."""
    start, end, alike = closest_span(spoken, name)
    if alike < minimum:
        return
    yield _Span(offset + start, offset + end, alike)
    yield from _spans(spoken[:start], name, minimum, offset)
    yield from _spans(spoken[end:], name, minimum, offset + end)


def _one_place(spoken: Sequence[str], site: _Span, building: _Span) -> bool:
    site_first = site.end <= building.start
    first, second = (site, building) if site_first else (building, site)
    between = spoken[first.end : second.start]
    joined = all(word in _JOINING or word in NUMBER_WORDS or word.isdecimal() for word in between)
    if joined and not site_first:
        subject = set(spoken[site.end : site.end + 1]) & _ABOUT_THE_SITE
        joined = bool(_PLACING & set(between)) or not (subject or "and" in between)
    return joined or _is_there(spoken, site, between if site_first else ())


def _is_there(spoken: Sequence[str], site: _Span, until_the_building: Sequence[str]) -> bool:
    """Whether the caller says they are at the site now."""
    at = site.start - 1
    while at >= 0 and spoken[at] in _FILLING:
        at -= 1
    if at < 0 or spoken[at] not in {"im", "am", "were"}:
        return False
    usual = _USUAL & set(spoken[max(0, site.start - _USUAL_WITHIN) : site.start])
    return not usual and not _NOW & set(until_the_building)
