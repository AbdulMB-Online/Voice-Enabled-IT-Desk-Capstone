"""Judges what was read from each opening against the call script (VOI-29).

A script lists the values it accepts for a whole call, and an opening holds only some of them. So
a detail is expected only when one of its accepted forms was said. When a name or a ticket number
was probably misheard, that cannot be told, and the call is left for a person to check.
"""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

Kind = Literal["wrong", "missed", "check"]

_ACCEPTS_ANYTHING = "*"
_ONES = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_DIGITS = {word: str(value) for value, word in enumerate(_ONES)} | {"oh": "0"}
_CALL_DETAILS = {"employee_id": "employee_number", "location": "location"}  # not in a need
_NAMED_BY = {"resource": "resource_id", "service": "service_id"}
_REPEATS = {"double": 2, "triple": 3}
_COUNT = "|".join((*_DIGITS, "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", r"\d+"))
_HEAD_COUNT = re.compile(
    rf"\b(?:{_COUNT}) (?:of us|people|others?|colleagues?)\b|\b(?:just|only) me\b"
)


@dataclass(frozen=True, order=True)
class Miss:
    call_id: str
    detail: str  # a slot, or "needs" for how many things the caller wants
    kind: Kind


@dataclass(frozen=True)
class Scores:
    totals: Mapping[str, tuple[int, int]]  # for each detail: right, and expected
    misses: tuple[Miss, ...]

    @property
    def share_right(self) -> float:
        right = sum(right for right, _ in self.totals.values())
        expected = sum(expected for _, expected in self.totals.values())
        return right / expected if expected else 1.0


def score(
    scripts: Mapping[str, Mapping[str, Any]],
    calls: Mapping[str, Mapping[str, Any] | None],
    people: Mapping[str, str] | None = None,
) -> Scores:
    """`people` gives the employee ID for each employee number. Facts name a person by number,
    and not every script lists it."""
    right: Counter[str] = Counter()
    expected: Counter[str] = Counter()
    misses = []
    for call_id, read in calls.items():
        for detail, kind in _judged(scripts[call_id], read, people or {}):
            if kind != "check":
                expected[detail] += 1
            if kind is None:
                right[detail] += 1
            else:
                misses.append(Miss(call_id, detail, kind))
    totals = {detail: (right[detail], expected[detail]) for detail in sorted(expected)}
    return Scores(totals, tuple(sorted(misses)))


def _judged(
    script: Mapping[str, Any], read: Mapping[str, Any] | None, people: Mapping[str, str]
) -> list[tuple[str, Kind | None]]:
    """Every detail that was expected or recorded, with what is wrong with it, or None."""
    judged: list[tuple[str, Kind | None]] = []
    facts = read["facts"] if read is not None else {"needs": []}
    needs = script["truth"]["needs"]
    if len(needs) > 1 and script["interrupt"]:
        needs = needs[:1]  # the caller raises the other one later, by interrupting
    made = len(facts["needs"])
    if made == len(needs):
        judged.append(("needs", None))
    else:
        judged.append(("needs", "missed" if made < len(needs) else "wrong"))
    # No wording of a symptom is the only right one, so it only has to be there.
    problems = sum(need["need"] == "problem" for need in needs)
    symptoms = len(_values(facts, "symptom"))
    judged += [("symptom", None if at < symptoms else "missed") for at in range(problems)]
    # What a script accepts for a service includes the workspaces. Those count as a resource.
    workspaces = script["slots"].get("resource", {"accept": []})["accept"]
    for detail, slot in script["slots"].items():
        if _ACCEPTS_ANYTHING in slot["accept"]:
            continue
        found = _values(facts, detail)
        for value in found:
            forms = _forms(value)
            if detail == "principal":
                forms |= _forms(people.get(str(value), value))
            judged.append((detail, None if forms & set(slot["accept"]) else "wrong"))
        names = [form for form in slot["accept"] if detail != "service" or form not in workspaces]
        if detail == "scope":  # "four others" is five, so the accepted forms are not looked for
            times_said = int(any(_HEAD_COUNT.search(g["text"]) for g in script["opening"]))
        else:
            times_said = _times_said(names, script)
        judged += [(detail, "missed")] * (times_said - len(found))
        if not found and not times_said and _maybe_misheard(script, detail, needs):
            judged.append((detail, "check"))
    return judged


def _maybe_misheard(
    script: Mapping[str, Any], detail: str, needs: Sequence[Mapping[str, Any]]
) -> bool:
    """Whether the caller means one, so it may have been said and heard as something else."""
    if detail == "ticket_ref":  # many callers only say "my request"
        spoken = ["".join(_with_digits(guess["text"])) for guess in script["opening"]]
        return any(re.search(r"\d{3}", text) for text in spoken)
    return detail in _NAMED_BY and any(_NAMED_BY[detail] in need for need in needs)


def _values(facts: Mapping[str, Any], detail: str) -> list[object]:
    named = _CALL_DETAILS.get(detail)
    held = [facts.get(named)] if named else [need.get(detail) for need in facts["needs"]]
    return [each["value"] for each in held if each is not None]


def _times_said(accept: Sequence[str], script: Mapping[str, Any]) -> int:
    """How many different values were said. Of "2310" and "it2310", only the shorter counts."""
    said = {form for form in accept if _was_said(form, script)}
    return sum(not any(other != form and other in form for other in said) for form in said)


def _was_said(form: str, script: Mapping[str, Any]) -> bool:
    texts = [guess["text"] for guess in script["opening"]]
    return any(
        _spells(form, words) for text in texts for words in (_words(text), _with_digits(text))
    )


def _spells(form: str, words: Sequence[str]) -> bool:
    """Whether some run of whole words spells the form."""
    runs = ("".join(words[a:b]) for a in range(len(words)) for b in range(a + 1, len(words) + 1))
    return form in runs


def _with_digits(text: str) -> list[str]:
    """The words, with each spoken digit as a figure and "double two" written out."""
    written: list[str] = []
    repeat = 1
    for word in _words(text):
        if word in _REPEATS:
            repeat = _REPEATS[word]
            continue
        written += [_DIGITS.get(word, word)] * repeat
        repeat = 1
    return written


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z]+|[0-9]+", text.lower())


def _forms(value: object) -> set[str]:
    """A place has two: its building and its site."""
    return {_plain(part) for part in (value.values() if isinstance(value, dict) else [value])}


def _plain(value: object) -> str:
    """How the scripts write what they accept: lower case, letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", str(value).lower())
