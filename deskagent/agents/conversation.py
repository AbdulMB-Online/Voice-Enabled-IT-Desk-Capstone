"""Turns what the caller says into facts (VOI-13).

Code reads a plain answer. The model reads the opening, and a reply that says more than the
answer, but it only copies out words: code checks they were said and looks the records up.
Everything is recorded as heard. A failed lookup is raised, for the orchestrator to handle.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from typing import Self

from deskagent.agents.caller_reading import PROMPT, CallerWords, NeedWords, ReadCaller
from deskagent.agents.detail_reader import DetailReader, Reading
from deskagent.agents.name_finder import NameFinder
from deskagent.contracts import (
    CallContext,
    CallFacts,
    CallOpening,
    HeardEvent,
    HeardReply,
    HeardSpeech,
    HeardText,
    Location,
    ModelRole,
    Need,
    RedactedText,
    ResourceId,
    SiteId,
    Slot,
)
from deskagent.domain.conversation.config import ConversationSettings
from deskagent.domain.conversation.details import speaks_to
from deskagent.domain.conversation.filling import (
    add_need,
    asks_something_else,
    cleared,
    has_agreed,
    keeps_another,
    of_the_call,
    put,
    revised,
)
from deskagent.domain.conversation.names import Match
from deskagent.domain.conversation.names import words as spoken_words
from deskagent.domain.conversation.numbers import pieces
from deskagent.domain.conversation.said import (
    aligned,
    leftover,
    means_the_same_alone,
    was_said,
)
from deskagent.ports import AgentPorts, LLMPort, ModelRefused, ModelUnavailable, ReplyDidNotFit

# Words of a request. A statement with one is kept, even if it also holds the answer.
_ASKING = frozenset(
    {"also", "want", "wanted", "need", "help", "request", "ticket", "status", "update", "problem"}
    | {"issue", "access", "cant", "broken", "down"}
)


class Answer(StrEnum):
    RECORDED = "recorded"  # heard, and still to be read back
    NOTHING_TO_RECORD = "nothing_to_record"  # such as "no deadline", so do not ask again
    CONFLICTS = "conflicts"  # differs from what the caller agreed to, which is kept
    ASK_AGAIN = "ask_again"
    HAND_OFF = "hand_off"  # asked as often as we may
    UNRESOLVED = "unresolved"  # understood, but Conversation may not look it up
    NOT_SPOKEN = "not_spoken"  # silence, keypad or hangup


@dataclass(frozen=True)
class Understood:
    facts: CallFacts
    answer: Answer
    said: RedactedText | None = None  # the caller's words, when unresolved or in conflict
    conflicts: tuple[Slot, ...] = ()  # every agreed detail the caller now spoke against
    degraded: bool = False  # a model was needed and none answered, so code alone read this


@dataclass(frozen=True)
class _Merged:
    """What the model's words added to the facts."""

    facts: CallFacts
    answer: Reading | None  # to the detail we asked about
    clash: bool  # whether that answer goes against an agreed one
    against: tuple[Slot, ...]


class Conversation:
    """One per call: it counts unclear replies and keeps the names that came second."""

    def __init__(self, reader: DetailReader, llm: LLMPort, settings: ConversationSettings) -> None:
        self._reader = reader
        self._llm = llm
        self._settings = settings
        self._unclear: Counter[tuple[Slot, int | None]] = Counter()
        self._today: date | None = None  # the day the call started, never the clock
        self._site: SiteId | None = None  # agreed, even once a building in it is only heard
        self._runners_up: dict[tuple[Slot, int | None], tuple[Match, ...]] = {}

    @classmethod
    def for_call(cls, ports: AgentPorts, llm: LLMPort, settings: ConversationSettings) -> Self:
        """The ports of one call. The guard ties them to it, so nothing here outlives the call."""
        finder = NameFinder(ports.catalog, ports.directory, settings.names)
        return cls(DetailReader(finder, ports.directory, settings), llm, settings)

    def runners_up(self, slot: Slot, need_number: int | None) -> tuple[Match, ...]:
        """What else the name could have been, best first, for when the caller says no."""
        return self._runners_up.get(_key(slot, need_number), ())

    async def open(self, context: CallContext, opening: CallOpening) -> Understood:
        self._today = opening.started_at.date()
        first = CallFacts(
            call_id=opening.call_id,
            revision=1,
            channel=opening.channel,
            started_at=opening.started_at,
        )
        facts = first
        spoken = _speech(opening.events)
        unread = []
        for guesses in spoken:
            words = await self._ask_model(context, None, guesses)
            if words is None:
                unread.append(_best(guesses))
            else:
                facts, _ = await self._add(context, facts, words, guesses, turn=0)
        # What no model read is kept as one need, and so is a call in which no need was found.
        kept = unread if unread or facts.needs else [_best(guesses) for guesses in spoken]
        if kept:
            facts = add_need(facts, _joined(kept))
        answer = Answer.RECORDED if facts.needs else Answer.NOT_SPOKEN
        return Understood(revised(first, facts), answer, degraded=bool(unread))

    async def hear(
        self,
        context: CallContext,
        facts: CallFacts,
        asked: Slot,
        need_number: int | None,
        reply: HeardReply,
    ) -> Understood:
        """Reads the reply to a question about one detail."""
        self._today = facts.started_at.date()
        spoken = _speech(reply.events)
        if not spoken:
            return Understood(facts, Answer.NOT_SPOKEN)
        if asked is Slot.DEVICE:
            return Understood(facts, Answer.UNRESOLVED, _said(spoken))
        if facts.location is not None and has_agreed(facts, Slot.LOCATION, need_number=None):
            self._site = facts.location.value.site_id
        after, answer = facts, None
        against: list[Slot] = []  # agreed details the caller spoke against
        clash = False  # whether the one we asked about is among them
        degraded = False
        for guesses in spoken:
            reading = await self._reader.read(context, asked, guesses, self._today)
            if reading is not None:
                reading = await self._completed(context, after, reading, need_number)
                clash = clash or bool(self._conflicts(after, asked, reading, need_number))
                against += self._conflicts(after, asked, reading, need_number)
                after = self._record(after, asked, reading, reply.turn, need_number)
                answer = reading
            if reading is None or self._says_more(asked, guesses, reading):
                words = await self._ask_model(context, asked, guesses)
                if words is None:
                    degraded = True
                else:
                    merged = await self._merge(
                        context, after, words, guesses, asked, need_number, reply.turn, reading
                    )
                    after, answer = merged.facts, merged.answer or answer
                    clash = clash or merged.clash
                    against += merged.against
        if clash:
            del self._unclear[_key(asked, need_number)]
        verdict = Answer.CONFLICTS if clash else self._verdict(asked, need_number, answer)
        conflicts = tuple(dict.fromkeys(against))
        said = _said(spoken) if conflicts else None
        return Understood(revised(facts, after), verdict, said, conflicts, degraded)

    def _verdict(self, asked: Slot, need_number: int | None, answer: Reading | None) -> Answer:
        key = _key(asked, need_number)
        if answer is not None:
            del self._unclear[key]
            return Answer.RECORDED if answer.values else Answer.NOTHING_TO_RECORD
        self._unclear[key] += 1
        within = self._unclear[key] <= self._settings.reask_limit
        return Answer.ASK_AGAIN if within else Answer.HAND_OFF

    def _says_more(self, asked: Slot, guesses: Sequence[HeardText], reading: Reading) -> bool:
        return bool(leftover(asked, _best(guesses), reading.used, self._settings.reply_words))

    async def _ask_model(
        self, context: CallContext, asked: Slot | None, guesses: tuple[HeardText, ...]
    ) -> CallerWords | None:
        try:
            return await self._llm.complete(
                context,
                ModelRole.CONVERSATION,
                PROMPT,
                ReadCaller(asked=asked, guesses=guesses),
                CallerWords,
            )
        except (ModelUnavailable, ModelRefused, ReplyDidNotFit):
            return None

    async def _merge(
        self,
        context: CallContext,
        facts: CallFacts,
        words: CallerWords,
        guesses: tuple[HeardText, ...],
        asked: Slot,
        need_number: int | None,
        turn: int,
        read: Reading | None,
    ) -> _Merged:
        """The first need the model returns is the one we asked about, unless it is clearly
        another problem or only the answer said again. The others are new.

        What code read, or found to be both yes and no, the model does not get to change.
        """
        about, new = words.details(), words.needs
        if need_number is None:
            if new and _is_the_answer(words, asked, read):
                new = new[1:]
        elif new and not await self._is_another(
            context, facts, new[0], guesses, asked, need_number, read
        ):
            about, new = (*about, *new[0].details()), new[1:]
        settled = read is not None or (
            asked is Slot.WORKED_BEFORE and speaks_to(asked, _best(guesses), self._today)
        )
        answer, clash = None, False
        both = {Slot.RESOURCE, Slot.SERVICE} <= {slot for slot, _ in about}  # named together
        against: list[Slot] = []
        for slot, said in about:
            if slot is asked and settled:
                continue
            reading = await self._read_words(context, slot, said, guesses)
            if reading is not None:
                if not both:
                    reading = await self._completed(context, facts, reading, need_number)
                found = self._conflicts(facts, slot, reading, need_number)
                against += found
                facts = self._record(facts, slot, reading, turn, need_number)
                if slot is asked:
                    answer, clash = reading, bool(found)
        later = CallerWords(needs=new)
        facts, others = await self._add(context, facts, later, guesses, turn)
        return _Merged(facts, answer, clash, (*against, *others))

    async def _completed(
        self, context: CallContext, facts: CallFacts, reading: Reading, need_number: int | None
    ) -> Reading:
        """Keeps the workspace and the service of a need together.

        A new workspace brings its own service. A new service drops a workspace of another one.
        """
        need = next((need for need in facts.needs if need.number == need_number), None)
        values = dict(reading.values)
        if need is None or {Slot.RESOURCE, Slot.SERVICE} <= values.keys():
            return reading
        if Slot.SERVICE in values and need.resource is not None:
            fitting = await self._reader.service_of(context, need.resource.value)
            fits = fitting in (None, values[Slot.SERVICE])
            return reading if fits else replace(reading, unfit=(Slot.RESOURCE,))
        if Slot.RESOURCE not in values or need.service is None:
            return reading
        service = await self._reader.service_of(context, ResourceId(str(values[Slot.RESOURCE])))
        if service in (None, need.service.value):
            return reading
        return replace(reading, values=(*reading.values, (Slot.SERVICE, service)))

    async def _is_another(
        self,
        context: CallContext,
        facts: CallFacts,
        first: NeedWords,
        guesses: tuple[HeardText, ...],
        asked: Slot,
        need_number: int,
        read: Reading | None,
    ) -> bool:
        """Whether it is a whole problem with something else, not more about this need.

        A different name alone may be a correction, so that stays with the need.
        """
        said = dict(first.details())
        if (read is None and asked in said) or not {Slot.SYMPTOM, Slot.ACCESS_LEVEL} & set(said):
            return False
        just_read = dict(read.values) if read is not None else {}
        need = next(need for need in facts.needs if need.number == need_number)
        for slot, known in ((Slot.RESOURCE, need.resource), (Slot.SERVICE, need.service)):
            reading = await self._read_words(context, slot, said.get(slot, ""), guesses)
            named = dict(reading.values).get(slot) if reading is not None else None
            if named is not None and named == just_read.get(slot):
                return False  # it repeats the answer, even one that was not recorded
            if named is not None and known is not None:
                return named != known.value
            if named is not None and slot is Slot.SERVICE and need.resource is not None:
                fitting = await self._reader.service_of(context, need.resource.value)
                return fitting not in (None, named)
        return False

    async def _add(
        self,
        context: CallContext,
        facts: CallFacts,
        words: CallerWords,
        guesses: tuple[HeardText, ...],
        turn: int,
    ) -> tuple[CallFacts, tuple[Slot, ...]]:
        """Records the details of the call, and every need that is not known yet as a new one.

        Also returns the agreed details that were spoken against.
        """
        for slot, said in words.details():
            reading = await self._read_words(context, slot, said, guesses)
            if reading is not None:
                facts = self._record(facts, slot, reading, turn, None)
        against: list[Slot] = []
        before = facts.needs  # needs the model tells apart in one reply stay apart
        for need in words.needs:
            readings = []
            for slot, said in need.details():
                reading = await self._read_words(context, slot, said, guesses)
                if reading is not None:
                    readings.append((slot, reading))
            known = await self._known(context, before, readings)
            if known is None:
                # Triage classifies from these words, so they are what was most likely said.
                said_so = was_said(need.statement, _likeliest(guesses))
                facts = add_need(facts, RedactedText(need.statement) if said_so else _best(guesses))
            elif known.symptom is not None:  # "still freezing" says less than the first time
                readings = [each for each in readings if each[0] is not Slot.SYMPTOM]
            number = facts.needs[-1].number if known is None else known.number
            for slot, each in readings:
                reading = (
                    each if known is None else await self._completed(context, facts, each, number)
                )
                against += self._conflicts(facts, slot, reading, number)
                facts = self._record(facts, slot, reading, turn, number)
        return facts, tuple(against)

    async def _known(
        self, context: CallContext, needs: Sequence[Need], readings: Sequence[tuple[Slot, Reading]]
    ) -> Need | None:
        """The need that the caller only mentioned again, so one report is not worked twice."""
        said = {slot: value for _, reading in readings for slot, value in reading.values}
        for need in needs:
            if not asks_something_else(need, said) and await self._same_subject(
                context, need, said
            ):
                return need
        return None

    async def _same_subject(
        self, context: CallContext, need: Need, said: Mapping[Slot, object]
    ) -> bool:
        """By workspace if both name one, and otherwise by service."""
        workspace = need.resource.value if need.resource is not None else None
        if workspace is not None and Slot.RESOURCE in said:
            return workspace == said[Slot.RESOURCE]
        known = need.service.value if need.service is not None else None
        if known is None and workspace is not None:
            known = await self._reader.service_of(context, workspace)
        named = said.get(Slot.SERVICE)
        if named is None and Slot.RESOURCE in said:
            named = await self._reader.service_of(context, ResourceId(str(said[Slot.RESOURCE])))
        return known is not None and known == named

    async def _read_words(
        self, context: CallContext, slot: Slot, said: str, guesses: tuple[HeardText, ...]
    ) -> Reading | None:
        if len(spoken_words(said)) > self._settings.maximum_detail_words:
            return None  # comparing it with every guess would hold up the other calls
        if not was_said(said, guesses):
            return None  # the model made it up, or changed it
        if not means_the_same_alone(
            slot, said, guesses, self._settings.minimum_alignment, self._today
        ):
            return None  # it left out a word that matters, such as "not"
        places = aligned(said, guesses, self._settings.minimum_alignment)
        reading = await self._reader.read(context, slot, places, self._today)
        for _, value in reading.values if reading is not None else ():
            if isinstance(value, Location) and await self._reader.names_another_site(
                context, guesses, value
            ):
                return None  # it left out the site, and the building is not there
        return reading

    def _record(
        self, facts: CallFacts, slot: Slot, reading: Reading, turn: int, need_number: int | None
    ) -> CallFacts:
        """Nothing is recorded, not even in part, that goes against what the caller agreed to."""
        if self._conflicts(facts, slot, reading, need_number):
            return facts
        self._runners_up[_key(reading.named or slot, need_number)] = reading.runners_up
        if reading.none and need_number is not None:
            return cleared(facts, slot, need_number=need_number)
        if need_number is not None:
            for each in reading.unfit:
                facts = cleared(facts, each, need_number=need_number)
        for each, value in reading.values:
            facts = put(facts, each, value, turn=turn, need_number=need_number)
        return facts

    def _conflicts(
        self, facts: CallFacts, slot: Slot, reading: Reading, need_number: int | None
    ) -> tuple[Slot, ...]:
        """The agreed details that this goes against."""
        if reading.none:
            return (slot,) if has_agreed(facts, slot, need_number=need_number) else ()
        differs = [
            each
            for each, value in reading.values
            if keeps_another(facts, each, value, need_number=need_number)
            or (isinstance(value, Location) and self._site not in (None, value.site_id))
        ]
        unfit = [each for each in reading.unfit if has_agreed(facts, each, need_number=need_number)]
        return (*differs, *unfit)


def _key(slot: Slot, need_number: int | None) -> tuple[Slot, int | None]:
    return slot, None if of_the_call(slot) else need_number


def _is_the_answer(words: CallerWords, asked: Slot, read: Reading | None) -> bool:
    """Whether the first need, with no detail of its own, is only the answer to our question.

    It is about our question unless the answer is known and the need does not hold it.
    """
    first = words.needs[0]
    phrase = dict(words.details()).get(asked)
    answer = set(pieces(phrase)) if phrase else set(read.used if read else ())
    said = set(pieces(first.statement))
    return not first.details() and answer <= said and not _ASKING & (said - answer)


def _speech(events: Sequence[HeardEvent]) -> list[tuple[HeardText, ...]]:
    """The guesses for each thing said, without the empty ones."""
    said = [
        tuple(guess for guess in event.nbest if guess.text.strip())
        for event in events
        if isinstance(event, HeardSpeech)
    ]
    return [guesses for guesses in said if guesses]


def _best(guesses: Sequence[HeardText]) -> RedactedText:
    return max(guesses, key=lambda guess: guess.confidence).text


def _likeliest(guesses: Sequence[HeardText]) -> list[HeardText]:
    """More than one when they are equally likely."""
    highest = max(guess.confidence for guess in guesses)
    return [guess for guess in guesses if guess.confidence == highest]


def _said(spoken: Sequence[tuple[HeardText, ...]]) -> RedactedText:
    return _joined([_best(guesses) for guesses in spoken])


def _joined(parts: Sequence[RedactedText]) -> RedactedText:
    return RedactedText(" ".join(parts))
