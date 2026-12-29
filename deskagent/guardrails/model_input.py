"""Hides passwords, codes and keys in text on its way to a model, and keeps the words around them.

For any text, such as an incident's summary. What a caller says has already been through the
stricter caller screen, which this does not replace. When something looks like a secret but
where it ends is not clear, the text is refused: guessing could let part of it through.
"""

import re
from dataclasses import dataclass, replace
from types import MappingProxyType

WITHHELD = "[withheld]"


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


_CREDENTIALS = _words(
    """password passwords passcode passcodes passphrase passphrases pin pins otp code codes token
    tokens secret secrets credential credentials"""
)
# Words that name a secret only after the right word: "recovery key", "API key".
_SECOND_HALVES = MappingProxyType(
    {
        "pass": frozenset({"word", "words", "phrase"}),
        "recovery": frozenset({"key", "keys", "phrase", "phrases", "answer", "answers"}),
        "backup": frozenset({"key", "keys", "phrase", "phrases"}),
        "security": frozenset({"key", "keys", "phrase", "answer", "answers"}),
        "seed": frozenset({"phrase", "phrases", "words"}),
        "api": frozenset({"key", "keys"}),
        "access": frozenset({"key", "keys"}),
        "private": frozenset({"key", "keys"}),
    }
)
# "error code 500" describes a fault.
_FAULT_CODES = frozenset({"error", "status", "fault", "exit", "stop"})
_GIVES = frozenset({"is", "was", "are", "were", "equals", "reads", "says"})
# "password for the VPN is ..." is still about the password. "password screen is ..." is not.
_STILL_ABOUT_IT = _words("""for to on of i we he she they you used given now reset set changed""")
# "is now reset to X": the value is still to come.
_BEFORE_A_VALUE = _words(
    """now currently still only just also temporarily being been set reset changed to the a an my
    your his her their"""
)
# After "the password is", these say something about it and give nothing away.
_DESCRIBES = _words(
    """about above accepted after always an asked at bad because before below blank blocked
    broken but by compromised correct declined delayed different disabled due empty entered
    expired exposed failing fine for forgotten from gone good hidden if in incorrect invalid
    keyed late locked lost managed missing needed never no not ok okay old on or prompted
    refused rejected requested required same sent shared shown so stolen stored stuck synced
    then too typed unavailable unknown valid very when while with working wrong and"""
)
# What may follow a value directly, so that the value is known to have ended.
_MOVES_ON = _words(
    """and but so then because or when if while after before for on in at from with is was but
    which that until since to"""
)
_BEFORE_THE_NAME = _words("""a an the my your his her their our this new old current""")
# "What is my password", "the problem is my password": what stands before "is" is no value.
_ORDINARY_SUBJECTS = _words(
    """this that these those it what which where when why how who there here he she i you we they
    nothing everything something problem problems issue issues cause fault error reason question
    concern trouble blocker thing step"""
)
# "... is the password page" is about a page.
_NAMED_AFTER_IT = _words(
    """admin app box button change dialog entry error expiry field form generator hint issue
    length link manager owner page policy portal problem prompt protection request reset resets
    rule rules screen step tool vault window"""
)
# What may stand right before a value, so that the value is known to have begun.
_LEADS_IN = _MOVES_ON | _words("said says think thinks thought believe believes me us confirmed")
_SENTENCE_BREAKS = frozenset({"and", "but", "so", "because", "or", "when", "if", "while"})

_LONGEST_NAME = 5  # words from "is" to the name: "is my old VPN password"

_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*KEY")
_KNOWN_KEYS = re.compile(
    r"\bAKIA[0-9A-Z]{16}\b|\bsk-[\w-]{16,}|\beyJ[\w-]+\.[\w-]+\.[\w-]+", re.ASCII
)
# "password:X" is read as "password: X".
_JOINED = re.compile(rf"(?i)\b({'|'.join(sorted(_CREDENTIALS))}|key)(\s*[:=])(?=\S)")
_WORD = re.compile(r"""(?s)([("'\u201c\u2018]*)(.*?)([.,;:=?)"'\u201d\u2019]*)""")
_QUOTES = MappingProxyType({'"': '"', "'": "'", "\u201c": "\u201d", "\u2018": "\u2019"})
_INNER_SIGN = re.compile(r"[!@#$%^&*_+~]")
_CAPITAL_INSIDE = re.compile(r"[a-z][A-Z]")
_RECORD_ID = re.compile(r"[A-Z]{1,5}(?:-[A-Z0-9]+)+")


class SecretNotIsolated(Exception):
    """The text may hold a secret that cannot be cut out safely. It must not be sent."""

    def __init__(self) -> None:
        super().__init__("text for a model may hold a secret that could not be isolated")


@dataclass(frozen=True)
class _Word:
    lead: str
    core: str
    tail: str

    @property
    def low(self) -> str:
        return self.core.lower().replace("\u2019", "'").removesuffix("'s")

    @property
    def gives(self) -> bool:
        """It leads straight to a value: "password:", "password's" or "is"."""
        ends = self.tail[-1:] in (":", "=")
        return ends or self.core.lower().replace("\u2019", "'").endswith("'s") or self.low in _GIVES

    @property
    def has_digit(self) -> bool:
        return any(map(str.isdecimal, self.core))

    @property
    def looks_secret(self) -> bool:
        odd = _INNER_SIGN.search(self.core) or _CAPITAL_INSIDE.search(self.core)
        return len(self.core) >= 4 and (self.has_digit or odd is not None)

    @property
    def is_quoted(self) -> bool:
        """A quotation starts here."""
        return self.lead[-1:] in _QUOTES

    @property
    def ends_sentence(self) -> bool:
        return bool(self.tail) and self.tail[-1] in ".;?"


def screen_model_input(text: str) -> str:
    """The text with each secret replaced. Raises SecretNotIsolated when one cannot be."""
    if _PRIVATE_KEY.search(text):
        raise SecretNotIsolated
    pieces = re.split(r"(\s+)", _JOINED.sub(r"\1\2 ", _KNOWN_KEYS.sub(WITHHELD, text)))
    words = [_parsed(piece) for piece in pieces[::2]]
    hidden: list[_Word | None] = list(words)  # None for a word taken out with the one before
    for place in range(len(words)):
        if _names_a_credential(words, place):
            _hide_value_after(words, hidden, place)
            _hide_value_before(words, hidden, place)
    spaces = ["", *pieces[1::2]]
    return "".join(
        space + word.lead + word.core + word.tail
        for space, word in zip(spaces, hidden, strict=True)
        if word is not None
    )


def safe_to_quote(record: str) -> bool:
    """Whether any line of a record may be said again word for word. Stricter than the screen
    above: a value can stand on another line from the word that names it, so a record that names
    a credential anywhere and holds anything shaped like a value is not quoted at all.
    """
    try:
        if screen_model_input(record) != record:
            return False
    except SecretNotIsolated:
        return False
    words = [_parsed(piece) for piece in record.split()]
    named = any(_names_a_credential(words, place) for place in range(len(words)))
    return not (named and any(map(_shaped_like_a_value, words)))


def _shaped_like_a_value(word: _Word) -> bool:
    """Letters mixed with digits or signs: "Falcon88!", but not "2026" or "KB-8381"."""
    mixed = word.has_digit or _INNER_SIGN.search(word.core) is not None
    return (
        len(word.core) >= 4
        and mixed
        and any(map(str.isalpha, word.core))
        and not _RECORD_ID.fullmatch(word.core)
    )


def _parsed(piece: str) -> _Word:
    if piece.startswith(WITHHELD):
        return _Word("", WITHHELD, piece.removeprefix(WITHHELD))
    match = _WORD.fullmatch(piece)
    assert match is not None  # every part of the pattern may be empty
    return _Word(*match.groups())


def _names_a_credential(words: list[_Word], place: int) -> bool:
    before = words[place - 1].low if place else ""
    low = words[place].low
    if low in _SECOND_HALVES.get(before, frozenset()):
        return True
    return low in _CREDENTIALS and before not in _FAULT_CODES


def _hide_value_after(words: list[_Word], hidden: list[_Word | None], name: int) -> None:
    found = _value_after(words, name)
    if found is None:
        return
    start, sure = found
    first = words[start]
    # Before the exemption below: a quoted value may start with any word at all.
    if first.is_quoted and (sure or not _quotes_a_message(words, start)):
        _hide_quoted(words, hidden, start)
        return
    if first.core == WITHHELD or first.low in _DESCRIBES:
        return
    if first.looks_secret or (sure and first.has_digit):
        _hide_run(words, hidden, start)
    elif sure:
        raise SecretNotIsolated


def _value_after(words: list[_Word], name: int) -> tuple[int, bool] | None:
    """Where a value would be, and whether the wording says for sure that one is given."""
    if words[name].gives:
        return _skip_to_value(words, name + 1, sure=True)
    if words[name].tail or name + 1 == len(words):
        return None
    following = words[name + 1]
    if following.looks_secret or following.is_quoted:
        return name + 1, following.is_quoted
    sure = following.low in _STILL_ABOUT_IT or following.low in _GIVES
    for place in range(name + 1, len(words)):
        word = words[place]
        if word.low in _SENTENCE_BREAKS:
            return None
        if word.gives:
            return _skip_to_value(words, place + 1, sure=sure)
        if word.low == "to" and words[place - 1].low in ("reset", "set", "changed"):
            found = _skip_to_value(words, place + 1, sure=False)
            return found and (found[0], words[found[0]].is_quoted)
        if word.ends_sentence:
            return None
    return None


def _skip_to_value(words: list[_Word], start: int, *, sure: bool) -> tuple[int, bool] | None:
    for place in range(start, len(words)):
        if words[place].is_quoted or words[place].low not in _BEFORE_A_VALUE:
            return place, sure
        if words[place].tail:
            return None
    return None


def _hide_run(words: list[_Word], hidden: list[_Word | None], start: int) -> None:
    """Every word in a row that looks like part of it. What follows must show that it ended."""
    place = start
    while True:
        hidden[place] = replace(words[place], core=WITHHELD)
        ended = bool(words[place].tail) or place + 1 == len(words)
        place += 1
        if ended:
            return
        if not (words[place].looks_secret or words[place].has_digit):
            break
    if words[place].low not in _MOVES_ON and words[place].core != WITHHELD:
        raise SecretNotIsolated


def _quotes_a_message(words: list[_Word], start: int) -> bool:
    """The page says "incorrect password": every word is one that describes."""
    closing = _QUOTES[words[start].lead[-1]]
    for word in words[start:]:
        if word.low not in _DESCRIBES | _CREDENTIALS:
            return False
        if closing in word.tail:
            return True
    return False


def _hide_quoted(words: list[_Word], hidden: list[_Word | None], start: int) -> None:
    closing = _QUOTES[words[start].lead[-1]]
    for place in range(start, len(words)):
        _, found, after = words[place].tail.partition(closing)
        if found:
            hidden[start] = _Word(words[start].lead[:-1], WITHHELD, after)
            hidden[start + 1 : place + 1] = [None] * (place - start)
            return
    raise SecretNotIsolated


def _hide_value_before(words: list[_Word], hidden: list[_Word | None], name: int) -> None:
    """ "Falcon88 is my password". Refused when what stands there may be a value but is not
    marked as one: "falcon is my password".
    """
    verb = _verb_before(words, name)
    if verb is None:
        return
    is_the_secret = bool(words[name].tail) or (
        name + 1 == len(words) or words[name + 1].low not in _NAMED_AFTER_IT
    )
    last = verb - 1
    if is_the_secret and any(mark in words[last].tail for mark in _QUOTES.values()):
        _hide_quoted_before(words, hidden, last)
        return
    place = last
    while place >= 0 and (words[place].looks_secret or words[place].has_digit):
        hidden[place] = replace(words[place], core=WITHHELD)
        place -= 1
    if not is_the_secret or place < 0 or words[place].core == WITHHELD:
        return
    if place < last:
        plural = words[verb].low in ("are", "were")  # then "and" joins two values
        began = words[place].tail or words[place].low in _LEADS_IN
        if not began or (plural and words[place].low == "and"):
            raise SecretNotIsolated
    elif not _is_ordinary_subject(words, last):
        raise SecretNotIsolated


def _verb_before(words: list[_Word], name: int) -> int | None:
    """The "is" of "X is my old VPN password", when something stands before it."""
    for place in range(name - 1, max(0, name - 1 - _LONGEST_NAME), -1):
        if words[place].tail:
            return None
        if words[place].low in ("is", "was", "are", "were"):
            return place if _is_a_name(words[place + 1 : name]) else None
    return None


def _is_a_name(between: list[_Word]) -> bool:
    """ "my old VPN" password is one. "rejecting" passwords and "the app needing a" are not."""
    first = next(
        (i for i, word in enumerate(between) if word.low not in _BEFORE_THE_NAME), len(between)
    )
    return not any(
        word.low.endswith("ing") or word.low in _BEFORE_THE_NAME | _DESCRIBES
        for word in between[first:]
    )


def _is_ordinary_subject(words: list[_Word], place: int) -> bool:
    word = words[place]
    if word.ends_sentence or word.low in _SENTENCE_BREAKS | _ORDINARY_SUBJECTS:
        return True
    if word.low not in _DESCRIBES:
        return False
    for before in reversed(words[:place]):  # "what is missing is my password"
        if before.ends_sentence:
            return False
        if before.low == "what":
            return True
    return False


def _hide_quoted_before(words: list[_Word], hidden: list[_Word | None], last: int) -> None:
    for start in range(last, -1, -1):
        closing = _QUOTES.get(words[start].lead[-1:])
        if closing is not None and closing in words[last].tail:
            _hide_quoted(words, hidden, start)
            return
    raise SecretNotIsolated
