"""Turns what the caller says into facts (VOI-13).

Code reads a plain answer. The model reads the opening, and a reply that says more than the
answer, but it only copies out words: code checks they were said and looks the records up.
Three questions go further (VOI-36): a model may work out how many people, which service or who
an answer means, when no rule can read it. Everything is recorded as heard. A failed lookup is
raised, for the orchestrator to handle.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from typing import Self

from deskagent.agents.answer_reader import AnswerReader
from deskagent.agents.caller_reading import PROMPT, CallerWords, NeedWords, ReadCaller
from deskagent.agents.detail_reader import DetailReader, Reading
from deskagent.agents.name_finder import NameFinder
from deskagent.contracts import (
    CallContext,
    CallFacts,
    CallOpening,
    DetailStatus,
    HeardEvent,
    HeardReply,
    HeardSpeech,
    HeardText,
    Location,
    ModelRole,
    Need,
    RedactedText,
    ResourceId,
    Slot,
)
from deskagent.domain.conversation.config import ConversationSettings
from deskagent.domain.conversation.consent import nothing_against
from deskagent.domain.conversation.details import speaks_to
from deskagent.domain.conversation.filling import (
    add_need,
    asks_something_else,
    cleared,
    detail_of,
    of_the_call,
    put,
    revised,
)
from deskagent.domain.conversation.names import Match
from deskagent.domain.conversation.names import words as spoken_words
from deskagent.domain.conversation.numbers import pieces, ticket_words
from deskagent.domain.conversation.pauses import joined
from deskagent.domain.conversation.reply_question import (
    ReplyMeaning,
    ReplyQuestion,
    ReplyRead,
)
from deskagent.domain.conversation.said import (
    aligned,
    leftover,
    means_the_same_alone,
    said_after,
    was_said,
    was_stated,
)
from deskagent.ports import AgentPorts, LLMPort, ModelRefused, ModelUnavailable, ReplyDidNotFit

REPLY_PROMPT = "read_reply"
# Said of any trouble, so they do not tell one problem from another.
_ANY_TROUBLE = frozenset(
    {"keeps", "keep", "getting", "wont", "will", "cannot", "cant", "stopped", "working", "work"}
    | {"doesnt", "does", "isnt", "still", "again", "always", "broken", "down", "fails", "failing"}
    | {"failed", "problem", "issue"}
)
_DEVICE = frozenset({"laptop", "computer", "machine", "pc", "desktop"})
_SOMETHING_ELSE = frozenset({"access", "service", "workspace"})  # filler, except in a problem
_BEFORE_A_NAME = frozenset({"the", "our", "its", "about"})  # they say nothing of what is wanted
_SAME_LETTERS = 4  # "freezes" and "freezing"
_BROKEN = frozenset({"broken", "down"})
_CIRCUMSTANCE = frozenset({"when", "whenever", "while", "if", "after"})
# Words of a request. A statement with one is kept, even if it also holds the answer.
_ASKING = frozenset(
    {"also", "want", "wanted", "need", "help", "request", "ticket", "status", "update", "problem"}
    | {"issue", "access", "cant", "broken", "down"}
)


class Answer(StrEnum):
    RECORDED = "recorded"  # heard, and still to be read back
    NOTHING_TO_RECORD = "nothing_to_record"  # such as "no deadline", so do not ask again
    ASK_AGAIN = "ask_again"
    ASK_ROUGHLY = "ask_roughly"  # a head count that was given without a number
    UNRESOLVED = "unresolved"  # understood, but Conversation may not look it up
    NOT_SPOKEN = "not_spoken"  # silence, keypad or hangup


@dataclass(frozen=True)
class Understood:
    facts: CallFacts
    answer: Answer
    said: RedactedText | None = None  # the caller's words, when unresolved
    degraded: bool = False  # a model was needed and none answered, so code alone read this


@dataclass(frozen=True)
class _Merged:
    """What the model's words added to the facts."""

    facts: CallFacts
    answer: Reading | None  # to the detail we asked about


class Conversation:
    """One per call: it keeps the names that came second."""

    def __init__(self, reader: DetailReader, llm: LLMPort, settings: ConversationSettings) -> None:
        self._reader = reader
        self._llm = llm
        self._answers = AnswerReader(reader, llm, settings.minimum_alignment)
        self._settings = settings
        self._today: date | None = None  # the day the call started, never the clock
        self._runners_up: dict[tuple[Slot, int | None], tuple[Match, ...]] = {}
        # Every value of the call that did not get a yes. A model never offers one again.
        self._turned_down: dict[tuple[Slot, int | None], list[object]] = {}

    @classmethod
    def for_call(cls, ports: AgentPorts, llm: LLMPort, settings: ConversationSettings) -> Self:
        """The ports of one call. The guard ties them to it, so nothing here outlives the call."""
        finder = NameFinder(ports.catalog, ports.directory, settings.names)
        return cls(DetailReader(finder, ports.directory, settings), llm, settings)

    async def could_be_a_yes(self, context: CallContext, reply: HeardReply) -> bool:
        """Whether a reply to a read-back agrees in words that no rule knows."""
        spoken = _speech(reply.events)
        if not nothing_against(spoken, self._settings.longest_unlisted_yes):
            return False
        # Part of a name may be a correction that was only half heard.
        guesses = [guess for each in spoken for guess in each]
        return not await self._reader.names_something(context, guesses)

    async def meaning_of(
        self, context: CallContext, question: str, reply: HeardReply
    ) -> ReplyMeaning:
        """What a model makes of a reply that no rule can read. NEITHER if none answers."""
        spoken = tuple(_speech(reply.events))
        heard = (word for each in spoken for guess in each for word in pieces(guess.text))
        if not spoken or "withheld" in heard:  # it may have held a secret
            return ReplyMeaning.NEITHER
        try:
            read = await self._llm.complete(
                context,
                ModelRole.CONVERSATION,
                REPLY_PROMPT,
                ReplyQuestion(question=question, said=spoken),
                ReplyRead,
            )
        except (ModelUnavailable, ModelRefused, ReplyDidNotFit):
            return ReplyMeaning.NEITHER
        return read.answer

    async def names_a_value(
        self, context: CallContext, facts: CallFacts, slot: Slot, reply: HeardReply
    ) -> bool:
        """Whether code finds a value for this detail in the reply. Nothing is recorded."""
        today = facts.started_at.date()
        for guesses in _speech(reply.events):
            reading = await self._reader.read(context, slot, guesses, today)
            if reading is not None and reading.values:
                return True
        return False

    def turned_down(self, slot: Slot, need_number: int | None, value: object) -> None:
        self._turned_down.setdefault(_key(slot, need_number), []).append(value)

    def runners_up(self, slot: Slot, need_number: int | None) -> tuple[Match, ...]:
        """What else the name could have been, best first, for when the caller says no."""
        return self._runners_up.get(_key(slot, need_number), ())

    async def correct(
        self,
        context: CallContext,
        facts: CallFacts,
        slots: Sequence[Slot],
        need_number: int,
        reply: HeardReply,
    ) -> CallFacts:
        """What the caller changed when asked something else.

        Code looks among these details, the likeliest first, and the model for anything.
        """
        self._today = facts.started_at.date()
        after = facts
        first = slots[0]
        for guesses in _speech(reply.events):
            read = None  # what code found for the first of them
            readings = {}
            for slot in slots:
                reading = await self._reader.read(context, slot, guesses, self._today)
                # "I don't know the number" does not take the ticket away.
                if reading is not None and (reading.values or slot is Slot.DEADLINE):
                    readings[slot] = reading
            for slot, reading in _closest_name(readings).items():
                reading = await self._completed(context, after, reading, need_number)
                after = self._record(after, slot, reading, reply.turn, need_number)
                read = reading if slot is first else read
            words = await self._ask_model(context, first, guesses)
            if words is not None:
                merged = await self._merge(
                    context, after, words, guesses, first, need_number, reply.turn, read
                )
                after = merged.facts
        for slot in slots:
            old = detail_of(facts, slot, need_number=need_number)
            if old is not None and old != detail_of(after, slot, need_number=need_number):
                self.turned_down(slot, need_number, old.value)
        return revised(facts, after)

    async def key_in(
        self,
        context: CallContext,
        facts: CallFacts,
        slot: Slot,
        need_number: int | None,
        digits: RedactedText,
        turn: int,
    ) -> CallFacts | None:
        """None when the digits cannot be such a number."""
        exact = HeardText(text=digits, confidence=1)
        reading = await self._reader.read(context, slot, [exact])
        if reading is None or not reading.values:
            return None
        value = dict(reading.values)[slot]
        keyed = DetailStatus.KEYED
        return revised(
            facts, put(facts, slot, value, turn=turn, need_number=need_number, status=keyed)
        )

    def second_choice(
        self,
        facts: CallFacts,
        slot: Slot,
        need_number: int | None,
        turn: int,
        refused: Collection[object],
    ) -> CallFacts:
        """With the closest other name put in, still only heard, if there is one."""
        found = self.runners_up(slot, need_number)
        others = (self._reader.value_of(slot, match.key) for match in found)
        value = next((other for other in others if other not in refused), None)
        if value is None:
            return facts
        return revised(facts, put(facts, slot, value, turn=turn, need_number=need_number))

    async def open(self, context: CallContext, opening: CallOpening) -> Understood:
        self._today = opening.started_at.date()
        first = CallFacts(
            call_id=opening.call_id,
            revision=1,
            channel=opening.channel,
            started_at=opening.started_at,
        )
        facts = first
        guesses = joined(_speech(opening.events))
        if not guesses:
            return Understood(first, Answer.NOT_SPOKEN)
        words = await self._ask_model(context, None, guesses)
        if words is not None:
            facts = await self._add(context, facts, words, guesses, turn=0)
        if not facts.needs:  # no model read it, or it found nothing the caller wants
            facts = add_need(facts, _best(guesses))
            # Their words are the whole need, so a ticket number or a deadline in them is this
            # need's. Both are only heard, and read back before anything uses them.
            number = facts.needs[0].number
            whole = NeedWords(statement=facts.needs[0].statement)
            ticket = await self._missed_ticket(context, whole, guesses, alone=True)
            if ticket is not None:
                facts = self._record(facts, Slot.TICKET_REF, ticket, 0, number)
            by = await self._read_words(context, Slot.DEADLINE, whole.statement, guesses)
            if by is not None and by.values:
                facts = self._record(facts, Slot.DEADLINE, by, 0, number)
        facts = await self._with_a_service_named_alone(context, facts, guesses)
        return Understood(revised(first, facts), Answer.RECORDED, degraded=words is None)

    async def _with_a_service_named_alone(
        self, context: CallContext, facts: CallFacts, guesses: tuple[HeardText, ...]
    ) -> CallFacts:
        """ "Hello, the vpn": one word of a service's name and nothing else names that service,
        as it does in an answer to "which service is it". It is only heard, so the whole name
        is read back before anything uses it. An opening that says more is left as it is."""
        if len(facts.needs) != 1 or _has_a_detail(facts.needs[0]):
            return facts
        # Not the name search's filler: "need", "access" and "withheld" are in it.
        ordinary = self._settings.reply_words - self._settings.names.filler_words
        nothing = ordinary | _BEFORE_A_NAME
        reading = await self._reader.service_named_alone(context, guesses, nothing)
        if reading is None:
            return facts
        return self._record(facts, Slot.SERVICE, reading, 0, facts.needs[0].number)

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
        after, answer = facts, None
        degraded = False
        for guesses in spoken:
            reading = await self._reader.read(context, asked, guesses, self._today, answering=True)
            if reading is not None:
                reading = await self._completed(context, after, reading, need_number)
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
        return Understood(revised(facts, after), _verdict(answer), degraded=degraded)

    async def work_out(
        self,
        context: CallContext,
        facts: CallFacts,
        asked: Slot,
        need_number: int | None,
        question: str,
        reply: HeardReply,
    ) -> Understood:
        """What a model makes of an answer to this question that `hear` could not read. It is
        only heard, as any other value, so the caller has to agree to it."""
        said = tuple(_speech(reply.events))
        refused = self._turned_down.get(_key(asked, need_number), ())
        found = await self._answers.work_out(context, asked, question, said, refused)
        if found.reading is None:
            again = Answer.ASK_ROUGHLY if found.unclear else Answer.ASK_AGAIN
            return Understood(facts, again)
        reading = await self._completed(context, facts, found.reading, need_number)
        after = self._record(facts, asked, reading, reply.turn, need_number)
        return Understood(revised(facts, after), Answer.RECORDED)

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
            if new and self._adds_nothing(facts, words, asked, read):
                new = new[1:]
        elif new and not await self._is_another(
            context, facts, new[0], guesses, asked, need_number, read
        ):
            about, new = (*about, *new[0].details()), new[1:]
        settled = read is not None or (
            asked is Slot.WORKED_BEFORE and speaks_to(asked, _best(guesses), self._today)
        )
        answer = None
        readings = {}
        keeps_symptom = asked is not Slot.SYMPTOM and _tells_who_else_has_it(
            facts, need_number, dict(about)
        )
        for slot, said in about:
            if (slot is asked and settled) or (slot is Slot.SYMPTOM and keeps_symptom):
                continue
            reading = await self._read_words(context, slot, said, guesses)
            if reading is not None:
                readings[slot] = reading
        both = {Slot.RESOURCE, Slot.SERVICE} <= readings.keys()  # named together, both meant
        for slot, reading in readings.items():
            if not both:
                reading = await self._completed(context, facts, reading, need_number)
            facts = self._record(facts, slot, reading, turn, need_number)
            if slot is asked:
                answer = reading
        later = CallerWords(needs=new)
        return _Merged(await self._add(context, facts, later, guesses, turn), answer)

    def _adds_nothing(
        self, facts: CallFacts, words: CallerWords, asked: Slot, read: Reading | None
    ) -> bool:
        """Whether the first need is only the answer to our question, or a problem we know.

        With no detail of its own it is about our question, unless the answer is known and the
        need does not hold it, or it tells of trouble.
        """
        first = words.needs[0]
        phrase = dict(words.details()).get(asked)
        answer = set(pieces(phrase)) if phrase else set(read.used if read else ())
        said = set(pieces(first.statement))
        trouble = _until_trouble(pieces(first.statement), self._settings.trouble_signs)
        if (trouble or _BROKEN & said) and self._is_told_again(facts, first, answer):
            return True
        if trouble:
            return False
        return not first.details() and answer <= said and not _ASKING & (said - answer)

    def _is_told_again(self, facts: CallFacts, need: NeedWords, answer: set[str]) -> bool:
        """Whether all it tells of is trouble we have. In doubt it is new, so nothing is lost."""
        if not {slot for slot, _ in need.details()} <= {Slot.SYMPTOM}:
            return False
        signs = self._settings.trouble_signs | _BROKEN
        told = [word for word in pieces(need.statement) if word not in answer]
        ordinary = (self._settings.reply_words - _SOMETHING_ELSE) | _ANY_TROUBLE
        return _same_trouble(
            told, [pieces(each.statement) for each in facts.needs], signs, ordinary
        )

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
    ) -> CallFacts:
        """Records the details of the call, and every need that is not known yet as a new one."""
        for slot, said in words.details():
            reading = await self._read_words(context, slot, said, guesses)
            if reading is not None:
                facts = self._record(facts, slot, reading, turn, None)
        before = facts.needs  # needs the model tells apart in one reply stay apart
        told = _told_apart(words.needs, guesses)
        for need in told:
            readings = []
            for slot, said in need.details():
                reading = await self._read_words(context, slot, said, guesses)
                if reading is not None:
                    readings.append((slot, reading))
            ticket = await self._missed_ticket(context, need, guesses, alone=len(told) == 1)
            if ticket is not None:
                readings.append((Slot.TICKET_REF, ticket))
            known = await self._known(context, before, readings) or _with_the_same_ticket(
                facts.needs[len(before) :], readings
            )
            if known is None:
                # Triage classifies from these words, so they are what was most likely said.
                said_so = was_stated(need.statement, _likeliest(guesses))
                facts = add_need(facts, RedactedText(need.statement) if said_so else _best(guesses))
            elif known.symptom is not None:  # "still freezing" says less than the first time
                readings = [each for each in readings if each[0] is not Slot.SYMPTOM]
            number = facts.needs[-1].number if known is None else known.number
            for slot, each in readings:
                reading = (
                    each if known is None else await self._completed(context, facts, each, number)
                )
                facts = self._record(facts, slot, reading, turn, number)
        return facts

    async def _missed_ticket(
        self,
        context: CallContext,
        need: NeedWords,
        guesses: tuple[HeardText, ...],
        *,
        alone: bool,
    ) -> Reading | None:
        """A ticket number the model left in the statement, because "IT" is heard as "it".

        With one need, all that was said is about it, so the number may be outside its words.
        """
        if any(slot is Slot.TICKET_REF for slot, _ in need.details()):
            return None
        words = ticket_words(need.statement) or (ticket_words(_best(guesses)) if alone else None)
        if words is None:
            return None
        reading = await self._read_words(context, Slot.TICKET_REF, words, guesses)
        return reading if reading is not None and reading.values else None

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
        self._runners_up[_key(reading.named or slot, need_number)] = reading.runners_up
        if reading.none and need_number is not None:
            return cleared(facts, slot, need_number=need_number)
        if need_number is not None:
            for each in reading.unfit:
                facts = cleared(facts, each, need_number=need_number)
        for each, value in reading.values:
            facts = put(facts, each, value, turn=turn, need_number=need_number)
        return facts


def _tells_who_else_has_it(
    facts: CallFacts, need_number: int | None, said: Mapping[Slot, str]
) -> bool:
    """Whether a symptom comes with a head count, for a problem whose symptom we have.

    "Two others have lost it too" says how many, and less about the problem than the first time.
    """
    known = detail_of(facts, Slot.SYMPTOM, need_number=need_number)
    return known is not None and Slot.SCOPE in said


def _until_trouble(said: Sequence[str], signs: Collection[str]) -> Sequence[str]:
    """What has the trouble, and the trouble: "my laptop keeps freezing", without "in mail"."""
    text = f" {' '.join(said)} "
    ends = [text.rfind(f" {sign} ") + len(sign) + 1 for sign in signs if f" {sign} " in text]
    return text[: max(ends)].split() if ends else ()


def _telling(said: Sequence[str], ordinary: Collection[str]) -> set[str]:
    """The words that tell one problem from another, by how they start."""
    return {word[:_SAME_LETTERS] for word in said if word not in ordinary}


def _same_trouble(
    said: Sequence[str],
    needs: Sequence[Sequence[str]],
    signs: Collection[str],
    ordinary: Collection[str],
) -> bool:
    """Whether a need we have is the same trouble with the same thing."""
    device = _telling(sorted(_DEVICE), ())
    troubles = _telling(" ".join(signs).split(), ())
    telling = _telling(said, ordinary)
    if not telling:  # "it is down" can only mean a problem if we know of nothing else
        return bool(needs) and all(
            _until_trouble(need, signs) and "access" not in need for need in needs
        )
    about = _telling(_until_trouble(said, signs), ordinary)
    for need in needs:
        main = _until_trouble(need, signs)
        known = _telling(main, ordinary)
        if not main or _CIRCUMSTANCE & set(main):
            continue
        if not telling & device <= known and known - troubles:
            continue  # it has the same trouble, but with something else
        if telling <= device:
            if telling <= known <= device | troubles:
                return True
        elif telling - device <= _telling(need, ordinary) and about - device <= known:
            return True
    return False


def _closest_name(readings: Mapping[Slot, Reading]) -> dict[Slot, Reading]:
    """One name can sound like a building and a workspace. Only the closest was meant."""
    named = {slot: reading.score for slot, reading in readings.items() if reading.named}
    closest = max(named, key=lambda slot: named[slot], default=None)
    return {slot: r for slot, r in readings.items() if slot not in named or slot is closest}


def _verdict(answer: Reading | None) -> Answer:
    if answer is None:
        return Answer.ASK_AGAIN
    return Answer.RECORDED if answer.values else Answer.NOTHING_TO_RECORD


def _key(slot: Slot, need_number: int | None) -> tuple[Slot, int | None]:
    return slot, None if of_the_call(slot) else need_number


def _speech(events: Sequence[HeardEvent]) -> list[tuple[HeardText, ...]]:
    """The guesses for each thing said, without the empty ones."""
    said = [
        tuple(guess for guess in event.nbest if guess.text.strip())
        for event in events
        if isinstance(event, HeardSpeech)
    ]
    return [guesses for guesses in said if guesses]


def _told_apart(needs: Sequence[NeedWords], guesses: Sequence[HeardText]) -> tuple[NeedWords, ...]:
    """The needs a model returned, with a ticket number given back to the words it was said in.

    A model can put a ticket number with a need for access whose own words do not hold it:
    "I need access to Larkspur Glen, and I have more for IT-4712". The number then belongs to
    what was said after that need, which is a need of its own.
    """
    told: list[NeedWords] = []
    for need in needs:
        rest = _after_an_access_need(need, guesses)
        if rest is None:
            told.append(need)
        else:
            told.append(need.model_copy(update={"ticket_ref": None}))
            told.append(NeedWords(statement=rest, ticket_ref=need.ticket_ref))
    return tuple(told)


def _after_an_access_need(need: NeedWords, guesses: Sequence[HeardText]) -> str | None:
    """What was said after a need for access, when that holds its ticket number and it does not."""
    number = need.ticket_ref
    if not number or not (need.resource or need.access_level) or _holds(need.statement, number):
        return None
    rest = said_after(need.statement, _best(guesses))
    return rest if rest is not None and _holds(rest, number) else None


def _holds(text: str, phrase: str) -> bool:
    return was_said(phrase, [HeardText(text=RedactedText(text), confidence=1.0)])


def _with_the_same_ticket(
    needs: Sequence[Need], readings: Sequence[tuple[Slot, Reading]]
) -> Need | None:
    """A need told apart in this same reply that names the same ticket. A ticket is one record,
    so its status and a note on it are one thing to do."""
    named = {
        value
        for _, reading in readings
        for slot, value in reading.values
        if slot is Slot.TICKET_REF
    }
    return next(
        (need for need in needs if need.ticket_ref is not None and need.ticket_ref.value in named),
        None,
    )


def _has_a_detail(need: Need) -> bool:
    details = need.model_dump(exclude={"number", "statement"})
    return any(value is not None for value in details.values())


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
