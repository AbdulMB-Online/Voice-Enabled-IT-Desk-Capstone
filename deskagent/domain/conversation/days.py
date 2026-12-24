"""Whether the words around a time put it on a day other than today.

The facts hold a time but no day, so such a time is not recorded. All text here has its numbers
written as figures.
"""

import re
from datetime import date

_MONTHS = (
    *("january", "february", "march", "april", "may", "june", "july", "august"),
    *("september", "october", "november", "december"),
)
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_ORDINALS = (
    *("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth"),
    *("tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth"),
    *("seventeenth", "eighteenth", "nineteenth", "twentieth"),
)
_MONTH = rf"(?:{'|'.join(_MONTHS)})"
_WEEKDAY = rf"(?:{'|'.join(_WEEKDAYS)})"
_ORDINAL = rf"(?:(?:\d{{1,2}} )?(?:st|nd|rd|th|{'|'.join(_ORDINALS)}|thirtieth))"
_NOT_A_DATE = (
    r"(?! (?:\w+ )?(?:floor|one|time|thing|person|ticket|request|call|workspace)\b"
    r"| 1\b(?! (?:am|pm|a m|p m)\b))"  # "the second one", with its number written as a figure
)
_SOME_DAYS = r"(?:\d+|a|a couple(?: of)?|a few) (?:days?|weeks?|months?)"
_ANOTHER_DAY = re.compile(
    rf"\b(?:tomorrows?|yesterday|{_WEEKDAY}s?"
    rf"|(?:next|following) (?:day|week|month|year)|(?:this|the) weekend"
    r"|(?:end of|later) (?:the|this) (?:week|month)"
    rf"|(?:in|within) (?:about )?{_SOME_DAYS}|{_SOME_DAYS} (?:from (?:now|today)|later)"
    rf"|in {_MONTH}|the {_ORDINAL}{_NOT_A_DATE}"
    rf"|{_MONTH} (?:the )?(?:{_ORDINAL}|\d{{1,2}}(?! (?:am|pm|a m|p m)\b))"
    rf"|(?:{_ORDINAL}|\d{{1,2}})(?: of)? {_MONTH})\b"
)
# "It broke on Friday and I need it by three pm": what comes before is about something else.
_NEW_CLAUSE = re.compile(
    rf"\b(?:and|but|so|because|since|then|plus|yesterday"
    rf"|(?:since|last|since last) {_WEEKDAY})"
    r"(?= (?:i|we|im|ive|my|our|he|she|they)\b)"
)
_ABOUT_THE_DEADLINE = re.compile(r"\b(?:need|want|due|deadline|by|until|before)\b")
_REASON = re.compile(r"\b(?:because|since|cause)\b")


def names_another_day(text: str, today: date | None) -> bool:
    return _ANOTHER_DAY.search(_without_today(text, today)) is not None


def on_another_day(before: str, after: str, today: date | None) -> bool:
    """`before` and `after` are what was said on each side of the time.

    Without the date of the call, no weekday or date is known to be today.
    """
    *earlier, clause = _NEW_CLAUSE.split(_without_today(before, today))
    later = _REASON.split(_without_today(after, today))[0]
    return _ANOTHER_DAY.search(f"{clause} - {later}") is not None or any(
        _ANOTHER_DAY.search(part) and _ABOUT_THE_DEADLINE.search(part) for part in earlier
    )


def _without_today(text: str, today: date | None) -> str:
    """The text with the names of the call's own day taken out: "this Friday", "the tenth"."""
    if today is None:
        return text
    month, weekday = _MONTHS[today.month - 1], _WEEKDAYS[today.weekday()]
    day = _spoken_forms(today.day)
    named = (
        rf"{month} (?:the )?(?:{day}|{today.day}(?! (?:\d|st|nd|rd|th)\b))"
        rf"|(?:the )?(?<!\d )(?:{day}|{today.day})(?: of)? {month}"
        rf"|the {day}(?! of {_MONTH}| {_MONTH})"
        rf"|(?<!next )(?<!last )(?<!from )(?<!after ){weekday}(?! (?:week|after)\b)"
    )
    return re.sub(rf"\b(?:{named})\b", "today", text)


def _spoken_forms(day: int) -> str:
    """ "10 th" and "tenth", or "20 first" for "twenty first"."""
    if day <= len(_ORDINALS):
        word = _ORDINALS[day - 1]
    elif day == 30:
        word = "thirtieth"
    else:
        word = f"{day // 10 * 10} {_ORDINALS[day % 10 - 1]}"
    return rf"(?:{day} (?:st|nd|rd|th)|{word})"
