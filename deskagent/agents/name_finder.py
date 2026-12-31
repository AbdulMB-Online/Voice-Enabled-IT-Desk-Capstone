"""Finds the records a spoken name might mean (VOI-13).

The service matches exact pieces of a name, needs three letters and returns ten at most. So a
misheard word is shortened until something matches, and a search that was cut off is asked
again with letters from the words that follow. Results are kept for the life of the finder,
which is one call: the guarded ports belong to a call, and must see each call's own lookups.
"""

from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass

from deskagent.contracts import (
    Building,
    BuildingId,
    HeardText,
    Location,
    RequestContext,
    ResourceId,
    ServiceId,
    SiteId,
)
from deskagent.contracts.enums import BlockReason
from deskagent.domain.conversation.config import NameSearch
from deskagent.domain.conversation.names import (
    Candidate,
    Match,
    named_by_one_word,
    rank,
    sharing_a_word,
    words,
)
from deskagent.ports import Blocked, CatalogReader, DirectoryReader

_SHORTEST_SEARCH = 3  # the service refuses anything shorter
_FOLLOWING_WORDS = 2  # how far ahead to look for letters that narrow a search


@dataclass(frozen=True)
class _Found:
    candidates: frozenset[Candidate]
    truncated: bool


_Search = Callable[[str], Awaitable[_Found]]


class NameFinder:
    def __init__(
        self, catalog: CatalogReader, directory: DirectoryReader, settings: NameSearch
    ) -> None:
        self._catalog = catalog
        self._directory = directory
        self._settings = settings
        self._kept: dict[tuple[str, str], _Found] = {}
        self._service_of: dict[str, ServiceId] = {}
        self._buildings: dict[str, Building] = {}
        self._sites: tuple[Candidate, ...] | None = None

    async def service_of(self, context: RequestContext, key: ResourceId) -> ServiceId | None:
        """From the search that found it. A lookup by ID can be refused, if the ID holds a
        number the guard takes for a secret, and the service is then unknown."""
        if key not in self._service_of:
            try:
                record = await self._catalog.resource(context, key)
            except Blocked as blocked:
                if blocked.reason is not BlockReason.SUSPECTED_SECRET:
                    raise
                return None
            self._service_of[key] = record.service_id
        return self._service_of[key]

    def building(self, key: BuildingId) -> Building:
        """Only for a building this finder found."""
        return self._buildings[key]

    def place_of(self, key: str) -> Location:
        """For the key of a building or a site that this finder found."""
        building = self._buildings.get(key)
        if building is None:
            return Location(site_id=SiteId(key))
        return Location(site_id=building.site_id, building_id=building.building_id)

    async def resources(
        self, context: RequestContext, guesses: Sequence[HeardText], *, loosely: bool = False
    ) -> tuple[Match, ...]:
        async def search(piece: str) -> _Found:
            reply = await self._catalog.search_resources(context, piece)
            self._service_of |= {r.resource_id: r.service_id for r in reply.results}
            found = frozenset(Candidate(r.resource_id, r.name) for r in reply.results)
            return _Found(found, reply.truncated)

        return await self._matches("resource", search, guesses, loosely)

    async def services(
        self,
        context: RequestContext,
        guesses: Sequence[HeardText],
        *,
        loosely: bool = False,
        by_one_word: bool = False,
    ) -> tuple[Match, ...]:
        """`by_one_word` is for an answer to "which service is it": a caller says "the vpn",
        not the whole name. Elsewhere a word of a name may be ordinary speech."""

        async def search(piece: str) -> _Found:
            reply = await self._catalog.search_services(context, piece)
            found = frozenset(Candidate(s.service_id, s.name) for s in reply.results)
            return _Found(found, reply.truncated)

        return await self._matches("service", search, guesses, loosely, by_one_word)

    async def buildings(
        self, context: RequestContext, guesses: Sequence[HeardText], *, loosely: bool = False
    ) -> tuple[Match, ...]:
        async def search(piece: str) -> _Found:
            reply = await self._catalog.search_buildings(context, piece)
            self._buildings |= {b.building_id: b for b in reply}
            return _Found(frozenset(Candidate(b.building_id, b.name) for b in reply), False)

        return await self._matches("building", search, guesses, loosely)

    async def people(
        self, context: RequestContext, guesses: Sequence[HeardText], *, loosely: bool = False
    ) -> tuple[Match, ...]:
        """Each match's key is the employee number, which is what the facts hold."""

        async def search(piece: str) -> _Found:
            reply = await self._directory.search_by_name(context, piece)
            found = frozenset(Candidate(e.employee_number, e.name) for e in reply.results)
            return _Found(found, reply.truncated)

        return await self._matches("person", search, guesses, loosely)

    async def known_services(self, context: RequestContext) -> tuple[Candidate, ...]:
        """The services this run has found so far. Nothing is searched for."""
        known = await self._catalog.known_services(context)
        return tuple(Candidate(service.service_id, service.name) for service in known)

    async def person_called(self, context: RequestContext, said: str) -> Candidate | None:
        """The one person whose name has every word of a part of a name: "calloway", "leilas".

        Nobody if the search was cut off, because somebody else with the name may be left out.
        """
        spoken = [word for word in words(said) if word not in self._settings.filler_words]
        longest = max(spoken, key=len, default="")
        for piece in dict.fromkeys((longest, longest.removesuffix("s"))):
            if len(piece) < _SHORTEST_SEARCH:
                continue
            try:
                found = await self._directory.search_by_name(context, piece)
            except Blocked as blocked:
                if blocked.reason is not BlockReason.SUSPECTED_SECRET:
                    raise
                return None
            named = [each for each in found.results if _has_every_word(each.name, spoken)]
            if found.truncated or len(named) > 1:
                return None
            if named:
                return Candidate(named[0].employee_number, named[0].name)
        return None

    async def sites(
        self, context: RequestContext, guesses: Sequence[HeardText], *, loosely: bool = False
    ) -> tuple[Match, ...]:
        """There are few sites, and the service lists them all."""
        return self._chosen(guesses, await self._listed_sites(context), loosely)

    def _chosen(
        self, guesses: Sequence[HeardText], candidates: Iterable[Candidate], loosely: bool
    ) -> tuple[Match, ...]:
        """The names that fit what was said. Loosely: every name that shares a word with it,
        which shows that the words are about some name, not which one."""
        if loosely:
            return sharing_a_word(guesses, candidates, self._settings)
        return rank(guesses, candidates, self._settings.minimum_similarity)

    async def _listed_sites(self, context: RequestContext) -> tuple[Candidate, ...]:
        if self._sites is None:
            listed = await self._catalog.sites(context)
            self._sites = tuple(Candidate(site.site_id, site.name) for site in listed)
        return self._sites

    async def has_a_word_of(self, context: RequestContext, guesses: Sequence[HeardText]) -> bool:
        """Whether a word that was said is in the name of a workspace, service, place or
        person, or is close to one, however unlike the rest of the name."""
        said = {word for guess in guesses for word in words(guess.text)}
        said -= self._settings.filler_words
        if any(said & set(words(site.name)) for site in await self._listed_sites(context)):
            return True
        for word in sorted(said):
            if len(word) >= _SHORTEST_SEARCH and await self._is_in_a_name(context, word):
                return True
        return await self._is_close_to_a_name(context, guesses)

    async def _is_close_to_a_name(
        self, context: RequestContext, guesses: Sequence[HeardText]
    ) -> bool:
        """A correction is often misheard too ("plain" for Plane), so it is looked for the way
        a misheard name is: by shorter and shorter pieces of each word."""
        for find in (self.sites, self.resources, self.services, self.buildings, self.people):
            if await find(context, guesses, loosely=True):
                return True
        return False

    async def _is_in_a_name(self, context: RequestContext, word: str) -> bool:
        try:
            workspaces = await self._catalog.search_resources(context, word)
            services = await self._catalog.search_services(context, word)
            buildings = await self._catalog.search_buildings(context, word)
        except Blocked as blocked:
            if blocked.reason is not BlockReason.SUSPECTED_SECRET:
                raise
            return True  # not looked up, so it may be one
        names = [record.name for record in workspaces.results]
        names += [record.name for record in services.results]
        names += [record.name for record in buildings]
        cut_off = workspaces.truncated or services.truncated
        return cut_off or any(word in words(name) for name in names)

    async def _matches(
        self,
        kind: str,
        search: _Search,
        guesses: Sequence[HeardText],
        loosely: bool,
        by_one_word: bool = False,
    ) -> tuple[Match, ...]:
        left = self._settings.maximum_searches

        async def kept(piece: str) -> _Found:
            nonlocal left
            if (kind, piece) not in self._kept:
                if left == 0:
                    return _Found(frozenset(), False)
                left -= 1
                try:
                    self._kept[kind, piece] = await search(piece)
                except Blocked as blocked:
                    if blocked.reason is not BlockReason.SUSPECTED_SECRET:
                        raise
                    return _Found(frozenset(), False)  # never looked up, so nothing is found
            return self._kept[kind, piece]

        candidates: set[Candidate] = set()
        for guess in guesses:
            spoken = words(guess.text)
            for position, word in enumerate(spoken):
                if word not in self._settings.filler_words:
                    following = spoken[position + 1 : position + 1 + _FOLLOWING_WORDS]
                    candidates |= await _candidates(kept, word, following)
        chosen = self._chosen(guesses, candidates, loosely)
        if chosen or not by_one_word:
            return chosen
        return named_by_one_word(guesses, candidates, self._settings.filler_words)


def _has_every_word(name: str, spoken: Sequence[str]) -> bool:
    """Also when said as "Leila's", which is heard as "leilas"."""
    held = set(words(name))
    return all(word in held or word.removesuffix("s") in held for word in spoken)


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
