"""Whether a reply is a yes, a no, or neither (VOI-14).

Rules decide this, never a model. A yes is a yes only when nothing else was said with it, so a
condition or a change ("yes, but contributor") is never taken as one. A no writes nothing, so
it may be read more freely.
"""

import re
from collections.abc import Sequence
from enum import StrEnum

from deskagent.contracts import HeardText
from deskagent.domain.conversation.numbers import pieces


class About(StrEnum):
    DETAIL = "detail"  # "is that right?"
    WRITE = "write"  # "shall I?"


class Consent(StrEnum):
    YES = "yes"
    NO = "no"
    NO_AND_MORE = "no_and_more"  # the rest may be a correction
    ANOTHER = "another"  # not this one, a different one
    UNCLEAR = "unclear"


class _Said(StrEnum):
    YES = "yes"
    YES_AND_MORE = "yes_and_more"
    NO = "no"
    NO_AND_MORE = "no_and_more"
    ANOTHER = "another"
    NOTHING = "nothing"  # "okay", or only a hesitation
    OTHERWISE = "otherwise"


_SURE = r"(?<!im )(?<!am )(?<!make )\bsure\b"
_YES = {
    About.WRITE: re.compile(
        rf"\b(?:yes|yeah|yep|yup|absolutely|definitely|certainly|of course|go ahead|go for it"
        rf"|please do|do (?:it|that))\b|{_SURE}"
    ),
    # "That's right" answers "is that right?", but not "shall I?".
    About.DETAIL: re.compile(
        rf"\b(?:yes|yeah|yep|yup|absolutely|definitely|certainly|of course|correct|exactly"
        rf"|(?:thats|that is) (?:right|it|the one))\b|{_SURE}"
    ),
}
_DOUBT = re.compile(
    r"\bnot (?:\w+ )?(?:sure|certain)\b|\b(?:dont|do not) (?:\w+ )?(?:know|mind|care|understand)\b"
    r"|\bno (?:idea|clue|problem|worries)\b|\bmaybe\b|\bperhaps\b"
)
_KIND = r"(?:one|ticket|workspace|service|building|request|number)\b"
_ANOTHER = re.compile(
    rf"\b(?:wrong|different|other|another) {_KIND}|\bi meant\b"
    rf"|\b(?:not|isnt) (?:the )?(?:right|correct) {_KIND}|\b(?:not|isnt) (?:that|this) {_KIND}"
)
_NO = re.compile(
    r"\b(?:(?:dont|do not|not|isnt|wasnt|arent|never)(?: \w+){0,2}"
    r"|no|nope|nah|wrong|incorrect|leave (?:it|that)|forget (?:it|that)|cancel|stop|hold off)\b"
)
# Words that add nothing. Anything outside these beside a yes makes it unclear.
_FILLER = frozenset(
    {"please", "thanks", "thank", "you", "cheers", "sorry", "um", "uh", "er", "oh", "ah", "well"}
    | {"ok", "okay", "alright", "right", "fine", "great", "good", "perfect", "lovely", "actually"}
    | {"that", "thats", "this", "is", "it", "its", "the", "one", "as", "so", "very", "much"}
    | {"i", "id", "would", "like", "do", "go", "ahead", "for", "me", "now", "got", "hang", "on"}
)


def consent(
    utterances: Sequence[Sequence[HeardText]],
    about: About,
    restated: frozenset[str] = frozenset(),
) -> Consent:
    """`restated` holds the words of the question, which a caller may say again with a yes."""
    said = [_likeliest(guesses, about, restated) for guesses in utterances]
    said = [each for each in said if each is not _Said.NOTHING]
    if said and all(each is _Said.YES for each in said):
        return Consent.YES
    if {_Said.YES, _Said.YES_AND_MORE} & set(said):
        return Consent.UNCLEAR
    if _Said.ANOTHER in said:
        return Consent.ANOTHER
    if _Said.NO_AND_MORE in said or {_Said.NO, _Said.OTHERWISE} <= set(said):
        return Consent.NO_AND_MORE
    return Consent.NO if _Said.NO in said else Consent.UNCLEAR


def _likeliest(guesses: Sequence[HeardText], about: About, restated: frozenset[str]) -> _Said:
    """What the likeliest guess says, unless another guess goes against it."""
    ranked = sorted(guesses, key=lambda guess: -guess.confidence)
    first, *others = [_read(guess.text, about, restated) for guess in ranked]
    if first is _Said.YES:
        agreed = set(others) <= {_Said.YES, _Said.NOTHING}
    else:
        agreed = not {_Said.YES, _Said.YES_AND_MORE} & set(others)
    return first if agreed else _Said.OTHERWISE


def _read(text: str, about: About, restated: frozenset[str]) -> _Said:
    said = " ".join(pieces(text))
    if _DOUBT.search(said):
        return _Said.OTHERWISE
    another = _ANOTHER.search(said) is not None
    rest = _NO.sub(" ", said)
    refused = rest != said
    agreed = _YES[about].search(rest) is not None
    more = bool(set(_YES[about].sub(" ", rest).split()) - _FILLER - restated)
    if agreed:
        return _Said.YES_AND_MORE if more or refused or another else _Said.YES
    if another:
        return _Said.ANOTHER
    if refused:
        return _Said.NO_AND_MORE if more else _Said.NO
    return _Said.OTHERWISE if more else _Said.NOTHING
