"""How a self-help step went, from what the caller says about it (VOI-23).

Rules read a plain answer. Anything else is UNCLEAR, and a model may read it. "Fixed" is held to
more than the rest: every word has to be known, and no guess may deny or doubt it. It writes
nothing by itself, because the caller still has to agree to the record.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from deskagent.contracts import HeardText
from deskagent.domain.conversation.numbers import pieces


class StepWent(StrEnum):
    FIXED = "fixed"
    STILL_FAILING = "still_failing"
    COULD_NOT = "could_not"  # they cannot find it, or may not do it
    REFUSED = "refused"  # they do not want to
    NOT_SAID = "not_said"  # "okay", "done", "one moment": nothing about the problem
    UNCLEAR = "unclear"


@dataclass(frozen=True)
class StepAnswer:
    went: StepWent
    more: bool = False  # other words were said too, which may change a detail


_NOT = (
    r"(?:not|isnt|arent|wasnt|doesnt|dont|didnt|wont|cant|cannot|couldnt|hasnt|havent|never"
    r"|nothing|no longer)"
)
# Said of a step that is still under way, not of the problem.
_UNDER_WAY = re.compile(
    r"\bstill (?:trying|waiting|loading|restarting|installing|updating|on it"
    r"|looking|going)\b|\bim still doing (?:it|that)\b|\bnot yet\b"
    r"|\b(?:havent|not) (?:done|tried)(?: (?:it|that|this))?(?: yet)?\b"
    rf"|\b{_NOT} (?:finished|started)(?: yet)?\b"
    r"|\b(?:one|a|just a) (?:moment|minute|second|sec)\b|\b(?:hang|hold) on\b"
    r"|\blet me (?:try|see|check|do (?:it|that))\b|\bwait\b"
)
_FAILING = re.compile(
    rf"\b{_NOT}(?! (?:\w+ )?(?:sure|certain)\b)(?: \w+){{0,2}}"
    r" (?:work\w*|help\w*|fix\w*|solv\w*|sort\w*|resolv\w*|chang\w*|differen\w*|improv\w*|gone)\b"
    r"(?: (?:it|anything|a thing|at all))*"
    r"|\bno (?:difference|change|luck|good|improvement)\b"
    r"|\b(?:the )?same (?:thing|problem|issue|error|fault|trouble)\b|\bthe same\b"
    r"|\b(?:it |i )?(?:keeps?|keep) \w+ing\b|\bbroken\b"
    r"|\b(?:it|that|this) (?:didnt|hasnt) (?:do|done) (?:it|the trick|anything)\b"
    r"|\bstopped working\b|\b(?:happening|happened|doing it|gone wrong) again\b"
    # All of the answer to "does it work now?"
    r"|\b(?:it|that) (?:doesnt|does not|isnt|is not|hasnt)(?: now)?$|\bits not(?: now)?$"
    r"|\bstill (?:cant|cannot|wont|doesnt|isnt|not|no)\b(?: \w+){0,4}"
    r"|\bstill (?!work|fixed|sorted)\w+(?: (?:it|that|this|the same))?"
)
# "No, it's back": after a fix, that is the problem. Without the "no" it may be the service.
_CAME_BACK = re.compile(
    r"\b(?:no|nope|nah)\b.*\b(?:it|its|that|thats|problems?|fault|error)"
    r"(?: (?:is|has|just|came|come|coming))* back\b(?! (?:to|up|on|working|online))"
)
_WORKS = re.compile(
    r"\b(?:it|that|this|everything|all)(?:s| is| has| now)? (?:just |now )?"
    r"(?:working|works|fixed|sorted|solved)\b"
    r"|\b(?:working|works|fixed|sorted|solved)\b"
    r"|\b(?:that|this|which) (?:has |just )?(?:did|done) (?:it|the trick)\b"
    r"|\b(?:it|that) does(?: now)?$"
)
# "It is not happening again" denies the fault, so it is no failure. Nor is it a plain success.
_FAULT_DENIED = re.compile(
    rf"\b{_NOT}(?: \w+)? broken\b"
    rf"|\b(?:{_NOT}|no (?:errors?|problems?|issues?|faults?|trouble))"
    r"(?: (?:been|even|really|actually|now|just|getting|seeing|got|had))*"
    r" (?:happening|happened|doing it|gone wrong|stopped working|keeps?|still|(?:the )?same)\b"
)
_ASKS = re.compile(
    r"^(?:(?:sorry|um|uh|er|so|and|okay|ok|well) )*"
    r"(?:is|are|does|do|did|has|have|should|can|could|will|would) (?:it|that|this|you|i)\b"
)
_YES = re.compile(r"\b(?:yes|yeah|yep|yup|definitely|absolutely|correct)\b")
_NO = re.compile(r"\b(?:no|nope|nah)\b")
_COULD_NOT = re.compile(
    r"\b(?:cant|cannot|couldnt|not able to|unable to) "
    r"(?:find|locate|do (?:that|this|it|the step))\b"
    r"|\bnot (?:allowed|permitted)\b"
    r"|\b(?:dont|do not|havent) (?:have|got|know)(?: got)?(?: the| any| an)?"
    r" (?:admin\w*|rights|permissions?|how|where)\b"
)
_REFUSED = re.compile(
    r"\b(?:dont|do not) want to\b|\brather not\b"
    r"|\b(?:wont|will not|not) (?:do|doing|be doing) (?:that|this|it)\b"
)
# "I still can't find that" is about the step. "I still can't find my files" may be the problem.
_STEP_STILL_NOT_DONE = re.compile(rf"\bstill (?={_COULD_NOT.pattern}|{_REFUSED.pattern})")
_STILL_CANNOT_FIND = re.compile(
    r"\bstill (?:cant|cannot|couldnt|not able to|unable to) (?:find|locate)"
    r" (?!(?:that|this|it|the step)\b)\w"
)
# They want no more steps, whatever they say of the problem.
_ENOUGH = re.compile(
    r"\bstop\b|\bno more\b|\b(?:had|thats) enough\b|\bgive up\b|\b(?:leave|forget) (?:it|that)\b"
    r"|\b(?:a|real) (?:person|human)\b"
)
_DOUBT = re.compile(
    r"\bnot (?:\w+ )?(?:sure|certain)\b|\b(?:dont|do not) (?:\w+ )?know\b"
    r"|\b(?:but|think|guess|seems?|seemed|might|may|maybe|perhaps|probably|bit|slightly|sort of"
    r"|kind of|almost|nearly|partly|sometimes|slow|slower|better|worse|until|unless|except|if"
    r"|mostly|only|before|what|which|where|why|how (?:do|does|can|should))\b"
)
# Words that say nothing about the problem, alone or beside a plain answer.
_FILLER = frozenset(
    {"please", "thanks", "thank", "you", "cheers", "sorry", "um", "uh", "er", "oh", "ah", "well"}
    | {"ok", "okay", "alright", "right"}
    | {"so", "very", "much", "i", "it", "its", "is", "that", "thats", "this", "the", "a", "and"}
    | {"now", "again", "all", "for", "me", "im", "just", "has", "been", "really", "actually"}
)
# Alone these may mean that it works, or only that the step was heard.
_PLEASED = frozenset({"fine", "great", "good", "perfect", "lovely", "brilliant", "excellent"})
# "Yes please" and "yes that's fine" agree to try the step.
_WILLING = frozenset({"please", "fine"})
# "I did that" is about the step.
_ABOUT_THE_STEP = frozenset({"done", "did", "do", "ive", "have", "finished", "tried", "opened"})

_OTHER_PEOPLE = (
    r"(?:others?|colleagues?|coworkers?|everyone|everybody|people|team|neighbou?r|someone else"
    r"|somebody else)"
)
_OTHERS_HAVE_IT = re.compile(
    r"\b(?:not|isnt) (?:just|only) me\b"
    rf"|\b{_OTHER_PEOPLE}\b(?: \w+){{0,6}} (?:have|has|having|got|get|gets|getting|see|seeing)"
    r" (?:exactly )?(?:it|this|the same|that)\b"
)
_ONLY_THE_CALLER = re.compile(
    r"\b(?:nobody|no one|none|fine|ok|okay|unaffected|dont|doesnt|havent|hasnt|arent)\b"
)


def how_it_went(
    utterances: Sequence[Sequence[HeardText]], service: frozenset[str] = frozenset()
) -> StepAnswer:
    """`service` holds the words of its name, which a caller may say again with an answer."""
    answers = [_of_guesses(guesses, service) for guesses in utterances]
    told = [answer for answer in answers if answer.went is not StepWent.NOT_SAID]
    if not told:
        return StepAnswer(StepWent.NOT_SAID)
    if all(answer.went is StepWent.FIXED for answer in told) and _is_under_way(utterances):
        return StepAnswer(StepWent.NOT_SAID)  # "yes", a pause, "I haven't tried it yet"
    more = any(answer.more for answer in told)
    if len({answer.went for answer in told}) > 1:
        return StepAnswer(StepWent.UNCLEAR, more=True)
    return StepAnswer(told[0].went, more)


def against_a_fix(utterances: Sequence[Sequence[HeardText]]) -> bool:
    """Whether any guess at any of it denies or doubts that the problem is gone."""
    return any(_against(_said(guess)) for guesses in utterances for guess in guesses)


def says_it_fails(utterances: Sequence[Sequence[HeardText]]) -> bool:
    """Whether they say, once it seemed fixed, that the problem is there, and would go on with the
    steps. A bare "no" may be to something else."""
    likeliest = [_said(_likeliest(guesses)) for guesses in utterances]
    if any(_ENOUGH.search(said) for said in likeliest):
        return False
    if any(_CAME_BACK.search(said) for said in likeliest):
        every = (_said(guess) for guesses in utterances for guess in guesses)
        return not any(_against_going_on(said) for said in every)
    failing = any(_FAILING.search(said) for said in likeliest)
    return failing and how_it_went(utterances).went is StepWent.STILL_FAILING


def others_have_it(utterances: Sequence[Sequence[HeardText]]) -> bool:
    """Whether the likeliest guess says that more people than the caller are affected."""
    for guesses in utterances:
        said = _said(_likeliest(guesses))
        found = _OTHERS_HAVE_IT.search(said)
        if found is not None and _ONLY_THE_CALLER.search(said) is None:
            return True
    return False


def _is_under_way(utterances: Sequence[Sequence[HeardText]]) -> bool:
    """Whether any guess at any of it says that the step is not finished."""
    return any(_UNDER_WAY.search(_said(guess)) for guesses in utterances for guess in guesses)


def _of_guesses(guesses: Sequence[HeardText], service: frozenset[str]) -> StepAnswer:
    """What the likeliest guess says, unless another guess goes against it."""
    best = _likeliest(guesses)
    answer = _read(_said(best), service)
    others = [guess for guess in guesses if guess is not best]
    if answer.went is StepWent.FIXED:
        disagree = against_a_fix([others])
    else:
        disagree = any(_read(_said(o), service).went is StepWent.FIXED for o in others)
    return StepAnswer(StepWent.UNCLEAR, more=True) if disagree else answer


def _read(said: str, service: frozenset[str]) -> StepAnswer:
    rest = _UNDER_WAY.sub(" ", said)
    under_way = rest != said
    before = _STEP_STILL_NOT_DONE.sub(" ", rest)
    rest = _FAILING.sub(" ", before)
    failing = rest != before
    could_not, refused = _COULD_NOT.search(said), _REFUSED.search(said)
    works = _WORKS.search(rest) or (_YES.search(rest) and not _WILLING & set(said.split()))
    denied = _NO.search(rest) is not None
    left = set(_NO.sub(" ", _YES.sub(" ", _WORKS.sub(" ", rest))).split()) - _FILLER - service
    pleased, left = bool(left & _PLEASED), left - _PLEASED
    if _ASKS.search(said) or _FAULT_DENIED.search(said):
        return StepAnswer(StepWent.UNCLEAR, more=True)
    not_done = could_not or refused
    if (works and (failing or denied or not_done)) or (failing and not_done):
        return StepAnswer(StepWent.UNCLEAR, more=True)
    if _STILL_CANNOT_FIND.search(said):
        return StepAnswer(StepWent.UNCLEAR, more=True)
    if could_not:
        return StepAnswer(StepWent.COULD_NOT, more=True)
    if refused:
        return StepAnswer(StepWent.REFUSED, more=True)
    if _DOUBT.search(rest):
        return StepAnswer(StepWent.UNCLEAR, more=True)
    if failing:
        return StepAnswer(StepWent.STILL_FAILING, more=bool(left))
    if under_way or (left and left <= _ABOUT_THE_STEP):
        return StepAnswer(StepWent.NOT_SAID)
    if left or ((pleased or _YES.search(rest)) and not works):
        return StepAnswer(StepWent.UNCLEAR, more=True)
    if works:
        return StepAnswer(StepWent.FIXED)
    return StepAnswer(StepWent.STILL_FAILING if denied else StepWent.NOT_SAID)


def _against(said: str) -> bool:
    return any(sign.search(said) for sign in (_FAILING, _NO, _DOUBT, _COULD_NOT, _REFUSED)) or bool(
        re.search(rf"\b{_NOT}\b", said)
    )


def _against_going_on(said: str) -> bool:
    """Whether it takes back, doubts or refuses what "no, it's back" would lead to: more steps."""
    if any(sign.search(said) for sign in (_FAULT_DENIED, _COULD_NOT, _REFUSED)):
        return True
    rest = _FAILING.sub(" ", said)
    return any(sign.search(rest) for sign in (_WORKS, _YES, _DOUBT))


def _likeliest(guesses: Sequence[HeardText]) -> HeardText:
    return max(guesses, key=lambda guess: guess.confidence)


def _said(guess: HeardText) -> str:
    return " ".join(pieces(guess.text))
