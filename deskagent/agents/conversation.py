"""Turns what the caller says into facts (VOI-13).

Code reads a plain answer. The model reads the opening, and a reply that says more than the
answer, but it only copies out words: code checks they were said and looks the records up.
Everything is recorded as heard. A failed lookup is raised, for the orchestrator to handle.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from deskagent.agents.caller_reading import PROMPT, CallerWords, ReadCaller
from deskagent.agents.detail_reader import DetailReader, Reading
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
from deskagent.domain.conversation.filling import add_need, put, revised
from deskagent.domain.conversation.names import Match
from deskagent.domain.conversation.said import aligned, leftover, was_said
from deskagent.ports import LLMPort, ModelRefused, ModelUnavailable, ReplyDidNotFit


class Answer(StrEnum):
    RECORDED = "recorded"  # heard, and still to be read back
    NOTHING_TO_RECORD = "nothing_to_record"  # such as "no deadline", so do not ask again
    ASK_AGAIN = "ask_again"
    HAND_OFF = "hand_off"  # asked as often as we may
    UNRESOLVED = "unresolved"  # understood, but Conversation may not look it up
    NOT_SPOKEN = "not_spoken"  # silence, keypad or hangup


@dataclass(frozen=True)
class Understood:
    facts: CallFacts
    answer: Answer
    said: RedactedText | None = None  # the caller's words, when unresolved


class Conversation:
    """One per call: it counts unclear replies and keeps the names that came second."""

    def __init__(self, reader: DetailReader, llm: LLMPort, settings: ConversationSettings) -> None:
        self._reader = reader
        self._llm = llm
        self._settings = settings
        self._unclear: Counter[tuple[Slot, int | None]] = Counter()
        self._runners_up: dict[tuple[Slot, int | None], tuple[Match, ...]] = {}

    def runners_up(self, slot: Slot, need_number: int | None) -> tuple[Match, ...]:
        """What else the name could have been, best first, for when the caller says no."""
        return self._runners_up.get((slot, need_number), ())

    async def open(self, context: CallContext, opening: CallOpening) -> Understood:
        first = CallFacts(
            call_id=opening.call_id,
            revision=1,
            channel=opening.channel,
            started_at=opening.started_at,
        )
        facts = first
        for guesses in _speech(opening.events):
            words = await self._ask_model(context, None, guesses) or CallerWords()
            facts = await self._add(context, facts, words, guesses, turn=0)
            if not words.needs:  # keep what was said, and ask for one detail at a time
                facts = add_need(facts, _best(guesses))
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
            return Understood(facts, Answer.UNRESOLVED, _best(spoken[-1]))
        after, answer = facts, None
        for guesses in spoken:
            reading = await self._reader.read(context, asked, guesses)
            if reading is not None:
                after = self._record(after, asked, reading, reply.turn, need_number)
                answer = reading
            if reading is None or self._says_more(asked, guesses, reading):
                words = await self._ask_model(context, asked, guesses)
                if words is not None:
                    after, better = await self._merge(
                        context, after, words, guesses, asked, need_number, reply.turn
                    )
                    answer = better or answer
        return Understood(revised(facts, after), self._verdict(asked, need_number, answer))

    def _verdict(self, asked: Slot, need_number: int | None, answer: Reading | None) -> Answer:
        key = (asked, need_number)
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
    ) -> tuple[CallFacts, Reading | None]:
        """The first need the model returns is the one we asked about. Others are new."""
        about = words.details()
        others = words
        if need_number is not None and words.needs:
            about = (*about, *words.needs[0].details())
            others = words.model_copy(update={"needs": words.needs[1:]})
        answer = None
        for slot, said in about:
            reading = await self._read_words(context, slot, said, guesses)
            if reading is not None:
                facts = self._record(facts, slot, reading, turn, need_number)
                answer = reading if slot is asked else answer
        later = CallerWords(needs=others.needs)
        return await self._add(context, facts, later, guesses, turn), answer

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
        places = aligned(said, guesses, self._settings.minimum_alignment)
        return await self._reader.read(context, slot, places)

    def _record(
        self, facts: CallFacts, slot: Slot, reading: Reading, turn: int, need_number: int | None
    ) -> CallFacts:
        self._runners_up[slot, need_number] = reading.runners_up
        for each, value in reading.values:
            facts = put(facts, each, value, turn=turn, need_number=need_number)
        return facts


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
