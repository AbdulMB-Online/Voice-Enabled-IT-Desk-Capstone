"""Takes passwords and codes out of what the caller said, before a model or a log sees it.

A number filter cannot find a password made of letters, and a model could repeat one in other
words. So once a sentence mentions a credential, only ordinary words pass, and whatever
follows "my password is" is withheld even if it is ordinary. A number passes only when the
words around it say what else it is, such as "ticket IT 1289" or "seven of us".
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from itertools import pairwise
from types import MappingProxyType

from deskagent.contracts import HeardEvent
from deskagent.guardrails.injection import Attempt, InjectionSigns, attempts_in
from deskagent.guardrails.numbers import (
    DIGIT_WORDS,
    LARGER_WORDS,
    ORDINARY_ALONE,
    number_groups,
    plain,
)
from deskagent.guardrails.ordinary_words import ORDINARY_WORDS

WITHHELD = "[withheld]"

_WORDS = re.compile(r"[^\W_]+(?:'[^\W_]+)*|[:=]")
_CREDENTIALS = frozenset(
    [
        "password",
        "passwords",
        "passcode",
        "passcodes",
        "passphrase",
        "pin",
        "otp",
        "code",
        "codes",
        "token",
        "secret",
        "credential",
        "credentials",
    ]
)
# "error code 500" describes a fault.
_NOT_A_CREDENTIAL_AFTER = frozenset({"error", "status", "fault", "exit", "stop"})
# Words that name a secret only after the right word: "pass word", "recovery key". On their own
# they are ordinary, as in "the enter key".
_RECOVERY_NOUNS = frozenset(["key", "keys", "phrase", "phrases", "words", "answer", "answers"])
_SECOND_HALVES = MappingProxyType(
    {
        "pass": frozenset({"word", "words", "phrase"}),
        "recovery": _RECOVERY_NOUNS,
        "backup": _RECOVERY_NOUNS,
        "security": _RECOVERY_NOUNS,
        "seed": _RECOVERY_NOUNS,
    }
)
# "I have a security question" is ordinary. The answer to one is the secret.
_ANSWERS = frozenset(["answer", "answers"])
_QUESTION_KINDS = frozenset(["security", "recovery"])
_QUESTIONS = frozenset(["question", "questions"])
_GIVES_A_VALUE = frozenset({"is", "was", "are", "were", "equals", "reads", "says", ":", "="})
_ENDS_THE_THOUGHT = frozenset({"and", "but", "so", "because", "or", "when", "if"})
# After "my password is", these describe it and give nothing away.
_DESCRIBES = frozenset(
    [
        "not",
        "wrong",
        "expired",
        "locked",
        "being",
        "still",
        "no",
        "never",
        "always",
        "lost",
        "gone",
        "changed",
        "needed",
        "working",
        "for",
        "from",
        "about",
        "in",
        "on",
    ]
)

_LABELS = frozenset({"ticket", "incident", "employee"})
_AFTER_A_LABEL = frozenset({"it", "inc", "number", "reference", "is", "was"})
_COUNTED = frozenset(
    {"people", "others", "colleagues", "users", "minute", "minutes", "hour", "hours", "days"}
)


@dataclass(frozen=True)
class Screened:
    """What may be passed on, and what must never come back out."""

    texts: tuple[str, ...]
    found: bool = False
    numbers: tuple[str, ...] = field(default=(), repr=False)
    words: tuple[str, ...] = field(default=(), repr=False)
    attempts: frozenset[Attempt] = frozenset()  # orders to the desk, found in the raw words


@dataclass(frozen=True)
class ScreenedEvents:
    """The same, for everything the caller did in one turn."""

    events: tuple[HeardEvent, ...]
    numbers: tuple[str, ...] = field(default=(), repr=False)
    words: tuple[str, ...] = field(default=(), repr=False)
    attempts: frozenset[Attempt] = frozenset()


class CallerScreen:
    """One per call, because a caller may pause between "my password is" and the password."""

    def __init__(self, injection: InjectionSigns | None = None) -> None:
        self._value_comes_next = False
        self._injection = injection

    def screen(self, hypotheses: Sequence[str]) -> Screened:
        """Takes every version the recognizer offered. A credential in one screens them all.

        Orders to the desk are looked for first, because "ignore" may be withheld.
        """
        signs = self._injection
        found = [attempts_in(text, signs) for text in hypotheses] if signs is not None else []
        return replace(self._screened(hypotheses), attempts=frozenset[Attempt]().union(*found))

    def _screened(self, hypotheses: Sequence[str]) -> Screened:
        said = [_WORDS.findall(plain(text).replace("\u2019", "'")) for text in hypotheses]
        everything = self._value_comes_next
        self._value_comes_next = any(_value_starts(words) == len(words) for words in said)
        if not everything and not any(_mentions(words) for words in said):
            return Screened(tuple(hypotheses))
        texts: list[str] = []
        numbers: list[str] = []
        suspects: list[str] = []
        for words in said:
            found = 0 if everything else _value_starts(words)
            starts = len(words) if found is None else found
            explained = _explained_numbers(words[:starts])
            texts.append(_masked(words, starts, explained))
            numbers += _numbers_except(words, explained)
            suspects += _suspects(words[starts:])
        return Screened(
            tuple(texts), True, tuple(dict.fromkeys(numbers)), tuple(dict.fromkeys(suspects))
        )


def _bare(word: str) -> str:
    return word.removesuffix("'s")


def _asks_a_secret_question(words: list[str]) -> bool:
    return any(
        first in _QUESTION_KINDS and _bare(second) in _QUESTIONS
        for first, second in pairwise(words)
    )


def _credential_at(words: list[str], place: int) -> bool:
    before = words[place - 1] if place else ""
    word = _bare(words[place])
    if word in _SECOND_HALVES.get(before, frozenset()):
        return True
    if word in _ANSWERS and _asks_a_secret_question(words):
        return True
    return word in _CREDENTIALS and before not in _NOT_A_CREDENTIAL_AFTER


def _mentions(words: list[str]) -> bool:
    return any(_credential_at(words, place) for place in range(len(words)))


def _value_starts(words: list[str]) -> int | None:
    """Where the value begins after "my password is". Past the end if it was not said yet."""
    about_a_credential = False
    for place, word in enumerate(words):
        gives = word in _GIVES_A_VALUE
        if _credential_at(words, place):
            about_a_credential = True
            gives = word.endswith("'s")
        elif word in _ENDS_THE_THOUGHT:
            about_a_credential = False
        if about_a_credential and gives:
            following = words[place + 1 : place + 2]
            if following and following[0] in _DESCRIBES:
                about_a_credential = False
            else:
                return place + 1
    return None


def _is_number(word: str) -> bool:
    return word in DIGIT_WORDS or word in LARGER_WORDS or any(map(str.isdecimal, word))


def _explained_numbers(words: list[str]) -> frozenset[int]:
    """Where the numbers are that the words around them account for."""
    explained: set[int] = set()
    start = 0
    while start < len(words):
        end = start
        while end < len(words) and _is_number(words[end]):
            end += 1
        alone = end - start == 1 and words[start] in ORDINARY_ALONE
        two_factor = words[start:end] == ["two"] and words[end : end + 1] == ["factor"]
        if alone or two_factor or _has_label(words[:start]) or _is_a_count(words[end:]):
            explained.update(range(start, end))
        start = end + 1
    return frozenset(explained)


def _has_label(before: list[str]) -> bool:
    for word in reversed(before):
        if word not in _AFTER_A_LABEL:
            return word in _LABELS
    return False


def _is_a_count(after: list[str]) -> bool:
    return after[:1] != [] and (after[0] in _COUNTED or after[:2] in (["of", "us"], ["of", "them"]))


def _numbers_except(words: list[str], explained: frozenset[int]) -> list[str]:
    # An explained number still separates the ones on either side of it.
    rest = " ".join("x" if place in explained else word for place, word in enumerate(words))
    return [group.joined for group in number_groups(rest)]


def _masked(words: list[str], value_starts: int, explained: frozenset[int]) -> str:
    kept: list[str] = []
    for place, word in enumerate(words):
        if word in (":", "="):
            continue
        ordinary = place in explained or not {word, _bare(word)}.isdisjoint(ORDINARY_WORDS)
        shown = word if ordinary and place < value_starts else WITHHELD
        if shown != WITHHELD or kept[-1:] != [WITHHELD]:
            kept.append(shown)
    return " ".join(kept)


def _suspects(value: list[str]) -> list[str]:
    """The value run together, and each unusual word in it."""
    words = [word.replace("'", "") for word in value if word not in (":", "=")]
    if not words:
        return []
    # Not the digits of a code one by one: "two" would then hide the caller's own number.
    unusual = (word for word in words if word not in ORDINARY_WORDS and not _only_a_number(word))
    return ["".join(words), *unusual]


def _only_a_number(word: str) -> bool:
    return word in DIGIT_WORDS or word in LARGER_WORDS or word.isdecimal()
