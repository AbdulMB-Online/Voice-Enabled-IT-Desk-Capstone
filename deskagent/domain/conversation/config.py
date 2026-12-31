"""The values Conversation depends on. They live in a file, never in the logic."""

from dataclasses import dataclass


@dataclass(frozen=True)
class NameSearch:
    minimum_similarity: float  # below this a name is not offered at all
    filler_words: frozenset[str]  # words that are never part of a name worth searching for
    maximum_searches: int  # for one reply, so a long one does not keep the caller waiting


@dataclass(frozen=True)
class ConversationSettings:
    names: NameSearch
    minimum_level_similarity: float  # stricter: "need only" is close to "read only"
    minimum_alignment: float  # how alike two guesses must be to be about the same words
    ticket_prefix: str  # callers say the digits, records hold the whole reference
    maximum_ticket_digits: int
    maximum_detail_words: int  # the model may not copy out more than this as one detail
    longest_unlisted_yes: int  # words. A longer reply to a read-back brings news
    minimum_ticket_digits: int  # fewer are not a reference: "three days ago"
    working_day: tuple[int, int]  # first and last hour: "before three" is then 15:00
    app_reply_words: frozenset[str]  # all that a reply about only the app, or the line, holds
    trouble_signs: frozenset[str]  # words or phrases that say something is going wrong
    reply_words: frozenset[str]  # ordinary words that add nothing to an answer
    step_secrets: frozenset[str]  # a self-help step that names one is never said
    step_harmless: frozenset[str]  # what sounds like one of those and is not
