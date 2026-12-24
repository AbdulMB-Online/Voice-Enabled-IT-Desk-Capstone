"""Counts, times, access levels and yes or no, from a caller's words.

Each returns None when the words could mean more than one thing. The caller is then asked
again, or the model reads the reply.
"""

import re

from deskagent.contracts import AccessLevel, Slot
from deskagent.domain.conversation.names import similarity
from deskagent.domain.conversation.numbers import (
    mentions_number,
    pieces,
    whole_numbers,
    with_figures,
)

_NOT_ONLY = r"(?<!not )(?<!isnt )"
_OWN_DEVICE = r"my (?:laptop|computer|pc|machine|phone|screen)"
_ALONE = re.compile(
    rf"{_NOT_ONLY}\b(?:just|only) (?:me|myself|{_OWN_DEVICE})\b|\bme only\b"
    rf"|{_NOT_ONLY}\bthe only one\b|\b(?:nobody|noone|no one) else\b"
)
_ONE_AS_A_WORD = re.compile(r"\bone of (?:them|us)\b|\bno one\b|\bthe only one\b")
# People besides the caller, so the caller is added.
_OTHERS = re.compile(
    r"\d+ (?:others?|more|colleagues?|coworkers?)\b"
    r"|\d+ (?:people )?(?:beside|next to|near|behind|around|with) me\b"
    r"|\b(?:me|myself) and \d+\b"
)
# Everyone, the caller included. Any other number may be a floor, a time or a day.
_EVERYONE = re.compile(
    r"\d+ (?:people|persons?|users?|staff|affected|in total|altogether|including|counting)\b"
    r"|\b(?:including|counting) me(?: thats| its| makes| that makes)? \d+\b"
    r"|\b(?:we are|were|there are|thats|that makes) \d+(?: here| now)?$"
)
_ONLY_A_NUMBER = re.compile(
    r"(?:(?:um|uh|just|only|about|its|it is|thats|maybe|so|now|yes|yeah|no|i think) )*\d+"
    r"(?: (?:now|so far|i think|please|thanks))*"
)
_OF_US = re.compile(r"(?<! or )(?<! to )\b(\d+) of us\b")  # not "two or three of us"
_CALLER = re.compile(r"\b(?:me|myself|i|im)\b")

_HALF = r"(am|pm|a m|p m)\b"
# Minutes are two digits, so "one two pm" is not read as two minutes past one.
_TIME = re.compile(rf"(?<!\d )\b(\d{{1,2}})(?: (0 \d|[0-5]\d))? {_HALF}")
# "five to six pm" may be a range, so only a quarter is read as minutes to the hour.
_BESIDE_THE_HOUR = re.compile(
    r"\b(?:a )?(half past|quarter past|quarter to|\d{1,2}(?: minutes?)? past)"
    rf" (\d{{1,2}}) {_HALF}"
)
_MINUTES = {"half past": 30, "quarter past": 15, "quarter to": -15}
_NOON = re.compile(r"\b(?:noon|midday)\b")
# "Two or three pm", "after three pm" and "not three pm" do not give one time.
_UNSETTLED_BEFORE = re.compile(r"\b(?:past|to|or|and|between|after|not|not by|not at|not before) $")
_UNSETTLED_AFTER = re.compile(r"^ (?:or|to) \d")
_NO_DEADLINE = re.compile(r"\bno (?:deadline|rush|hurry)\b|\bnot urgent\b")
_SOME_TIME = re.compile(
    r"\b(?:am|pm|noon|midday|midnight|morning|afternoon|evening|tonight|tomorrow|\w+day)\b(?<!today)"
)

_NOT_BEFORE = re.compile(
    r"\bnever\b(?! mind)|\bnew to me\b|\bfirst time\b"
    r"|\b(?:didnt|havent|hasnt|hadnt|wasnt|not)\b.*\b(?:before|ever|previously)\b"
)
_WORKED = r"(?:worked|was working|was fine|used to|had it|had access)\b"
_DID_NOT_WORK = re.compile(
    rf"\b(?:didnt|havent|hasnt|hadnt|wasnt|isnt|not|no longer) (?:\w+ )?{_WORKED}"
)
_DID_WORK = re.compile(rf"\b{_WORKED}")
_ABOUT_BEFORE = frozenset({"worked", "working", "before"})

_YES = frozenset({"yes", "yeah", "yep", "yup"})
_NO = frozenset({"no", "nope", "nah"})
_RULES_OUT = re.compile(r"\b(?:not|isnt|arent|wasnt|dont|never|or)\b")
_NUMBERED = frozenset({Slot.SCOPE, Slot.DEADLINE, Slot.TICKET_REF})


def affected_count(text: str) -> int | None:
    """How many people are affected, counting the caller."""
    said = " ".join(pieces(text))
    alone = _ALONE.search(said) is not None
    figures = with_figures(_ONE_AS_A_WORD.sub("", said))
    if figures is None:
        return None
    numbers = whole_numbers(figures)
    if not numbers:
        return 1 if alone else None
    everyone = _OF_US.findall(figures)
    if len(everyone) == 1 and not alone and int(everyone[0]) > 0:
        return int(everyone[0])  # the whole group, whatever other numbers were said
    if len(numbers) > 1 or numbers[0] == 0 or alone:
        return None
    if _OTHERS.search(figures):
        return numbers[0] + 1 if _CALLER.search(figures) else None
    stated = _EVERYONE.search(figures) or _ONLY_A_NUMBER.fullmatch(figures)
    return numbers[0] if stated else None


def clock_time(text: str) -> str | None:
    """HH:MM. A time without morning or afternoon is unclear."""
    figures = with_figures(text)
    if figures is None:
        return None
    times: list[str | None] = []
    for found in _BESIDE_THE_HOUR.finditer(figures):
        times.append(_beside_the_hour(*found.groups()) if _settled(found) else None)
    # Blanked out rather than removed, so the words on each side do not come together.
    rest = _BESIDE_THE_HOUR.sub("-", figures)
    for found in _TIME.finditer(rest):
        times.append(_as_24_hour(*found.groups(default="")) if _settled(found) else None)
    times += ["12:00" if _settled(found) else None for found in _NOON.finditer(rest)]
    return times[0] if len(times) == 1 else None


def _settled(found: re.Match[str]) -> bool:
    before, after = found.string[: found.start()], found.string[found.end() :]
    return not _UNSETTLED_BEFORE.search(before) and not _UNSETTLED_AFTER.search(after)


def _beside_the_hour(distance: str, hour: str, half: str) -> str | None:
    on_the_hour = _as_24_hour(hour, "", half)
    minutes = _MINUTES[distance] if distance in _MINUTES else int(distance.split()[0])
    if on_the_hour is None or minutes > 59:
        return None
    total = (int(on_the_hour[:2]) * 60 + minutes) % (24 * 60)
    return f"{total // 60:02}:{total % 60:02}"


def _as_24_hour(hour: str, minutes: str, half: str) -> str | None:
    if not 1 <= int(hour) <= 12:
        return None
    afternoon = 12 if half.startswith("p") else 0
    return f"{int(hour) % 12 + afternoon:02}:{minutes.replace(' ', '') or '00'}"


def says_no_deadline(text: str) -> bool:
    """Not when a time was named as well, as in "no rush but by three"."""
    said = " ".join(pieces(text))
    named = mentions_number(said) or _SOME_TIME.search(said)
    return _NO_DEADLINE.search(said) is not None and not named


def access_level(text: str, minimum: float) -> AccessLevel | None:
    if "not" in pieces(text):
        return None
    named = [level for level in AccessLevel if similarity(text, level.value) >= minimum]
    return named[0] if len(named) == 1 else None


def yes_or_no(text: str) -> bool | None:
    said = set(pieces(text))
    yes, no = bool(said & _YES), bool(said & _NO)
    return yes if yes != no else None


def worked_before(text: str) -> bool | None:
    """Unclear when a yes or no disagrees with the rest, as in "no, it worked yesterday"."""
    said = " ".join(pieces(text))
    answers = {yes_or_no(text)} - {None}
    if _NOT_BEFORE.search(said):
        answers.add(False)
    elif _DID_WORK.search(_DID_NOT_WORK.sub("", said)):
        answers.add(True)
    elif _DID_NOT_WORK.search(said):
        return None  # "it hasn't worked since yesterday" does not say whether it did before
    return answers.pop() if len(answers) == 1 else None


def speaks_to(slot: Slot, text: str) -> bool:
    """Whether unclear words still say something about the detail.

    A less likely guess must not then settle it: "just me" cannot override "not just me".
    """
    said = " ".join(pieces(text))
    if _RULES_OUT.search(said) or (slot in _NUMBERED and mentions_number(said)):
        return True
    return slot is Slot.WORKED_BEFORE and bool((_YES | _NO | _ABOUT_BEFORE) & set(said.split()))
