"""Turns what the caller says into facts (VOI-13).

Code reads a plain answer. The model reads the opening, and a reply that says more than the
answer, but it only copies out words: code checks they were said and looks the records up.
Everything is recorded as heard. A failed lookup is raised, for the orchestrator to handle.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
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
    ModelRole,
    RedactedText,
    Slot,
)
from deskagent.domain.conversation.config import ConversationSettings
from deskagent.domain.conversation.details import speaks_to
from deskagent.domain.conversation.filling import (
    add_need,
    cleared,
    has_agreed,
    keeps_another,
    of_the_call,
    put,
    revised,
)
from deskagent.domain.conversation.names import Match
from deskagent.domain.conversation.numbers import pieces
from deskagent.domain.conversation.said import (
    aligned,
    leftover,
    means_the_same_alone,
    was_said,
)
from deskagent.ports import AgentPorts, LLMPort, ModelRefused, ModelUnavailable, ReplyDidNotFit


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


class Conversation:
    """One per call: it counts unclear replies and keeps the names that came second."""

    def __init__(self, reader: DetailReader, llm: LLMPort, settings: ConversationSettings) -> None:
        self._reader = reader
        self._llm = llm
        self._settings = settings
        self._unclear: Counter[tuple[Slot, int | None]] = Counter()
        self._runners_up: dict[tuple[Slot, int | None], tuple[Match, ...]] = {}

    @classmethod
    def for_call(cls, ports: AgentPorts, llm: LLMPort, settings: ConversationSettings) -> Self:
        """The ports of one call. The guard ties them to it, so nothing here outlives the call."""
        finder = NameFinder(ports.catalog, ports.directory, settings.names)
        return cls(DetailReader(finder, ports.catalog, ports.directory, settings), llm, settings)

    def runners_up(self, slot: Slot, need_number: int | None) -> tuple[Match, ...]:
        """What else the name could have been, best first, for when the caller says no."""
        return self._runners_up.get(_key(slot, need_number), ())

    async def open(self, context: CallContext, opening: CallOpening) -> Understood:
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
                facts = await self._add(context, facts, words, guesses, turn=0)
        # What no model read is kept as one need, and so is a call in which no need was found.
        kept = unread if unread or facts.needs else [_best(guesses) for guesses in spoken]
        if kept:
            facts = add_need(facts, _joined(kept))
        answer = Answer.RECORDED if facts.needs else Answer.NOT_SPOKEN
        return Understood(revised(first, facts), answer)

    async def hear(
        self,
        context: CallContext,
        facts: CallFacts,
        asked: Slot,
        need_number: int | None,
        reply: HeardReply,
    ) -> Understood:
        """Reads the reply to a question about one detail."""
        spoken = _speech(reply.events)
        if not spoken:
            return Understood(facts, Answer.NOT_SPOKEN)
        if asked is Slot.DEVICE:
            return Understood(facts, Answer.UNRESOLVED, _said(spoken))
        after, answer, conflict = facts, None, False
        for guesses in spoken:
            reading = await self._reader.read(context, asked, guesses)
            readings = [reading] if reading is not None else []
            if reading is not None:
                after = self._record(after, asked, reading, reply.turn, need_number)
            if reading is None or self._says_more(asked, guesses, reading):
                words = await self._ask_model(context, asked, guesses)
                if words is not None:
                    after, better = await self._merge(
                        context, after, words, guesses, asked, need_number, reply.turn, reading
                    )
                    readings += [better] if better is not None else []
            for each in readings:
                answer = each
                conflict = conflict or _conflicts(facts, asked, each, need_number)
        if conflict:
            del self._unclear[_key(asked, need_number)]
            return Understood(revised(facts, after), Answer.CONFLICTS, _said(spoken))
        return Understood(revised(facts, after), self._verdict(asked, need_number, answer))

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
    ) -> tuple[CallFacts, Reading | None]:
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
            asked is Slot.WORKED_BEFORE and speaks_to(asked, _best(guesses))
        )
        answer = None
        for slot, said in about:
            if slot is asked and settled:
                continue
            reading = await self._read_words(context, slot, said, guesses)
            if reading is not None:
                facts = self._record(facts, slot, reading, turn, need_number)
                answer = reading if slot is asked else answer
        later = CallerWords(needs=new)
        return await self._add(context, facts, later, guesses, turn), answer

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
        """Whether it does not answer us, and is a whole problem with something else.

        A different name alone may be a correction, so that stays with the need.
        """
        said = dict(first.details())
        if read is not None or asked in said or not {Slot.SYMPTOM, Slot.ACCESS_LEVEL} & set(said):
            return False
        need = next(need for need in facts.needs if need.number == need_number)
        for slot, known in ((Slot.RESOURCE, need.resource), (Slot.SERVICE, need.service)):
            reading = await self._read_words(context, slot, said.get(slot, ""), guesses)
            named = dict(reading.values).get(slot) if reading is not None else None
            if named is not None and known is not None:
                return named != known.value
            if named is not None and slot is Slot.SERVICE and need.resource is not None:
                return named != await self._reader.service_of(context, need.resource.value)
        return False

    async def _add(
        self,
        context: CallContext,
        facts: CallFacts,
        words: CallerWords,
        guesses: tuple[HeardText, ...],
        turn: int,
    ) -> CallFacts:
        """Records every need as a new one, and the details of the call."""
        for slot, said in words.details():
            reading = await self._read_words(context, slot, said, guesses)
            if reading is not None:
                facts = self._record(facts, slot, reading, turn, None)
        for need in words.needs:
            said_so = was_said(need.statement, guesses)
            facts = add_need(facts, RedactedText(need.statement) if said_so else _best(guesses))
            number = facts.needs[-1].number
            for slot, said in need.details():
                reading = await self._read_words(context, slot, said, guesses)
                if reading is not None:
                    facts = self._record(facts, slot, reading, turn, number)
        return facts

    async def _read_words(
        self, context: CallContext, slot: Slot, said: str, guesses: tuple[HeardText, ...]
    ) -> Reading | None:
        if not was_said(said, guesses):
            return None  # the model made it up, or changed it
        if not means_the_same_alone(slot, said, guesses):
            return None  # it left out a word that matters, such as "not"
        places = aligned(said, guesses, self._settings.minimum_alignment)
        return await self._reader.read(context, slot, places)

    def _record(
        self, facts: CallFacts, slot: Slot, reading: Reading, turn: int, need_number: int | None
    ) -> CallFacts:
        """Nothing is recorded, not even in part, that goes against what the caller agreed to."""
        if _conflicts(facts, slot, reading, need_number):
            return facts
        self._runners_up[_key(reading.named or slot, need_number)] = reading.runners_up
        if reading.none and need_number is not None:
            return cleared(facts, slot, need_number=need_number)
        for each, value in reading.values:
            facts = put(facts, each, value, turn=turn, need_number=need_number)
        return facts


def _key(slot: Slot, need_number: int | None) -> tuple[Slot, int | None]:
    return slot, None if of_the_call(slot) else need_number


def _conflicts(facts: CallFacts, slot: Slot, reading: Reading, need_number: int | None) -> bool:
    if reading.none:
        return has_agreed(facts, slot, need_number=need_number)
    return any(
        keeps_another(facts, each, value, need_number=need_number) for each, value in reading.values
    )


def _is_the_answer(words: CallerWords, asked: Slot, read: Reading | None) -> bool:
    """Whether the first need, with no detail of its own, is only the answer to our question.

    It is about our question unless the answer is known and the need does not hold it.
    """
    first = words.needs[0]
    phrase = dict(words.details()).get(asked)
    answer = set(pieces(phrase)) if phrase else set(read.used if read else ())
    return not first.details() and answer <= set(pieces(first.statement))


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


def _said(spoken: Sequence[tuple[HeardText, ...]]) -> RedactedText:
    return _joined([_best(guesses) for guesses in spoken])


def _joined(parts: Sequence[RedactedText]) -> RedactedText:
    return RedactedText(" ".join(parts))
