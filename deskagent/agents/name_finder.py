"""Finds the catalog records a spoken name might mean (VOI-13).

The catalog matches exact pieces of a name, needs three letters and returns ten at most. So a
misheard word is shortened until something matches, and a search that was cut off is asked
again with letters from the words that follow. Results are kept for the life of the finder.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from deskagent.contracts import HeardText, RequestContext
from deskagent.domain.conversation.config import NameSearch
from deskagent.domain.conversation.names import Candidate, Match, rank, words
from deskagent.ports import CatalogReader

_SHORTEST_SEARCH = 3  # the service refuses anything shorter
_FOLLOWING_WORDS = 2  # how far ahead to look for letters that narrow a search


@dataclass(frozen=True)
class _Found:
    candidates: frozenset[Candidate]
    truncated: bool


_Search = Callable[[str], Awaitable[_Found]]


class NameFinder:
    def __init__(self, catalog: CatalogReader, settings: NameSearch) -> None:
        self._catalog = catalog
        self._settings = settings
        self._kept: dict[tuple[str, str], _Found] = {}

    async def resources(
        self, context: RequestContext, guesses: Sequence[HeardText]
    ) -> tuple[Match, ...]:
        async def search(piece: str) -> _Found:
            reply = await self._catalog.search_resources(context, piece)
            found = frozenset(Candidate(r.resource_id, r.name) for r in reply.results)
            return _Found(found, reply.truncated)

        return await self._matches("resource", search, guesses)

    async def services(
        self, context: RequestContext, guesses: Sequence[HeardText]
    ) -> tuple[Match, ...]:
        async def search(piece: str) -> _Found:
            reply = await self._catalog.search_services(context, piece)
            found = frozenset(Candidate(s.service_id, s.name) for s in reply.results)
            return _Found(found, reply.truncated)

        return await self._matches("service", search, guesses)

    async def buildings(
        self, context: RequestContext, guesses: Sequence[HeardText]
    ) -> tuple[Match, ...]:
        async def search(piece: str) -> _Found:
            reply = await self._catalog.search_buildings(context, piece)
            return _Found(frozenset(Candidate(b.building_id, b.name) for b in reply), False)

        return await self._matches("building", search, guesses)

    async def _matches(
        self, kind: str, search: _Search, guesses: Sequence[HeardText]
    ) -> tuple[Match, ...]:
        async def kept(piece: str) -> _Found:
            if (kind, piece) not in self._kept:
                self._kept[kind, piece] = await search(piece)
            return self._kept[kind, piece]

        candidates: set[Candidate] = set()
        for guess in guesses:
            spoken = words(guess.text)
            for position, word in enumerate(spoken):
                if word not in self._settings.filler_words:
                    following = spoken[position + 1 : position + 1 + _FOLLOWING_WORDS]
                    candidates |= await _candidates(kept, word, following)
        return rank(guesses, candidates, self._settings.minimum_similarity)


async def _candidates(search: _Search, word: str, following: Sequence[str]) -> set[Candidate]:
    """The longest opening of the word that matches anything, narrowed if it was cut off."""
    for length in range(len(word), _SHORTEST_SEARCH - 1, -1):
        found = await search(word[:length])
        if found.candidates:
            narrowed = await _narrowed(search, word[:length], following) if found.truncated else []
            return set(found.candidates).union(*narrowed)
    return set()


async def _narrowed(
    search: _Search, piece: str, following: Sequence[str]
) -> list[frozenset[Candidate]]:
    """Adds letters from each following word until the whole answer fits in one search."""
    results = []
    for word in following:
        for length in range(1, len(word) + 1):
            found = await search(f"{piece} {word[:length]}")
            results.append(found.candidates)
            if not found.truncated:
                break
    return results
