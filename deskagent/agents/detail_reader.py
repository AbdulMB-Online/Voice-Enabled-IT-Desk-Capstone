"""Reads one detail from what the caller said about it (VOI-13).

Code decides here, never a model. None means unclear, so the caller is asked again. A name is
only ever a best guess, and the caller has to agree to it before anything uses it.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from deskagent.agents.name_finder import NameFinder
from deskagent.contracts import (
    BuildingId,
    EmployeeNumber,
    HeardText,
    Location,
    RequestContext,
    ResourceId,
    SiteId,
    Slot,
)
from deskagent.domain.conversation.config import ConversationSettings
from deskagent.domain.conversation.details import (
    access_level,
    affected_count,
    clock_time,
    says_no_deadline,
    yes_or_no,
)
from deskagent.domain.conversation.names import Match, closest_run, words
from deskagent.domain.conversation.numbers import digits_said, pieces
from deskagent.ports import CatalogReader, DirectoryReader

_OWN = re.compile(r"\b(?:my own|myself|mine|for me)\b")
_NO_NUMBER = re.compile(r"\b(?:dont|do not|havent|have not) (?:have|got|know)\b")
_ALREADY_SAID = re.compile(r"\b(?:like|as) i said\b|\bjust told you\b|\balready (?:said|told)\b")


@dataclass(frozen=True)
class Reading:
    """What an answer gives. No values means the caller answered, and there is none to record."""

    values: tuple[tuple[Slot, object], ...] = ()
    used: frozenset[str] = frozenset()  # the spoken words the answer accounts for
    runners_up: tuple[Match, ...] = ()


class DetailReader:
    def __init__(
        self,
        finder: NameFinder,
        catalog: CatalogReader,
        directory: DirectoryReader,
        settings: ConversationSettings,
    ) -> None:
        self._finder = finder
        self._catalog = catalog
        self._directory = directory
        self._settings = settings

    async def read(
        self, context: RequestContext, slot: Slot, guesses: Sequence[HeardText]
    ) -> Reading | None:
        guesses = sorted(guesses, key=lambda guess: -guess.confidence)
        match slot:
            case Slot.RESOURCE:
                return _named(slot, guesses, await self._finder.resources(context, guesses))
            case Slot.SERVICE:
                return await self._service(context, guesses)
            case Slot.LOCATION:
                return await self._location(context, guesses)
            case Slot.EMPLOYEE_ID:
                return await self._employee(context, slot, guesses)
            case Slot.PRINCIPAL:
                return await self._principal(context, guesses)
            case Slot.DEVICE:
                return None  # devices are private records, which Conversation may not read
            case _:
                return _first(guesses, lambda text: self._plain(slot, text))

    def _plain(self, slot: Slot, text: str) -> Reading | None:
        """Details that need no lookup."""
        said = " ".join(pieces(text))
        nothing_to_record: Mapping[Slot, bool] = {
            Slot.TICKET_REF: _NO_NUMBER.search(said) is not None,
            Slot.DEADLINE: says_no_deadline(text),
            Slot.SYMPTOM: _ALREADY_SAID.search(said) is not None,
        }
        if nothing_to_record.get(slot, False):
            return Reading(used=frozenset(pieces(text)))
        value: object = None
        used: frozenset[str] = frozenset()
        match slot:
            case Slot.TICKET_REF:
                digits = digits_said(text)
                value = f"{self._settings.ticket_prefix}{digits}" if digits else None
            case Slot.SCOPE:
                value = affected_count(text)
            case Slot.DEADLINE:
                value = clock_time(text)
            case Slot.ACCESS_LEVEL:
                value = access_level(text, self._settings.minimum_level_similarity)
                used = _words_of(text, value) if value else used
            case Slot.WORKED_BEFORE:
                value = yes_or_no(text)
            case Slot.SYMPTOM:
                value = text if said else None
                used = frozenset(pieces(text))
        return None if value is None else Reading(((slot, value),), used)

    async def _service(
        self, context: RequestContext, guesses: Sequence[HeardText]
    ) -> Reading | None:
        """Callers often name a workspace instead, so that is recorded with its own service."""
        service = _named(Slot.SERVICE, guesses, await self._finder.services(context, guesses))
        if service is not None:
            return service
        workspace = _named(Slot.RESOURCE, guesses, await self._finder.resources(context, guesses))
        if workspace is None:
            return None
        record = await self._catalog.resource(context, ResourceId(str(workspace.values[0][1])))
        values = (*workspace.values, (Slot.SERVICE, record.service_id))
        return Reading(values, workspace.used, workspace.runners_up)

    async def _location(
        self, context: RequestContext, guesses: Sequence[HeardText]
    ) -> Reading | None:
        sites = _named(Slot.LOCATION, guesses, await self._finder.sites(context, guesses))
        buildings = _named(Slot.LOCATION, guesses, await self._finder.buildings(context, guesses))
        if buildings is not None:
            key = BuildingId(str(buildings.values[0][1]))
            site_id = (await self._catalog.building(context, key)).site_id
            place = Location(site_id=site_id, building_id=key)
            used = buildings.used | (sites.used if sites else frozenset())
            return Reading(((Slot.LOCATION, place),), used, buildings.runners_up)
        if sites is None:
            return None
        place = Location(site_id=SiteId(str(sites.values[0][1])))
        return Reading(((Slot.LOCATION, place),), sites.used, sites.runners_up)

    async def _employee(
        self, context: RequestContext, slot: Slot, guesses: Sequence[HeardText]
    ) -> Reading | None:
        """The first guess that is a real employee's number, written as the directory has it."""
        for guess in guesses:
            digits = digits_said(guess.text)
            if digits is not None:
                found = await self._directory.find_by_number(context, EmployeeNumber(digits))
                if found is not None:
                    return Reading(((slot, found.employee_number),))
        return None

    async def _principal(
        self, context: RequestContext, guesses: Sequence[HeardText]
    ) -> Reading | None:
        if guesses and _OWN.search(" ".join(pieces(guesses[0].text))):
            return Reading(used=frozenset(pieces(guesses[0].text)))
        by_number = await self._employee(context, Slot.PRINCIPAL, guesses)
        if by_number is not None:
            return by_number
        return _named(Slot.PRINCIPAL, guesses, await self._finder.people(context, guesses))


def _first(guesses: Sequence[HeardText], read: Callable[[str], Reading | None]) -> Reading | None:
    return next((found for guess in guesses if (found := read(guess.text)) is not None), None)


def _named(slot: Slot, guesses: Sequence[HeardText], matches: Sequence[Match]) -> Reading | None:
    """The best match, unless another record has the same name and nothing tells them apart."""
    if not matches or any(words(m.name) == words(matches[0].name) for m in matches[1:]):
        return None
    used = frozenset[str]().union(*(_words_of(g.text, matches[0].name) for g in guesses))
    return Reading(((slot, matches[0].key),), used, tuple(matches[1:]))


def _words_of(text: str, name: object) -> frozenset[str]:
    return frozenset(closest_run(text, str(name))[0])
