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
    reask_limit: int  # how often an unclear detail is asked for again before a handoff
    ticket_prefix: str  # callers say the digits, records hold the whole reference
    maximum_ticket_digits: int
    maximum_detail_words: int  # the model may not copy out more than this as one detail
    minimum_ticket_digits: int  # fewer are not a reference: "three days ago"
    reply_words: frozenset[str]  # ordinary words that add nothing to an answer
