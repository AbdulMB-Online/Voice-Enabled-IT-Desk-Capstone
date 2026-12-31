"""Asks a model for the value in an answer that no rule can read (VOI-36)."""

from collections.abc import Collection
from dataclasses import dataclass

from deskagent.agents.detail_reader import DetailReader, Reading
from deskagent.contracts import CallContext, HeardText, ModelRole, Slot
from deskagent.domain.conversation.answer_question import (
    ASKED_OF_A_MODEL,
    AnswerQuestion,
    AnswerRead,
    says_unclear,
    settled,
)
from deskagent.domain.conversation.names import Candidate
from deskagent.domain.conversation.numbers import pieces
from deskagent.ports import LLMPort, ModelRefused, ModelUnavailable, ReplyDidNotFit

ANSWER_PROMPT = "read_answer"


@dataclass(frozen=True)
class WorkedOut:
    reading: Reading | None = None  # only a proposal, until the caller agrees to it
    unclear: bool = False  # a head count that the model says has no number in it


class AnswerReader:
    def __init__(self, reader: DetailReader, llm: LLMPort, minimum_alignment: float) -> None:
        self._reader = reader
        self._llm = llm
        self._minimum = minimum_alignment

    async def work_out(
        self,
        context: CallContext,
        slot: Slot,
        question: str,
        said: tuple[tuple[HeardText, ...], ...],
        turned_down: Collection[object],
    ) -> WorkedOut:
        """Nothing when no model answers, or when its value fails a check."""
        heard = (word for guesses in said for guess in guesses for word in pieces(guess.text))
        if slot not in ASKED_OF_A_MODEL or not said or "withheld" in heard:
            return WorkedOut()  # what was withheld may have been a secret
        services = await self._reader.known_services(context) if slot is Slot.SERVICE else ()
        if slot is Slot.SERVICE and not services:
            return WorkedOut()
        asked = AnswerQuestion(
            asked=slot,
            question=question,
            said=said,
            services=tuple(service.name for service in services),
        )
        try:
            read = await self._llm.complete(
                context, ModelRole.CONVERSATION, ANSWER_PROMPT, asked, AnswerRead
            )
        except (ModelUnavailable, ModelRefused, ReplyDidNotFit):
            return WorkedOut()
        value = settled(read, asked, self._minimum)
        if value is None:
            return WorkedOut(unclear=says_unclear(read, slot))
        reading = await self._reading(context, slot, value, services)
        if reading is None or dict(reading.values)[slot] in turned_down:
            return WorkedOut()
        return WorkedOut(reading)

    async def _reading(
        self, context: CallContext, slot: Slot, value: str, services: tuple[Candidate, ...]
    ) -> Reading | None:
        if slot is Slot.SCOPE:
            return Reading(((slot, int(value)),))
        if slot is Slot.PRINCIPAL:
            return await self._reader.person_named(context, value)
        key = next(service.key for service in services if service.name == value)
        return Reading(((slot, key),), named=slot)
