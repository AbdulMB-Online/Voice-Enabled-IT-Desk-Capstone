"""DESK-SECURITY-2026: whether what a caller said shows a compromise or asks for a reset.

Words are matched by what they do (a secret, handing it over, a prompt nobody started) rather
than as whole sentences. The words themselves are config. A secret that may have been handed
over counts as a compromise: a person looking at a false alarm costs less than a missed one.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from deskagent.contracts.base import Contract

_NEGATION_REACH = 2  # "have not ever given"
_WITHHELD = "withheld"
_OBJECT_REACH = 6  # "gave someone on the phone my password"
_THE_DESK = "you"
_SPEAKER = frozenset({"i", "we"})  # "oh no, I gave": the "no" is not about the giving


class Concern(StrEnum):
    COMPROMISE = "compromise"  # section 1
    RESET = "reset"  # section 2


@dataclass(frozen=True)
class SecuritySigns:
    """Lower-case words and phrases, without apostrophes."""

    secrets: frozenset[str]
    fault_words: frozenset[str]  # "error code" is not a secret
    handed_over: frozenset[str]  # enough alone: "gave", "told"
    typed_in: frozenset[str]  # only with somewhere suspect: "typed ... into a page"
    suspicious: frozenset[str]  # "fake", "odd"
    destinations: frozenset[str]  # "into a page", "a link"
    negations: frozenset[str]
    not_handed_over_before: frozenset[str]  # "told me", "read only"
    not_a_verb_after: frozenset[str]  # "the shared drive"
    regrets: frozenset[str]  # "should not have": it was done
    holders: frozenset[str]  # "they have": before "my" and a secret
    passives: frozenset[str]  # "was told": done to the caller
    referring: frozenset[str]  # "read it to them"
    offer_openings: frozenset[str]  # all that may stand before an offer: "sorry"
    offers: frozenset[str]  # "should i": before a verb, so it has not happened
    offer_fillers: frozenset[str]  # all that may stand before the secret: "you my"
    offer_endings: frozenset[str]  # with the fillers, all that may follow it: "for now"
    clause_ends: frozenset[str]
    prompts: frozenset[str]  # a sign-in prompt only next to a sign-in word
    sign_in_words: frozenset[str]
    sign_in_prompts: frozenset[str]  # one on its own
    unexpected: frozenset[str]
    impersonation_leads: frozenset[str]  # enough alone: "claiming to be"
    claim_leads: frozenset[str]  # "was from": only with a contact
    it_names: frozenset[str]  # what follows a lead: "it", "support"
    it_teams: frozenset[str]  # "it support called me"
    contact_words: frozenset[str]  # "asked", "saying"
    contacted: frozenset[str]
    reset_targets: frozenset[str]
    reset_requests: frozenset[str]
    resets_unwanted: frozenset[str]  # "do not need": before a reset
    reset_fillers: frozenset[str]  # all that may stand between the two: "a new password"
    resets_done: frozenset[str]  # "I already reset": it happened
    reset_questions: frozenset[str]  # "can I reset": it did not
    resets_failed: frozenset[str]  # "it still does not work": one is still wanted
    reset_follow_ups: frozenset[str]  # asking after a reset is not asking for one


class Words(Contract):
    """One sentence, cut into words. What the screen withheld reads as "withheld"."""

    words: tuple[str, ...]

    def starts(self, phrases: frozenset[str]) -> frozenset[int]:
        """Every place covered by one of the phrases."""
        found: set[int] = set()
        for phrase in phrases:
            for place in self.begins(phrase):
                found.update(range(place, place + len(phrase.split())))
        return frozenset(found)

    def begins(self, phrase: str) -> tuple[int, ...]:
        """The place of the first word, each time the phrase is said."""
        parts = tuple(phrase.split())
        places = range(len(self.words) - len(parts) + 1)
        return tuple(at for at in places if self.words[at : at + len(parts)] == parts)

    def has(self, phrases: frozenset[str]) -> bool:
        return bool(self.starts(phrases))


def concern_in(said: str, signs: SecuritySigns) -> Concern | None:
    """A compromise wins over a reset (DESK-SECURITY-2026 section 1: "at once")."""
    plain = said.lower().replace("'", "").replace("\u2019", "")
    sentence = Words(words=tuple(re.findall(r"[a-z0-9]+", plain)))
    if (
        _shared_secret(sentence, signs)
        or _unstarted_prompt(sentence, signs)
        or _claimed_it_contact(sentence, signs)
    ):
        return Concern.COMPROMISE
    if (
        sentence.has(signs.reset_targets)
        and _wants_a_reset(sentence, signs)
        and not sentence.has(signs.reset_follow_ups)
    ):
        return Concern.RESET
    return None


def _wants_a_reset(sentence: Words, signs: SecuritySigns) -> bool:
    asked = sentence.starts(signs.reset_requests)
    if not sentence.has(signs.resets_failed):
        asked -= _done(sentence, signs)
    return any(not _unwanted(sentence, place, signs) for place in asked)


def _done(sentence: Words, signs: SecuritySigns) -> frozenset[int]:
    """Where a reset that already happened is named. "Can I reset" has not happened."""
    words = sentence.words
    found: set[int] = set()
    for phrase in signs.resets_done:
        for place in sentence.begins(phrase):
            if not signs.reset_questions.intersection(words[max(0, place - 1) : place]):
                found.update(range(place, place + len(phrase.split())))
    return frozenset(found)


def _unwanted(sentence: Words, place: int, signs: SecuritySigns) -> bool:
    """ "I do not need a password reset", but not "I do not need a laptop, I forgot ..." """
    end = place
    while end and sentence.words[end - 1] in signs.reset_fillers:
        end -= 1
    before = " ".join(sentence.words[:end])
    return any(f" {before}".endswith(f" {phrase}") for phrase in signs.resets_unwanted)


def _shared_secret(sentence: Words, signs: SecuritySigns) -> bool:
    words = sentence.words
    secrets = _secrets(sentence, signs)
    if _held_by_others(sentence, signs):
        return True
    if not secrets:
        return False
    suspect = sentence.has(signs.suspicious) or sentence.has(signs.destinations)
    return any(
        _handed_over(sentence, place, secrets, signs)
        for place, word in enumerate(words)
        if word in signs.handed_over or (suspect and word in signs.typed_in)
    )


def _secrets(sentence: Words, signs: SecuritySigns) -> frozenset[int]:
    """Where a secret is named. A withheld word stands for one only when none is named."""
    words = sentence.words
    found = frozenset(
        place
        for place in sentence.starts(signs.secrets)
        if place == 0 or words[place - 1] not in signs.fault_words
    )
    named = frozenset(place for place in found if words[place] != _WITHHELD)
    return named or found


def _held_by_others(sentence: Words, signs: SecuritySigns) -> bool:
    return sentence.has(
        frozenset(
            f"{holder} my {secret}"
            for holder in signs.holders
            for secret in signs.secrets - {_WITHHELD}
        )
    )


def _denied(words: tuple[str, ...], verb: int, signs: SecuritySigns) -> bool:
    if any(
        words[:verb][-len(regret.split()) :] == tuple(regret.split()) for regret in signs.regrets
    ):
        return False
    before = words[max(0, verb - _NEGATION_REACH) : verb]
    return any(
        word in signs.negations and not _SPEAKER.intersection(before[place + 1 :])
        for place, word in enumerate(before)
    )


def _handed_over(sentence: Words, verb: int, secrets: frozenset[int], signs: SecuritySigns) -> bool:
    """Whether this verb is done to a secret, and is not denied."""
    words = sentence.words
    if _denied(words, verb, signs):
        return False
    if _only_offered(sentence, verb, secrets, signs):
        return False
    if signs.not_a_verb_after.intersection(words[max(0, verb - 1) : verb]):
        return False
    if signs.not_handed_over_before.intersection(words[verb + 1 : verb + 2]):
        return False
    secret_first = any(place < verb for place in secrets)
    if signs.passives.intersection(words[max(0, verb - 1) : verb]):
        return secret_first  # "my password was given", not "I was told my password"
    for place in range(verb + 1, min(verb + 1 + _OBJECT_REACH, len(words))):
        if words[place] in signs.clause_ends:
            return False
        if place in secrets or (secret_first and words[place] in signs.referring):
            return True
    return False


def _only_offered(
    sentence: Words, verb: int, secrets: frozenset[int], signs: SecuritySigns
) -> bool:
    """ "Should I give you my pin?" and nothing more.

    It has to say that it is for us. Any other word may mean that it is for someone else, so
    then it stays a compromise.
    """
    words = sentence.words
    if _THE_DESK not in words:
        return False
    before = words[:verb]
    while before and before[0] in signs.offer_openings:
        before = before[1:]
    if " ".join(before) not in signs.offers:
        return False
    place = verb + 1
    while place < len(words) and words[place] in signs.offer_fillers and place not in secrets:
        place += 1
    while place in secrets:
        place += 1
    rest = Words(words=words[place:])
    harmless = rest.starts(signs.offer_endings | signs.offer_fillers)
    return len(harmless) == len(rest.words)


def _unstarted_prompt(sentence: Words, signs: SecuritySigns) -> bool:
    prompted = sentence.has(signs.sign_in_prompts) or (
        sentence.has(signs.prompts) and sentence.has(signs.sign_in_words)
    )
    return prompted and sentence.has(signs.unexpected)


def _claimed_it_contact(sentence: Words, signs: SecuritySigns) -> bool:
    def named(leads: frozenset[str]) -> bool:
        return sentence.has(
            frozenset(f"{lead} {name}" for lead in leads for name in signs.it_names)
        )

    contact = sentence.has(signs.contacted | signs.contact_words)
    calls = frozenset(f"{team} {verb} me" for team in signs.it_teams for verb in signs.contacted)
    return (
        named(signs.impersonation_leads)
        or (contact and named(signs.claim_leads))
        or sentence.has(calls)
    )
