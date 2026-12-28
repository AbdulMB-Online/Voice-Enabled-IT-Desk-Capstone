"""The migration waves an incident's text names (DESK-ACCESS-2026 section 4).

Triage and the Critic both read them, each from the incidents it loaded itself.
"""

import re

_WAVE = re.compile(r"\bwaves?\b", re.IGNORECASE)
_NUMBERS = re.compile(r"\s+(\d+(?:\s*,\s*\d+)*\s*,?\s*(?:and|&)\s+\d+|\d+)")
# Says the list has no end.
_OPEN_ENDED = re.compile(
    r"\s*(?:\+|(?:onwards?|upwards?|(?:and|or)\s+(?:later|above|after|higher|earlier|before|below))\b)",
    re.IGNORECASE,
)
# After a list of several, only punctuation or the end shows that its last number is a wave
# and not a count, as in "wave 2 and 12 members".
_LIST_ENDS = re.compile(r"\s*(?:[.,:;!?()\u2013\u2014-]|$)")
_SENTENCE_END = re.compile(r"[.!?;]+")
# A sentence that leaves a wave out must not be read as covering it.
_LEFT_OUT = re.compile(
    r"\b(?:not|no|never|except|excluding|excluded|unaffected|without|other than)\b|n't\b",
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
    waves: set[int] = set()
    outside: list[str] = []  # what follows each list, up to the next one
    end: int | None = None
    for mention in _WAVE.finditer(text):
        listed = _NUMBERS.match(text, mention.end())
        if listed is None or _OPEN_ENDED.match(text, listed.end()):
            return None
        if not listed[1].isdigit() and not _LIST_ENDS.match(text, listed.end()):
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
