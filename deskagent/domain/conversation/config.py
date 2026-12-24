"""The values name matching depends on. They live in a file, never in the logic."""

from dataclasses import dataclass


@dataclass(frozen=True)
class NameSearch:
    minimum_similarity: float  # below this a name is not offered at all
    filler_words: frozenset[str]  # words that are never part of a name worth searching for
