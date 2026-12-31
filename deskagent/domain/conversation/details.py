"""Counts, times, access levels and yes or no, from a caller's words.

Each returns None when the words could mean more than one thing. The caller is then asked
again, or the model reads the reply.
"""

import re
from datetime import date
from types import MappingProxyType

from deskagent.contracts import AccessLevel, Slot
from deskagent.domain.conversation.days import names_another_day, on_another_day
from deskagent.domain.conversation.names import similarity
from deskagent.domain.conversation.numbers import (
    mentions_number,
    pieces,
    whole_numbers,
    with_figures,
    written_out,
)
from deskagent.domain.conversation.wording import denied_from

_NOT_ONLY = r"(?<!not )(?<!isnt )"
_OWN_DEVICE = r"my (?:laptop|computer|pc|machine|phone|screen)"
# "Just me and my manager" is not alone, but "just me and it's urgent" is.
_NOBODY_ADDED = (
    r"(?! (?:and|plus|with|or|but) (?!(?:its?|itll|i|im|ive|id|ill|is|if|in|thats?|this)\b)\w)"
)
_ALONE = re.compile(
    rf"{_NOT_ONLY}\b(?:just|only) (?:me|myself|{_OWN_DEVICE})\b{_NOBODY_ADDED}|\bme only\b"
    rf"|{_NOT_ONLY}\bthe only one\b|\b(?:nobody|noone|no one) else\b{_NOBODY_ADDED}"
)
# "I don't think it's just me" says the opposite of the words it ends with.
_DOUBT = re.compile(
    r"\b(?:(?:dont|do not) (?:really )?(?:think|know|believe)|not sure|doubt|cant be|can not be"
    r"|cannot be|might|maybe|if|should have|hardly|barely|nothing|unlikely|unless"
    r"|no idea|no clue)\b"
)
# "No idea what happened" and "nothing has changed" do not doubt the answer beside them.
_ABOUT_SOMETHING_ELSE = re.compile(
    r"\b(?:(?:i|im|ive|have|got|really|honestly) )*"
    r"(?:no (?:idea|clue)|not (?:really )?sure|(?:dont|do not) (?:really )?know)"
    r" (?:why\b|(?:what|whats) (?:\w+ )?(?:happened|changed|wrong|broke)\b"
    r"|(?:what|whats|how|who|where|when)\b(?! (?:\w+ ){0,3}(?:worked|used|had)\b)"
    r"|(?:if|whether) (?:something|anything|someone|anyone)\b)"
    r"|\bmaybe (?:something|someone)\b"
    r"|\bnothing (?:(?:has|have|is|was|else|really|on|at|my|our|side|end) )*"
    r"(?:changed|happened|different|new)\b"
)
# "Not ten people", "not just three of us", "I don't think it's ten"
_COUNT_DENIED = re.compile(
    r"\b(?:(?:not|isnt|arent|wasnt|werent|never)"
    r"|(?:dont|do not) (?:really )?(?:think|believe))"
    r"(?: (?:its|it is|theres|there are|were|we are))?"
    r"(?: (?:just|only|even|all|like|about|around|exactly|really|quite|sure|more than|the"
    r"|those|these"
    r"|me and|me plus))* $"
)
# "One" that is not a number. "That one is only me" is about a second problem.
_ONE_AS_A_WORD = re.compile(
    r"\bone of (?:them|us)\b|\bno one\b|\bthe only one\b"
    r"|\b(?:that|this|the (?:other|first|second|last|next)) one\b"
)
# People besides the caller, so the caller is added.
_OTHERS = re.compile(
    r"\d+ (?:others?|more|colleagues?|coworkers?)\b"
    r"|\d+ (?:people )?(?:beside|next to|near|behind|around|with) me\b"
    r"|\b(?:me|myself) (?:and|plus) \d+\b"
    r"|\d+ (?:\w+ )?(?:besides|other than|apart from|aside from|not including|not counting"
    r"|excluding|as well as|on top of|in addition to) (?:me|myself)\b"
    r"|\d+ (?:(?:people|persons?|users?|staff|others?|colleagues?) )?(?:and|plus) (?:me|myself)\b"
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
# "Two of us and three others" is five, but only when what follows leaves no doubt about them.
_MORE = r"\d+ (?:others?|more(?: people)?|colleagues?|coworkers?)\b"
_THE = r"(?:(?:the|another) )?"
_GROUP_AND_OTHERS = re.compile(
    rf"\b\d+ of us (?:and|plus) {_THE}{_MORE}|\b{_MORE} (?:and|plus) {_THE}\d+ of us\b"
)
_SMALL_WORDS = r"(?: (?:here|now|too|also|as well|today|please|thanks|thank you))*"
_AFFECTED_TOO = re.compile(
    rf"{_SMALL_WORDS}(?:(?: (?:are|were))?(?: all)? (?:affected"
    r"|(?:with|have|has|having|seeing|getting) (?:it|this|that|the same)"
    r"(?: (?:problem|issue|trouble|fault|error|thing))?"
    rf"|(?:cant|cannot) (?:get|open|use|reach|log|sign|connect|print)\b.*){_SMALL_WORDS})?"
)
_SPARED = re.compile(
    r"\b(?:fine|ok|okay|unaffected|not|arent|isnt|dont|doesnt|havent|hasnt|never|maybe|might"
    r"|possibly|think|except|but|or)\b"
)
_FINE_BEFORE = re.compile(
    r"\b(?:fine|unaffected|works|(?:ok|okay|good) for|no (?:problems?|issues?|trouble))\b"
    r"|(?<!\bnot )(?<!\bisnt )(?<!\bstopped )\bworking\b"
)
_PEOPLE = r"\d+ (?:others?|more|colleagues?|coworkers?|people|persons?|users?|staff)\b"
_MAYBE_MORE = re.compile(
    rf"\bof us (?:and|plus) (?:\w+ ){{0,3}}{_PEOPLE}|\b{_PEOPLE} (?:and|plus) (?:\w+ )?\d+ of us\b"
)
_OTHERS_ARE_FINE = re.compile(
    rf"\b{_PEOPLE} (?:(?:who|that) )?(?:(?:are|is|seem|look) )?(?:all )?"
    r"(?:fine|ok|okay|unaffected|(?:not|arent|isnt) (?:affected|having|seeing|getting)"
    r"|(?:dont|do not) have)\b"
)
_CALLER = re.compile(r"\b(?:me|myself|i|im)\b")
# Others who "see the same thing" or "have it too" share the caller's problem, so the caller is
# one of those counted though never named. A "not" before it says that they do not.
_SHARE_IT = re.compile(r"\b(?:the same|too|also|as well)\b")
_DO_NOT = re.compile(r"\b(?:not|dont|doesnt|arent|isnt|never|no)\b")

_HALF = r"(am|pm|a m|p m)\b"
# The part of the day an hour is in, said right after it: "ten this evening", "three o'clock in
# the morning". It then is not an hour alone.
_PART_OF_DAY = re.compile(
    r"\s+(?:o ?clock\s+)?(?:(?:in\s+the|this|at)\s+)?(morning|afternoon|evening|night|tonight)\b"
)
_A_PART_OF_DAY = re.compile(r"\b(?:morning|afternoon|evening|night|tonight)\b")
# An hour alone, after a word that makes it a time. Not "in two hours" or "for three people".
_BARE_HOUR = re.compile(
    r"\b(?:at|by|before|until|till)(?: (?:about|around))? (\d{1,2})\b"
    r"(?! (?:hours?|minutes?|mins?|days?|weeks?|months?|people|persons?|of|or|and)\b)"
)
# Minutes are two digits, so "one two pm" is not read as two minutes past one.
_TIME = re.compile(rf"(?<!\d )\b(\d{{1,2}})(?: (0 \d|[0-5]\d))? {_HALF}")
# "five to six pm" may be a range, so only a quarter is read as minutes to the hour.
_BESIDE_THE_HOUR = re.compile(
    r"\b(?:a )?(half past|quarter past|quarter to|\d{1,2}(?: minutes?)? past)"
    rf" (\d{{1,2}}) {_HALF}"
)
_MINUTES = MappingProxyType({"half past": 30, "quarter past": 15, "quarter to": -15})
_NOON = re.compile(r"\b(?:noon|midday)\b")
# "Two or three pm", "after three pm" and "not three pm" do not give one time.
_UNSETTLED_BEFORE = re.compile(
    r"\b(?:past|to|or|and|between|after|since|from"
    r"|not|not by|not at|not before|not until|not till)"
    r"(?: (?:about|around|roughly|maybe|like|at))? $"
)
_ROUGHLY = r"(?:(?:about|around|maybe|like|say) )?"
_UNSETTLED_AFTER = re.compile(
    rf"^ (?:(?:or|to|till|until|through) {_ROUGHLY}(?:\d|noon\b|midday\b|midnight\b)"
    r"|or (?:later|after)\b|and \d{1,2}(?: \d\d)? (?:am|pm|a m|p m)\b)"
)
_NO_DEADLINE = re.compile(
    r"\b(?:no|isnt a|isnt any|not a|dont have a) (?:deadline|rush|hurry)\b|\bnot urgent\b"
)
# The whole reply, so "no, that is wrong" is not taken for "no deadline".
_NONE = (
    r"(?:no|nope|nah|none|not really"
    r"|(?:there isnt|theres not|i dont have|i havent got)(?: one| any)?)"
)
_ANY_TIME = (
    r"(?:(?:whenever|any ?time|when)(?: you (?:can|like|want|get to it|get a chance|have time))"
    r"|whenever|any ?time)"
)
_OPENERS = r"(?:(?:um|uh|er|oh|ah|well) )*"
_CLOSERS = r"sorry|thanks|thank you"
_NONE_AT_ALL = re.compile(rf"{_OPENERS}{_NONE}(?: (?:{_NONE}|{_CLOSERS}))*")
_AT_ANY_TIME = re.compile(
    rf"{_OPENERS}(?:{_NONE} )?{_ANY_TIME}(?: (?:is fine|is good|really|{_CLOSERS}))*"
)
_SOME_TIME = re.compile(
    r"\b(?:am|pm|noon|midday|midnight|morning|afternoon|evening|tonight|tomorrow|\w+day"
    r"|weeks?|months?|year|soon|asap|meeting|before|until|but|by)\b(?<!today)"
)

_WORKED = r"(?:worked|was working|was fine|had it|had access)\b"
_DID_NOT = r"(?:didnt|havent|hasnt|hadnt|wasnt|isnt|not|never|no longer)"
_DID_NOT_WORK = re.compile(rf"\b{_DID_NOT} (?:\w+ )?{_WORKED}")
_DID_WORK = re.compile(rf"\b{_WORKED}")
# "I used to get errors" is not about whether it worked.
_DID_USE = re.compile(r"\bused to(?= (?:work|have|use|open|be able|be fine|get in|log in)\b|$)")
# "It has never happened before" is about the fault, not about whether it worked.
_FAULT = r"(?:happened|seen|this|any|problems?|issues?|trouble|faults?|errors?)\b"
_USING = r"(?:work|worked|had|have|used?|got|get|opened|open|been able|needed|asked|requested)\b"
_NOT_BEFORE = re.compile(
    rf"\bnever (?:\w+ )?{_USING}(?! (?:\w+ )?{_FAULT})|\bnever$|\bnew to me\b|\bmy first time\b"
    r"|\bfirst time (?:im |ive |i have )?(?:using|used|asking|asked|trying|tried|needing|needed)\b"
    rf"|\b(?:didnt|havent|hasnt|hadnt|wasnt|not) (?:{_USING} (?!(?:\w+ )?{_FAULT})(?:\w+ ){{0,2}})?"
    r"(?:before|ever|previously)\b"
)
# "No, this has never happened before" and "yes, this has happened before" are about the fault.
_NEVER_THE_FAULT = re.compile(
    r"\b(?:never|not|hasnt|havent|hadnt|didnt|first time)\b (?:\w+ ){0,3}?"
    r"(?:happened|problems?|issues?|trouble|faults?|errors?)\b"
)
_THE_FAULT_AGAIN = re.compile(r"\bhappened (?:\w+ )?before\b")
_LATELY = re.compile(r"\b(?:since|now|today|lately|recently|anymore|any more|this \w+)\b")
_AN_ANSWER = re.compile(
    rf"\b(?:yes|yeah|yep|yup|nope|nah|no(?! (?:idea|clue)\b))\b|{_DID_WORK.pattern}"
    rf"|{_DID_USE.pattern}|{_NOT_BEFORE.pattern}"
)
# "It worked yesterday, I'm not sure" doubts it. "It worked, can you check if it's down" does not.
_STILL_THE_ANSWER = re.compile(
    r"(?: (?:yesterday|before|fine|ok|okay|last|week|month|year|this|morning|earlier|today|it|did|i"
    r"|im|its|but|though|well|so|think|believe|guess|for|me|us|and|or|really|\w+day))* "
)
_NOTHING_MORE = re.compile(r"(?: (?:sorry|though|really|honestly|about|that|it|thanks|afraid|im))*")
_ABOUT_BEFORE = frozenset({"worked", "working", "before"})

# "Can you do that for me" and "a friend of mine" do not say whose request it is.
_OWN = re.compile(
    r"(?<!not )(?<!isnt )(?<!not for )(?<!isnt for )(?:\bmy own\b|(?<!of )\bmine\b"
    r"|\b(?:just|its) myself\b"
    r"|(?:^|\b(?:its|is|thats|no|yes|yeah|just|only|this|request|ticket|access|need it|want it) )"
    r"(?:just |only )?for (?:me|myself)\b)" + _NOBODY_ADDED
)
_SOMEBODY = re.compile(
    r"\b(?:friend|colleague|coworker|teammate|manager|boss|assistant|team|wife|husband|partner"
    r"|someone|somebody|he|she|they|him|her|them|his|their|behalf)s?\b"
)
# "For Priya", or any other word that could be a name.
_FOR_A_NAME = re.compile(
    r"(?<!not )\bfor (?!(?:me|my|myself|mine|now|today|the|this|that|it|a|access|help|support"
    r"|read|contributor|edit|work)\b)[a-z]+"
)
# Says it outright, so a name after "for" is what the request is about.
_OWN_REQUEST = re.compile(
    r"(?<!not )(?<!isnt )\bmy own (?:request|ticket|access|account)\b" + _NOBODY_ADDED
)
# The whole reply, because "me" is in many others.
_JUST_ME = re.compile(
    r"(?:(?:um|uh|oh|well|no|yes|yeah|its|it is|thats|theres|so|for) )*"
    r"(?:(?:just|only) )?(?:me|nobody else|noone else|no one else)"
    r"(?: (?:only|please|thanks|thank you|sorry|nobody else|noone else|no one else))*"
)

_YES = frozenset({"yes", "yeah", "yep", "yup"})
_NO = frozenset({"no", "nope", "nah"})
_RULES_OUT = re.compile(r"\b(?:not|isnt|arent|wasnt|dont|never|or)\b")
_LEVEL_RULED_OUT = frozenset({"not", "isnt", "dont", "never"})
_NUMBERED = frozenset({Slot.SCOPE, Slot.DEADLINE, Slot.TICKET_REF})


def affected_count(text: str) -> int | None:
    """How many people are affected, counting the caller."""
    said = " ".join(pieces(text))
    alone = _ALONE.search(said) is not None
    if alone and in_doubt(said):
        return None
    figures = with_figures(_ONE_AS_A_WORD.sub("", said))
    if figures is None:
        return None
    numbers = whole_numbers(figures)
    if not numbers:
        return 1 if alone else None
    if any(count_denied(figures[: found.start()]) for found in re.finditer(r"\b\d+\b", figures)):
        return None
    everyone = _OF_US.findall(figures)
    if len(everyone) == 1 and not alone and int(everyone[0]) > 0:
        return _group(figures, int(everyone[0]))
    if len(numbers) > 1 or numbers[0] == 0 or alone:
        return None
    others = _OTHERS.search(figures)
    if others is not None:
        if _OTHERS_ARE_FINE.search(figures) or _FINE_BEFORE.search(figures[: others.start()]):
            return None
        shared = _SHARE_IT.search(figures) and not _DO_NOT.search(figures)
        return numbers[0] + 1 if _CALLER.search(figures) or shared else None
    stated = _EVERYONE.search(figures) or _ONLY_A_NUMBER.fullmatch(figures)
    return numbers[0] if stated else None


def _group(figures: str, of_us: int) -> int | None:
    """The whole group, whatever other numbers were said, unless more people were added to it."""
    added = _GROUP_AND_OTHERS.search(figures)
    numbers = re.findall(r"\d+", figures)
    if added is not None and len(numbers) == 2 and _all_affected(figures, added):
        return sum(map(int, numbers))
    return None if _MAYBE_MORE.search(figures) else of_us


def _all_affected(figures: str, added: re.Match[str]) -> bool:
    before, after = figures[: added.start()], figures[added.end() :]
    if _FINE_BEFORE.search(before) or _SPARED.search(after):
        return False
    return _AFFECTED_TOO.fullmatch(after) is not None


def count_denied(before: str) -> bool:
    """Whether the words in front of a number, ending in a space, say it is not that many."""
    spoken = before.split()
    return bool(_COUNT_DENIED.search(before)) or denied_from(spoken, len(spoken)) is not None


def in_doubt(said: str) -> bool:
    return _DOUBT.search(_ABOUT_SOMETHING_ELSE.sub("", said)) is not None


def doubts_the_answer(said: str) -> bool:
    """Whether there is doubt before the first yes or no, directly on one, or to end with."""
    said = " ".join(_ABOUT_SOMETHING_ELSE.sub(" ", said).split())
    ends = sorted(found.end() for found in _AN_ANSWER.finditer(said))
    for doubt in _DOUBT.finditer(said):
        answered = [end for end in ends if end <= doubt.start()]
        if not answered or _STILL_THE_ANSWER.fullmatch(said[answered[-1] : doubt.start()]):
            return True
        if _NOTHING_MORE.fullmatch(said[doubt.end() :]):
            return True
    return False


def clock_time(text: str, today: date | None = None) -> str | None:
    """HH:MM. A time without morning or afternoon, or on a day that is not today, is unclear."""
    figures = with_figures(text)
    if figures is None:
        return None
    times: list[str | None] = []
    for found in _BESIDE_THE_HOUR.finditer(figures):
        times.append(_beside_the_hour(*found.groups()) if _settled(found, today) else None)
    # Blanked out rather than removed, so the words on each side do not come together.
    rest = _BESIDE_THE_HOUR.sub("-", figures)
    for found in _TIME.finditer(rest):
        times.append(_as_24_hour(*found.groups(default="")) if _settled(found, today) else None)
    times += ["12:00" if _settled(found, today) else None for found in _NOON.finditer(rest)]
    return times[0] if len(times) == 1 else None


def working_day_time(
    text: str, working_day: tuple[int, int], today: date | None = None
) -> str | None:
    """The hour a caller names with no morning or afternoon, as the one in the working day.

    Only for an answer to a question about a deadline: "my meeting is at three so before then"
    is 15:00. One hour, after a word that makes it a time, with no other number said. An hour
    that is in the working day both ways, or neither, is not guessed.

    A part of the day said right after the hour decides instead: "by ten this evening" is
    22:00, whatever the working day. One said anywhere else is not placed, so nothing is read.
    """
    figures = with_figures(text)
    numbers = whole_numbers(figures) if figures is not None else None
    if figures is None or numbers is None or len(numbers) != 1:
        return None
    if clock_time(text, today) is not None:
        return None
    found = _BARE_HOUR.search(figures)
    if found is None or not _settled(found, today):
        return None
    hour = int(found[1])
    part = _PART_OF_DAY.match(figures, found.end())
    if part is not None or _A_PART_OF_DAY.search(figures):
        others = figures[: found.end()] + figures[part.end() :] if part is not None else figures
        if part is None or _A_PART_OF_DAY.search(others) or not 1 <= hour <= 11:
            return None  # "twelve at night" and "this evening by ten" are not guessed either
        return f"{hour + (0 if part[1] == 'morning' else 12):02d}:00"
    first, last = working_day
    fits = [each for each in {hour % 24, (hour + 12) % 24} if first <= each <= last]
    return f"{fits[0]:02d}:00" if 1 <= hour <= 12 and len(fits) == 1 else None


def _settled(found: re.Match[str], today: date | None) -> bool:
    before, after = found.string[: found.start()], found.string[found.end() :]
    return one_time_today(before, after, today)


def one_time_today(before: str, after: str, today: date | None) -> bool:
    """Whether the words on each side of a time leave it as one exact time today.

    `before` ends in a space and `after` starts with one, unless empty.
    """
    before, after = (_spaced(part) for part in (before, after))
    settled = not _UNSETTLED_BEFORE.search(before) and not _UNSETTLED_AFTER.search(after)
    return settled and not on_another_day(before, after, today)


def _spaced(part: str) -> str:
    """Numbers as figures, also when one is too large to read, with the outer spaces kept."""
    left, right = part[: len(part) - len(part.lstrip())], part[len(part.rstrip()) :]
    return f"{left}{written_out(part)}{right}" if part.strip() else part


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


def says_none(text: str) -> bool:
    """A whole reply such as "no" or "there isn't one"."""
    return _NONE_AT_ALL.fullmatch(" ".join(pieces(text))) is not None


def says_no_deadline(text: str) -> bool:
    """Not when a time was named as well, as in "no rush but by three"."""
    said = " ".join(pieces(text))
    if says_none(said) or _AT_ANY_TIME.fullmatch(said):
        return True
    named = mentions_number(said) or _SOME_TIME.search(said)
    return _NO_DEADLINE.search(said) is not None and not named


def access_level(text: str, minimum: float) -> AccessLevel | None:
    if _LEVEL_RULED_OUT & set(pieces(text)):
        return None
    named = [level for level in AccessLevel if similarity(text, level.value) >= minimum]
    return named[0] if len(named) == 1 else None


def yes_or_no(text: str) -> bool | None:
    said = set(pieces(text))
    yes, no = bool(said & _YES), bool(said & _NO)
    return yes if yes != no else None


def worked_before(text: str) -> bool | None:
    """Unclear when the parts disagree, as in "no, it worked yesterday"."""
    said = " ".join(pieces(text))
    if doubts_the_answer(said):
        return None
    said = " ".join(_ABOUT_SOMETHING_ELSE.sub(" ", said).split())
    answers = {yes_or_no(said)} - {None}
    if _only_about_the_fault(said, answers):
        return None
    if _NOT_BEFORE.search(said):
        answers.add(False)
    rest = _DID_NOT_WORK.sub("", said)
    if _DID_WORK.search(rest) or _DID_USE.search(rest):
        answers.add(True)
    elif not _NOT_BEFORE.search(said) and _DID_NOT_WORK.search(said):
        # "It hasn't worked since yesterday" does not say whether it did before.
        return False if answers == {False} and not _LATELY.search(said) else None
    return answers.pop() if len(answers) == 1 else None


def _only_about_the_fault(said: str, answers: set[bool | None]) -> bool:
    """Whether the yes or no says how often it went wrong, not whether it ever worked.

    "Yes, this has never happened before" still says that it worked.
    """
    if any(sign.search(said) for sign in (_NOT_BEFORE, _DID_WORK, _DID_USE)):
        return False
    never = _NEVER_THE_FAULT.search(said) is not None
    return never if answers == {False} else not never and bool(_THE_FAULT_AGAIN.search(said))


def own_request(text: str) -> str | None:
    """The words that say the request is the caller's own, unless somebody else is mentioned."""
    said = " ".join(pieces(text))
    found = _JUST_ME.fullmatch(said)
    if found is None and not _SOMEBODY.search(said):
        found = _OWN_REQUEST.search(said)
        if found is None and not _FOR_A_NAME.search(said):
            found = _OWN.search(said)
    return found.group() if found else None


def speaks_to(slot: Slot, text: str, today: date | None = None) -> bool:
    """Whether unclear words still say something about the detail.

    A less likely guess must not then settle it: "just me" cannot override "not just me".
    """
    said = " ".join(pieces(text))
    if _RULES_OUT.search(said) or (slot in _NUMBERED and mentions_number(said)):
        return True
    if slot is Slot.DEADLINE and names_another_day(written_out(text), today):
        return True
    return slot is Slot.WORKED_BEFORE and bool((_YES | _NO | _ABOUT_BEFORE) & set(said.split()))
