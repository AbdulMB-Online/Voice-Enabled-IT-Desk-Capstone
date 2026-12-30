"""Whether a reply is a yes, a no, or neither (VOI-14).

Rules decide this, never a model. A yes is a yes only when nothing else was said with it, so a
condition or a change ("yes, but contributor") is never taken as one. A no writes nothing, so
it may be read more freely. So may a yes to a read-back, with `nothing_against`.
"""

import re
from collections.abc import Sequence
from enum import StrEnum

from deskagent.contracts import HeardText
from deskagent.domain.conversation.numbers import NUMBER_WORDS, pieces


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

# Any of these in a reply means that it may not be a yes. They are the words that deny, doubt,
# ask, set a condition, correct, bring news, or ask us to wait or to say it differently. They
# are not phrases for one answer.
_OBJECTING = frozenset(
    {"no", "nope", "nah", "not", "nor", "never", "none", "nothing", "nobody", "neither", "cannot"}
    | {"dont", "doesnt", "didnt", "isnt", "arent", "wasnt", "werent", "aint", "cant", "couldnt"}
    | {"wont", "wouldnt", "shouldnt", "hasnt", "havent", "hadnt", "without", "hardly"}
    | {"what", "whats", "who", "whos", "whose", "which", "when", "where", "why", "how"}
    | {"pardon", "repeat", "again", "hello", "hi", "hey", "huh", "eh"}
    | {"maybe", "perhaps", "probably", "possibly", "might", "may", "think", "guess", "suppose"}
    | {"unsure", "doubt", "wonder", "sorry", "hmm"}
    | {"but", "if", "unless", "except", "although", "though", "or", "than", "until", "only"}
    | {"almost", "nearly", "close", "partly", "half", "should", "supposed", "used"}
    | {"wrong", "incorrect", "mistake", "false", "change", "changed", "meant", "mean", "instead"}
    | {"rather", "actually", "other", "another", "different", "else", "also", "and"}
    | {"wait", "hang", "hold", "stop", "cancel", "forget", "leave", "need", "want", "help"}
    | {"moment", "minute", "second", "sec", "slow", "slower", "slowly", "fast", "faster"}
    | {"loud", "louder", "quiet", "quieter", "speak", "say", "said", "hear", "heard", "catch"}
    | {"caught", "line", "signal", "connection"}
    | {"i", "im", "ive", "id", "ill", "me", "my", "mine", "we", "our", "us", "he", "she", "they"}
    | {"withheld", "something"}
    | NUMBER_WORDS - {"one", "oh"}  # "that is the one"
)
_ASKING = re.compile(
    r"(?:is|are|was|were|do|does|did|can|could|will|would|have|has) (?:it|that|this|you|there)\b"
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


def nothing_against(utterances: Sequence[Sequence[HeardText]], longest: int) -> bool:
    """Whether a short reply could be a yes in words that no rule knows.

    Good enough for a detail that was read back, never for a write. People agree in endless
    ways, but object, ask and correct with a small set of words, so those are looked for.
    """
    guesses = [guess for each in utterances for guess in each]
    # A reply in two utterances is as long as both, each by its longest guess.
    words = sum(max(len(pieces(guess.text)) for guess in each) for each in utterances if each)
    free = all(_free_of_objections(guess.text, longest) for guess in guesses)
    return bool(guesses) and free and words <= longest


def nothing_says_no(utterances: Sequence[Sequence[HeardText]]) -> bool:
    """Whether no guess at all turns something down, doubts, or holds a number.

    What code checks before it takes a model's word that a reply agrees (VOI-34).
    """
    heard = [" ".join(pieces(guess.text)) for each in utterances for guess in each]
    return bool(heard) and not any(map(_goes_against, heard))


def _goes_against(said: str) -> bool:
    words = set(said.split())
    return (
        any(rule.search(said) for rule in (_NO, _DOUBT, _ANOTHER))
        or bool(words & (NUMBER_WORDS - {"one", "oh"}))
        or any(word.isdecimal() for word in words)
    )


def _free_of_objections(text: str, longest: int) -> bool:
    said = pieces(text)
    return (
        len(said) <= longest
        and bool(set(said) - _FILLER)  # "okay" may only mean that they heard it
        and not set(said) & _OBJECTING
        and not any(word.isdecimal() for word in said)
        and _ASKING.match(" ".join(said)) is None
    )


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
