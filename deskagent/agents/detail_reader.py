"""Reads one detail from what the caller said about it (VOI-13).

Code decides here, never a model. None means unclear, so the caller is asked again. A name is
only ever a best guess, and the caller has to agree to it before anything uses it.
"""

import re
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import date

from deskagent.agents.name_finder import NameFinder
from deskagent.contracts import (
    AccessLevel,
    BuildingId,
    EmployeeNumber,
    HeardText,
    Location,
    RedactedText,
    RequestContext,
    ResourceId,
    ServiceId,
    SiteId,
    Slot,
)
from deskagent.contracts.enums import BlockReason
from deskagent.domain.conversation.config import ConversationSettings
from deskagent.domain.conversation.details import (
    access_level,
    affected_count,
    clock_time,
    own_request,
    says_no_deadline,
    says_none,
    speaks_to,
    worked_before,
    working_day_time,
)
from deskagent.domain.conversation.names import (
    Candidate,
    Match,
    closest_run,
    closest_span,
    meant,
    says_only,
    sharing_a_word,
    similarity,
    words,
)
from deskagent.domain.conversation.names import words as spoken_words
from deskagent.domain.conversation.numbers import (
    NUMBER_WORDS,
    digits_said,
    pieces,
    rules_out_number,
)
from deskagent.domain.conversation.places import put_elsewhere
from deskagent.ports import Blocked, DirectoryReader

# "I never got a reply" and "I don't have access yet" are not about the number.
_A_NUMBER = (
    r"(?:it|one|that|any|(?:(?:a|an|the|any|my|that) )?(?:(?:ticket|reference|exact) )?"
    r"(?:number|reference|ticket))\b"
)
_NO_NUMBER = re.compile(
    rf"\b(?:dont|do not|havent|have not) (?:have|got|know)(?: {_A_NUMBER}|$| sorry\b)"
    rf"|\b(?:cant|can not|cannot) (?:find|remember)(?: {_A_NUMBER}|$)"
    rf"|\b(?:never|didnt) (?:got|get|given) {_A_NUMBER}"
    r"|\bno (?:ticket |reference )?(?:number|reference|ticket)\b"
)
_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
_A_YEAR = re.compile(rf"\b(?:in|since|during|from|until|{_MONTHS}) (?:19|20)\d\d\b")
_ALREADY_SAID = re.compile(r"\b(?:like|as) i said\b|\bjust told you\b|\balready (?:said|told)\b")
_UNKNOWN = re.compile(
    r"\bnot (?:really )?sure\b|\b(?:dont|do not) (?:really )?know\b|\bno (?:idea|clue)\b"
)
_NOT_A_SYMPTOM = frozenset({"withheld", "what", "nothing", "else", "but"})
_CAN_BE_A_SYMPTOM = frozenset({"access", "service", "workspace"})  # "no access"


@dataclass(frozen=True)
class Reading:
    """What an answer gives. No values means the caller answered, and there is none to record."""

    values: tuple[tuple[Slot, object], ...] = ()
    used: frozenset[str] = frozenset()  # the spoken words the answer accounts for
    runners_up: tuple[Match, ...] = ()
    named: Slot | None = None  # which detail the runners-up are for
    unfit: tuple[Slot, ...] = ()  # details of the need that this answer does not go with
    none: bool = False  # the caller said there is none, so one heard earlier was wrong
    score: float = 1.0  # how alike the name is to what was said


class DetailReader:
    def __init__(
        self,
        finder: NameFinder,
        directory: DirectoryReader,
        settings: ConversationSettings,
    ) -> None:
        self._finder = finder
        self._directory = directory
        self._settings = settings

    async def read(
        self,
        context: RequestContext,
        slot: Slot,
        guesses: Sequence[HeardText],
        today: date | None = None,
        *,
        answering: bool = False,
    ) -> Reading | None:
        """`today` is the day of the call. Without it, "by three pm Friday" is unclear.
        `answering` says the words answer our question about this detail."""
        guesses = sorted(guesses, key=lambda guess: -guess.confidence)
        match slot:
            case Slot.RESOURCE:
                return self._named(slot, guesses, await self._finder.resources(context, guesses))
            case Slot.SERVICE:
                return await self._service(context, guesses, answering)
            case Slot.LOCATION:
                return await self._location(context, guesses)
            case Slot.EMPLOYEE_ID:
                return await self._employee(context, slot, guesses)
            case Slot.PRINCIPAL:
                return await self._principal(context, guesses)
            case Slot.DEVICE:
                return None  # devices are private records, which Conversation may not read
            case _:
                return _first(
                    slot, guesses, lambda text: self._plain(slot, text, today, answering), today
                )

    def _plain(
        self, slot: Slot, text: str, today: date | None, answering: bool = False
    ) -> Reading | None:
        """Details that need no lookup."""
        match slot:
            case Slot.TICKET_REF:
                return self._ticket(text)
            case Slot.SCOPE:
                return _reading(slot, affected_count(text))
            case Slot.DEADLINE:
                time = clock_time(text, today)
                if time is None and says_no_deadline(text):
                    return Reading(none=True)
                if time is None and answering:  # "before three", said of today's working day
                    time = working_day_time(text, self._settings.working_day, today)
                return _reading(slot, time)
            case Slot.ACCESS_LEVEL:
                level = access_level(text, self._settings.minimum_level_similarity)
                return _reading(slot, level, _words_of(text, level) if level else frozenset())
            case Slot.WORKED_BEFORE:
                return _reading(slot, worked_before(text))
            case Slot.SYMPTOM:
                return self._symptom(text)
        return None

    def _ticket(self, text: str) -> Reading | None:
        said = " ".join(pieces(text))
        digits = digits_said(_A_YEAR.sub("", said))
        shortest, longest = (
            self._settings.minimum_ticket_digits,
            self._settings.maximum_ticket_digits,
        )
        if digits is not None and shortest <= len(digits) <= longest:
            return _reading(Slot.TICKET_REF, f"{self._settings.ticket_prefix}{digits}")
        if says_none(text):
            return Reading(used=frozenset(pieces(text)), none=True)
        without = _NO_NUMBER.search(said)
        return Reading(used=frozenset(without.group().split()), none=True) if without else None

    def _symptom(self, text: str) -> Reading | None:
        """The caller's words, unless they only say that they do not know or already told us."""
        said = " ".join(pieces(text))
        rest = set(_UNKNOWN.sub("", _ALREADY_SAID.sub("", said)).split())
        if rest - (self._settings.reply_words - _CAN_BE_A_SYMPTOM) - _NOT_A_SYMPTOM:
            return _reading(Slot.SYMPTOM, text, frozenset(pieces(text)))
        return Reading(used=frozenset(pieces(text))) if _ALREADY_SAID.search(said) else None

    async def _service(
        self, context: RequestContext, guesses: Sequence[HeardText], answering: bool
    ) -> Reading | None:
        """Callers often name a workspace instead, so that is recorded with its own service."""
        service = self._named(Slot.SERVICE, guesses, await self._finder.services(context, guesses))
        if service is not None:
            return service
        workspace = self._named(
            Slot.RESOURCE, guesses, await self._finder.resources(context, guesses)
        )
        if workspace is None:
            return await self._service_by_a_word(context, guesses) if answering else None
        service_id = await self.service_of(context, ResourceId(str(workspace.values[0][1])))
        if service_id is None:
            return workspace
        values = (*workspace.values, (Slot.SERVICE, service_id))
        return replace(workspace, values=values)

    async def _service_by_a_word(
        self, context: RequestContext, guesses: Sequence[HeardText]
    ) -> Reading | None:
        """ "The vpn" is too little of a name to be like it, and still names one service. Only
        after no whole name fitted: a workspace can have a word of a service in its name."""
        found = await self._finder.services(context, guesses, by_one_word=True)
        if len(found) != 1:
            return None
        best = found[0]
        used = frozenset[str]().union(*(_words_of(guess.text, best.name) for guess in guesses))
        return Reading(((Slot.SERVICE, best.key),), used, named=Slot.SERVICE, score=best.score)

    async def service_named_alone(
        self, context: RequestContext, guesses: Sequence[HeardText], nothing: Collection[str]
    ) -> Reading | None:
        """The one service whose name the caller said a word of, when they said nothing else:
        "um hello the vpn". `nothing` holds the words that say nothing. Not when a workspace
        fits, which can have a word of a service in its name."""
        workspaces = await self._finder.resources(context, guesses)
        if self._named(Slot.RESOURCE, guesses, workspaces) is not None:
            return None
        found = await self._finder.services(context, guesses, by_one_word=True)
        if len(found) != 1 or not says_only(guesses, spoken_words(found[0].name), nothing):
            return None
        best = found[0]
        used = frozenset[str]().union(*(_words_of(guess.text, best.name) for guess in guesses))
        return Reading(((Slot.SERVICE, best.key),), used, named=Slot.SERVICE, score=best.score)

    async def _location(
        self, context: RequestContext, guesses: Sequence[HeardText]
    ) -> Reading | None:
        sites = self._named(Slot.LOCATION, guesses, await self._finder.sites(context, guesses))
        buildings = self._named(
            Slot.LOCATION, guesses, await self._finder.buildings(context, guesses)
        )
        if buildings is not None:
            key = BuildingId(str(buildings.values[0][1]))
            place = Location(site_id=self._finder.building(key).site_id, building_id=key)
            if await self.names_another_site(context, guesses, place):
                return None  # the site decides which incidents match, so it is not guessed
            used = buildings.used | (sites.used if sites else frozenset())
            return replace(buildings, values=((Slot.LOCATION, place),), used=used)
        if sites is None:
            return None
        place = Location(site_id=SiteId(str(sites.values[0][1])))
        return replace(sites, values=((Slot.LOCATION, place),))

    def value_of(self, slot: Slot, key: str) -> object:
        """What the facts hold for a match this reader found."""
        return self._finder.place_of(key) if slot is Slot.LOCATION else key

    async def names_something(self, context: RequestContext, guesses: Sequence[HeardText]) -> bool:
        """Whether a word that was said is in, or close to one in, the name of any workspace,
        service, place, person or access level."""
        levels = [Candidate(level.value, level.value) for level in AccessLevel]
        if sharing_a_word(guesses, levels, self._settings.names):
            return True
        return await self._finder.has_a_word_of(context, guesses)

    async def names_another_site(
        self, context: RequestContext, guesses: Sequence[HeardText], place: Location
    ) -> bool:
        """Whether the caller put the building in a site that it is not in.

        The likeliest guess that has the building decides.
        """
        if place.building_id is None:
            return False
        building = self._finder.building(place.building_id)
        minimum = self._settings.names.minimum_similarity
        sites = await self._finder.sites(context, guesses)
        for guess in sorted(guesses, key=lambda guess: -guess.confidence):
            spoken = words(guess.text)
            if closest_span(spoken, building.name)[2] >= minimum:
                return put_elsewhere(spoken, building.name, building.site_id, sites, minimum)
        return False

    async def _employee(
        self, context: RequestContext, slot: Slot, guesses: Sequence[HeardText]
    ) -> Reading | None:
        """The first guess that is a real employee's number, written as the directory has it.

        A less likely guess does not settle a number that a likelier one ruled out.
        """
        for guess in guesses:
            digits = digits_said(guess.text)
            if digits is not None:
                try:
                    found = await self._directory.find_by_number(context, EmployeeNumber(digits))
                except Blocked as blocked:
                    if blocked.reason is not BlockReason.SUSPECTED_SECRET:
                        raise
                    continue  # digits that look like a secret are nobody's number
                if found is not None:
                    return Reading(((slot, found.employee_number),), _digits_of(guess.text))
            if rules_out_number(guess.text):
                return None
        return None

    async def _principal(
        self, context: RequestContext, guesses: Sequence[HeardText]
    ) -> Reading | None:
        """Unclear when the caller says it is their own and names somebody too."""
        own = own_request(guesses[0].text) if guesses else None
        other = await self._employee(context, Slot.PRINCIPAL, guesses)
        if other is None:
            other = self._named(
                Slot.PRINCIPAL, guesses, await self._finder.people(context, guesses)
            )
        if own is None:
            return other
        return Reading(used=frozenset(own.split()), none=True) if other is None else None

    def _named(
        self, slot: Slot, guesses: Sequence[HeardText], found: Sequence[Match]
    ) -> Reading | None:
        """The best match, unless another record has the same name and nothing tells them apart."""
        matches = meant(
            guesses,
            found,
            self._settings.names,
            place=slot is Slot.LOCATION,
        )
        if not matches or any(words(m.name) == words(matches[0].name) for m in matches[1:]):
            return None
        used = frozenset[str]().union(*(_words_of(g.text, matches[0].name) for g in guesses))
        best = matches[0]
        return Reading(((slot, best.key),), used, tuple(matches[1:]), slot, score=best.score)

    async def known_services(self, context: RequestContext) -> tuple[Candidate, ...]:
        return await self._finder.known_services(context)

    async def person_named(self, context: RequestContext, said: str) -> Reading | None:
        """Who the words name, when they are all that was said of the person. Part of a name is
        enough here if only one person has it. A misheard name has to be a whole one, because
        half of it sounds as much like anybody else with that half."""
        alone = (HeardText(text=RedactedText(said), confidence=1),)
        number = await self._employee(context, Slot.PRINCIPAL, alone)
        if number is not None:
            return number
        person = await self._finder.person_called(context, said)
        if person is not None:
            return Reading(((Slot.PRINCIPAL, EmployeeNumber(person.key)),), named=Slot.PRINCIPAL)
        least = self._settings.names.minimum_similarity
        alike = await self._finder.people(context, alone)
        whole = [m for m in alike if all(similarity(said, word) >= least for word in words(m.name))]
        return self._named(Slot.PRINCIPAL, alone, whole)

    async def service_of(
        self, context: RequestContext, resource_id: ResourceId
    ) -> ServiceId | None:
        return await self._finder.service_of(context, resource_id)


def _reading(slot: Slot, value: object, used: frozenset[str] = frozenset()) -> Reading | None:
    return None if value is None else Reading(((slot, value),), used)


def _first(
    slot: Slot,
    guesses: Sequence[HeardText],
    read: Callable[[str], Reading | None],
    today: date | None,
) -> Reading | None:
    """The likeliest guess that can be read, unless a likelier one spoke to it and was unclear."""
    for guess in guesses:
        found = read(guess.text)
        if found is not None or speaks_to(slot, guess.text, today):
            return found
    return None


def _words_of(text: str, name: object) -> frozenset[str]:
    return frozenset(closest_run(text, str(name))[0])


def _digits_of(text: str) -> frozenset[str]:
    return frozenset(piece for piece in pieces(text) if piece.isdecimal() or piece in NUMBER_WORDS)
