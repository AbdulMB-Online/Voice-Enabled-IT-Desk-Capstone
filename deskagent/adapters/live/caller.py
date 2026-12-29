"""The caller on a live call: a person on the voice line, with the mock service kept in step.

Every turn also goes to the service, whose scripted reply no agent ever sees. A write needs the
person's yes, which the guard gateway checks, and the service's, which `Agreements` holds.
Decisions: docs/adr/VOI-12-live-voice.md.
"""

from contextlib import suppress
from dataclasses import dataclass

from deskagent.adapters.live.agreements import Agreements
from deskagent.adapters.live.holding import Holding
from deskagent.adapters.live.replies import interrupted, is_a_yes, says_only
from deskagent.contracts import (
    AgentTurn,
    CallContext,
    CallerEvent,
    CallStart,
    CloseTurn,
    ConfirmActionTurn,
    HangupEvent,
    HoldTurn,
    InformTurn,
    InstructTurn,
    NoInputEvent,
    ReplyTimeTrace,
    Slot,
)
from deskagent.contracts.turns import KEYPAD_SLOTS
from deskagent.observability.tracer import Tracer
from deskagent.ports import (
    CallerChannel,
    Heard,
    PortError,
    SpeechLost,
    SpeechSwitched,
    Timer,
    VoiceLine,
)


@dataclass(frozen=True)
class LiveWords:
    greeting: str
    app_offer: str
    app_replies: frozenset[str]  # all that a reply about only the app, or the line, holds
    holding: str
    still_holding: str


@dataclass(frozen=True)
class Pace:
    """In seconds, except for the repeats."""

    answer: float  # for the caller to begin to answer
    step: float  # for them to try a step and say how it went
    holding: float  # before the first holding phrase
    still_holding: float  # between that and the second
    repeats: int  # of one question that keeps being cut off, before speech counts as lost


class LiveCaller:
    """One per call."""

    def __init__(
        self,
        service: CallerChannel,
        voice: VoiceLine,
        agreements: Agreements,
        tracer: Tracer,
        timer: Timer,
        words: LiveWords,
        pace: Pace,
    ) -> None:
        self._service = service
        self._voice = voice
        self._agreements = agreements
        self._tracer = tracer
        self._words = words
        self._pace = pace
        self._holding = Holding(
            voice,
            timer,
            ((pace.holding, words.holding), (pace.still_holding, words.still_holding)),
        )
        self._stopped: float | None = None  # when the caller last finished speaking
        self._switches = 0  # as they were when the last question was answered
        self._lost = False
        self._open = False  # at the service, by us

    async def start(self, context: CallContext) -> CallStart:
        """The script's opening is dropped: the person says what they are calling about."""
        started = await self._service.start(context)
        self._open = True
        return started.model_copy(update={"events": await self._greet(context)})

    async def turn(self, context: CallContext, turn: AgentTurn) -> tuple[CallerEvent, ...]:
        if isinstance(turn, CloseTurn):
            return await self._close(context, turn)
        if self._lost:
            raise SpeechLost
        await self._tell_the_service(context, turn)
        told = isinstance(turn, InformTurn | HoldTurn)  # nothing is asked, so no wait
        patience = self._pace.step if isinstance(turn, InstructTurn) else self._pace.answer
        heard = await self._ask(context, turn.say, turn, None if told else patience)
        if not told or not heard.unsaid or _hung_up(heard):
            return heard.events
        # Nobody asks this again, as they would a question.
        again = await self._ask(context, turn.say, turn, None)
        return heard.events + (() if again.silent else again.events)

    def has_spoken(self, context: CallContext) -> bool:
        """Also yes once a vendor was replaced: only a yes to a question asked since then counts."""
        return self._lost or self._voice.has_spoken() or self._voice.switches != self._switches

    async def _greet(self, context: CallContext) -> tuple[CallerEvent, ...]:
        """DESK-VOICE-2026 section 5: the greeting once more, then the app, then a person.

        No input means that the call goes to the people behind the app: the caller never spoke,
        or took the offer.
        """
        for _ in range(2):
            heard = await self._ask(context, self._words.greeting, None, self._pace.answer)
            if not heard.silent:
                return heard.events
        offer = self._words.app_offer
        heard = await self._ask(context, offer, None, self._pace.answer)
        if heard.silent or is_a_yes(heard.events, _question_in(offer)):
            return (NoInputEvent(),)
        if says_only(heard.events, self._words.app_replies):  # they are there after all
            heard = await self._ask(context, self._words.greeting, None, self._pace.answer)
        return heard.events

    async def _ask(
        self, context: CallContext, words: str, turn: AgentTurn | None, patience: float | None
    ) -> Heard:
        held_at = await self._holding.end()
        try:
            heard = await self._ask_until_whole(context, words, turn, patience)
        except SpeechLost:
            self._lost = True
            await self._voice.apologise()
            raise
        if patience is not None:
            self._switches = self._voice.switches
        await self._trace_the_wait(context, heard, held_at)
        self._stopped = heard.stopped
        if not _hung_up(heard):
            self._holding.begin()
        return heard

    async def _ask_until_whole(
        self, context: CallContext, words: str, turn: AgentTurn | None, patience: float | None
    ) -> Heard:
        """A vendor that keeps dropping and coming back never runs out, so the repeats must."""
        keypad = _keypad_for(turn)
        for _ in range(self._pace.repeats):
            with suppress(SpeechSwitched):
                return await self._voice.ask(words, patience=patience, keypad=keypad)
            if isinstance(turn, ConfirmActionTurn):  # a new question needs both yeses again
                await self._tell_the_service(context, turn)
        try:
            return await self._voice.ask(words, patience=patience, keypad=keypad)
        except SpeechSwitched:
            raise SpeechLost from None

    async def _tell_the_service(self, context: CallContext, turn: AgentTurn) -> None:
        if not isinstance(turn, ConfirmActionTurn):
            await self._service.turn(context, turn)
            return
        self._agreements.asking(turn)
        events = await self._service.turn(context, turn)
        if interrupted(events):  # the script talks over one question, once
            events = await self._service.turn(context, turn)
        self._agreements.answered(turn, events)

    async def _close(self, context: CallContext, turn: CloseTurn) -> tuple[CallerEvent, ...]:
        await self._holding.end()
        await self._voice.close(None if self._lost else turn.say)
        events = await self._service.turn(context, turn)
        self._open = False
        return events

    async def leave(self, context: CallContext) -> None:
        """After the call, however it ended. A caller who hung up leaves the service's call open.

        One that we did not start is never closed: another session may be working it.
        """
        await self._holding.end()
        await self._voice.close(None)
        if not self._open:
            return
        with suppress(PortError):  # it cannot be closed. The result is kept either way
            await self._service.turn(context, CloseTurn(say="Goodbye."))

    async def _trace_the_wait(
        self, context: CallContext, heard: Heard, held_at: float | None
    ) -> None:
        if self._stopped is None or heard.began is None:
            return
        held = None if held_at is None else _milliseconds(held_at - self._stopped)
        reply = max(_milliseconds(heard.began - self._stopped), held or 0)
        await self._tracer.record(context, ReplyTimeTrace(reply_ms=reply, holding_ms=held))


def _hung_up(heard: Heard) -> bool:
    return any(isinstance(event, HangupEvent) for event in heard.events)


def _keypad_for(turn: AgentTurn | None) -> Slot | None:
    slot = getattr(turn, "slot", None)
    return Slot(slot) if slot in KEYPAD_SLOTS and not isinstance(turn, ConfirmActionTurn) else None


def _question_in(say: str) -> str:
    """The last sentence. "Yes, I hear you" says words of the one before it, not of this."""
    return say.rpartition(". ")[2]


def _milliseconds(seconds: float) -> int:
    return max(0, round(seconds * 1000))
