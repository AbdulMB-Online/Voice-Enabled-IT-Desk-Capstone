"""The migration waves an incident's text names (DESK-ACCESS-2026 section 4).

Triage and the Critic both read them, each from the incidents it loaded itself.
"""

import re

_WAVE = re.compile(r"\bwaves?\b", re.IGNORECASE)
_NUMBERS = re.compile(r"\s+(\d+(?:\s*,\s*\d+)*\s*,?\s*(?:and|&)\s+\d+|\d+)")
# Says the list has no end.
_OPEN_ENDED = re.compile(
    r"\s*(?:\+|(?:onwards?|upwards?"
    r"|(?:and|or)\s+(?:later|above|after|higher|earlier|before|below|beyond))\b)",
    re.IGNORECASE,
)
# A range word ahead of the wave, in the same clause, takes in waves that are not named.
# "After wave 5" is how the incidents say what happened, so "after" is not one.
_RANGE_BEFORE = re.compile(
    r"\b(?:up\s+to|through|thru|before|until|till|below|beyond|above|from|since|prior\s+to)\b"
    r"(?:\s+[\w-]+){0,4}?\s+waves?\b",
    re.IGNORECASE,
)
# Punctuation or the end shows that the list is over.
_LIST_ENDS = re.compile(r"\s*(?:[.,:;!?()\u2013\u2014-]|$)")
# After one number, a word that may carry the list on: "wave 2 and the fifth", "2 as well as 5".
# Any other word says what happened to that wave: "wave 4 lost access".
_CARRIES_ON = re.compile(
    r"\s+(?:and|or|plus|to|through|thru|as|along|then|also|with|&)(?:\b|(?=\s))", re.IGNORECASE
)
_SENTENCE_END = re.compile(r"[.!?;]+")
# A sentence that leaves a wave out must not be read as covering it. What went wrong is often
# said with a "not" as well ("memberships not carried over"), and that leaves none out. So only
# words that clear a wave count, and a "not" that comes just before the wave.
_LEFT_OUT = re.compile(
    r"\b(?:except|excluding|excluded|unaffected|other\s+than|apart\s+from|no\s+impact)\b"
    r"|(?:\b(?:not|never)|n't)\s+(?:(?:been|being|be|yet|in)\s+){0,2}"
    r"(?:affected|impacted|included|involved|covered|scope|part)\b"
    r"|\b(?:is|are|was|were)\s+(?:fine|ok|okay|normal)\b"
    r"|(?:\b(?:not|no|never)|n't)(?:\s+[\w-]+){0,3}?\s+waves?\b",
    re.IGNORECASE,
)
# A number in figures or in words, as a count or a place in a list.
_A_NUMBER = re.compile(
    r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
    r"|(?:thir|four|fif|six|seven|eight|nine)teen(?:th)?|twenty|twentieth"
    r"|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth)\b",
    re.IGNORECASE,
)


def waves_named(text: str) -> frozenset[int] | None:
    """The migration waves a text names, or None when it speaks of one we cannot read.

    Any other number after the first list could be one more wave, however it is joined on.
    """
    if any(_WAVE.search(part) and _LEFT_OUT.search(part) for part in _SENTENCE_END.split(text)):
        return None
    if _RANGE_BEFORE.search(text):
        return None
    waves: set[int] = set()
    outside: list[str] = []  # what follows each list, up to the next one
    end: int | None = None
    for mention in _WAVE.finditer(text):
        listed = _NUMBERS.match(text, mention.end())
        if listed is None or _OPEN_ENDED.match(text, listed.end()):
            return None
        if not _LIST_ENDS.match(text, listed.end()):
            # Words follow. After several numbers the last may be a count ("2 and 12 members").
            several = len(re.findall(r"\d+", listed[1])) > 1
            if several or _CARRIES_ON.match(text, listed.end()):
                return None
        if end is not None:
            outside.append(text[end : mention.start()])
        end = listed.end()
        waves.update(int(number) for number in re.findall(r"\d+", listed[1]))
    if end is not None:
        outside.append(text[end:])
    if any(_A_NUMBER.search(part) for part in outside):
        return None
    return frozenset(waves)
