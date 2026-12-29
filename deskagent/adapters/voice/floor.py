"""Who is speaking on a live call, and what counts as the caller's answer (VOI-12).

No sound passes through here, and no vendor is known. The pipeline reports what it hears and
plays, and `Mouth` makes the desk's words into sound.
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import SecretStr

from deskagent.contracts import (
    CallerEvent,
    HangupEvent,
    Hypothesis,
    KeypadEvent,
    NoInputEvent,
    Slot,
    SpeechEvent,
)
from deskagent.ports import Heard, SpeechLost, SpeechSwitched


class Mouth(Protocol):
    async def say(self, words: str) -> None:
        """Begins to say them. The floor is told when the sound begins and ends."""
        ...

    async def stop(self) -> None:
        """Silence, at once."""
        ...

    async def failed(self) -> None:
        """The words never became sound, so whoever was to say them is replaced."""
        ...


@dataclass(frozen=True)
class FloorPace:
    """Seconds."""

    pause: float  # of quiet that ends what the caller says
    number_pause: float
    first_sound: float
    no_words: float  # after a sound, before it was only a noise
    last_words: float  # for the recognizer to settle on words it has begun to give
    playout: float  # between our last sound leaving and the caller hearing it
    recognizer_lag: float  # between a word and the recognizer's first sign of it
    longest: float  # one side's turn


@dataclass
class _Speech:
    """What the caller has said since they were last answered."""

    over_us: bool
    quiet_since: float
    talking: set[str] = field(default_factory=set)  # who hears them still talking
    words: list[Hypothesis] = field(default_factory=list)
    coming: str | None = None
    cut_off: bool = False  # some of the words were never settled on, and never will be
    changes: int = 0

    @property
    def has_words(self) -> bool:
        return bool(self.words or self.coming)

    def event(self, *, late: bool, unsettled_confidence: float) -> SpeechEvent:
        """Words the recognizer never settled on make it an interruption, whatever the rest is.
        Nothing takes one for a yes, neither the agents nor the gateway."""
        words = list(self.words)
        if self.coming:
            unsure = Hypothesis(text=SecretStr(self.coming), confidence=unsettled_confidence)
            words.append(unsure)
        text = " ".join(each.text.get_secret_value() for each in words)
        sure = min(each.confidence for each in words)
        said = Hypothesis(text=SecretStr(text), confidence=sure)
        unsettled = self.cut_off or self.coming is not None
        return SpeechEvent(barge_in=late or self.over_us or unsettled, nbest=(said,))


class Floor:
    """One per call. Everything runs on one event loop, whose clock it uses."""

    def __init__(self, mouth: Mouth, pace: FloorPace, unsettled_confidence: float) -> None:
        """The confidence is for words the recognizer never settled on."""
        self._mouth = mouth
        self._unsettled_confidence = unsettled_confidence
        self._pace = pace
        self._changed = asyncio.Event()
        self._speech: _Speech | None = None
        self._saying = False
        self._began: float | None = None  # our words, as sound
        self._ended: float | None = None
        self._keypad: Slot | None = None
        self._digits: str | None = None
        self._gone = False
        self._lost = False
        self.breaks = 0  # how often a vendor was replaced, or dropped the line and came back

    # What the pipeline reports

    def words_began(self) -> None:
        if self._saying and self._began is None:
            self._began = self._now()
            self._changed.set()

    def words_ended(self, *, whole: bool) -> None:
        if not self._saying or self._ended is not None or self._began is None:
            return
        if whole:
            self._ended = self._now()
            self._changed.set()
        else:
            self.broke()

    def caller_began(self, heard_by: str, ago: float = 0.0) -> None:
        self._talked(ago).talking.add(heard_by)

    def caller_stopped(self, heard_by: str, ago: float = 0.0) -> None:
        if self._speech is not None and heard_by in self._speech.talking:
            speech = self._talked()
            speech.talking.discard(heard_by)
            speech.quiet_since = self._now() - ago

    def words_coming(self, text: str) -> None:
        if text.strip():
            self._talked(self._pace.recognizer_lag).coming = text

    def words_heard(self, text: str, confidence: float, *, settled: bool = True) -> None:
        """Not `settled` when the recognizer gave up on them, and only passes on its last guess."""
        if text.strip():
            speech = self._talked(self._pace.recognizer_lag)
            sure = confidence if settled else self._unsettled_confidence
            speech.words.append(Hypothesis(text=SecretStr(text), confidence=sure))
            speech.coming = None
            speech.cut_off = speech.cut_off or not settled

    def digits_typed(self, digits: str) -> None:
        if self._keypad is not None:
            self._digits = digits
            self._changed.set()

    def caller_left(self) -> None:
        self._gone = True
        self._changed.set()

    def broke(self) -> None:
        """Part of what either side said may be missing, so none of it is used."""
        self.breaks += 1
        self._speech = None
        self._changed.set()

    def lost(self) -> None:
        self._lost = True
        self._changed.set()

    # What the voice line asks for

    def has_spoken(self) -> bool:
        if self._lost or self._gone:
            return True  # we can no longer hear a change of mind, so no earlier yes counts
        speech = self._speech
        if speech is None:
            return False
        # A sound without words may still turn out to have some.
        fresh = self._now() - speech.quiet_since < self._pace.no_words
        return bool(speech.talking) or speech.has_words or fresh

    async def ask(self, words: str, patience: float | None, keypad: Slot | None) -> Heard:
        self._keypad, self._digits = keypad, None
        seen = self.breaks
        pause = self._pace.pause if keypad is None else self._pace.number_pause
        try:
            return await self._ask(words, patience, pause, seen)
        except (SpeechSwitched, SpeechLost):  # or our words would play on, under the next ones
            self._speech = None
            await self._hush()
            raise
        finally:
            self._keypad = None

    async def _ask(self, words: str, patience: float | None, pause: float, seen: int) -> Heard:
        late = await self._utterance(pause, seen) if self.has_spoken() else None
        self._speech = None
        if late is not None or self._gone:
            return self._heard(late, late=True)
        for any_sound in (True, False):  # after one noise, only words stop us
            await self._speak(words, seen, any_sound=any_sound)
            interrupted = self._ended is None
            if interrupted:
                await self._hush()
                said = await self._utterance(pause, seen)
            else:
                said = await self._answer(patience, pause, seen)
            if said is not None or not interrupted or self._gone or self._digits:
                return self._heard(said)
        return self._heard(None)

    async def fill(self, words: str) -> float | None:
        if self._gone or self.has_spoken():
            return None
        try:
            await self._speak(words, self.breaks, any_sound=True)
        finally:
            if self._ended is None:
                await self._hush()
        return self._began

    async def tell(self, words: str) -> None:
        """Says them whatever the caller does. Cut off by a vendor, they are said again, once."""
        for _ in range(2):
            with suppress(SpeechSwitched, SpeechLost):
                await self._play(lambda: self._mouth.say(words), self.breaks)
                return
            await self._hush()

    async def play(self, begin: Callable[[], Awaitable[None]]) -> None:
        """Sound that needs no vendor, so it is played even once speech is lost."""
        await self._play(begin, None)

    # How

    async def _speak(self, words: str, seen: int, *, any_sound: bool) -> None:
        """Until the words have been said, or the caller does something."""

        def acted() -> bool:
            speech = self._speech
            spoke = speech is not None and (any_sound or speech.has_words)
            return spoke or self._gone or self._digits is not None

        await self._until(lambda: True, 0, seen)  # nothing is said once speech is lost
        self._start_saying()
        await self._mouth.say(words)
        begun = await self._until(
            lambda: self._began is not None or acted(), self._pace.first_sound, seen
        )
        if not begun or not await self._until(
            lambda: self._ended is not None or acted(), self._pace.longest, seen
        ):
            await self._replace_the_mouth(seen)

    async def _replace_the_mouth(self, seen: int) -> None:
        await self._mouth.failed()
        await self._until(lambda: False, self._pace.first_sound, seen)
        self.lost()  # nobody took over
        raise SpeechLost

    async def _play(self, begin: Callable[[], Awaitable[None]], seen: int | None) -> None:
        await self._until(lambda: True, 0, seen)
        self._start_saying()
        await begin()
        if await self._until(
            lambda: self._began is not None or self._gone, self._pace.first_sound, seen
        ):
            await self._until(
                lambda: self._ended is not None or self._gone, self._pace.longest, seen
            )

    async def _answer(self, patience: float | None, pause: float, seen: int) -> _Speech | None:
        until = self._now() + (patience or 0)
        while self._speech is not None or self._now() < until:
            began = await self._until(
                lambda: self._speech is not None or self._gone or self._digits is not None,
                until - self._now(),
                seen,
            )
            if not began or self._digits is not None:
                return None
            said = await self._utterance(pause, seen)
            if said is not None or self._gone or self._digits is not None:
                return said
        return None

    async def _utterance(self, pause: float, seen: int) -> _Speech | None:
        """All of what the caller is saying, or None if it was only a noise."""
        enough = self._now() + self._pace.longest
        while (speech := self._speech) is not None:
            if speech.talking and self._now() >= enough:
                speech.talking.clear()  # a noise that never stops
            if speech.talking:
                left = enough - self._now()
            else:
                wait = self._pace.no_words
                if speech.has_words:
                    wait = self._pace.last_words if speech.coming else pause
                left = speech.quiet_since + wait - self._now()
            more = await self._until(self._more_than(speech, speech.changes), left, seen)
            if (more or speech.talking) and not self._gone and self._digits is None:
                continue
            self._speech = None
            return speech if speech.has_words else None
        return None

    def _more_than(self, speech: _Speech, changes: int) -> Callable[[], bool]:
        return lambda: speech.changes != changes or self._gone or self._digits is not None

    async def _until(self, done: Callable[[], bool], seconds: float, seen: int | None) -> bool:
        """Whether it was done in time. Raises when speech failed, unless `seen` is None."""
        deadline = self._now() + seconds
        while True:
            if seen is not None and self._lost:
                raise SpeechLost
            if seen is not None and self.breaks != seen:
                raise SpeechSwitched
            if done():
                return True
            self._changed.clear()
            try:
                async with asyncio.timeout_at(deadline):
                    await self._changed.wait()
            except TimeoutError:
                return False

    def _heard(self, speech: _Speech | None, *, late: bool = False) -> Heard:
        events: list[CallerEvent] = []
        if self._digits is not None and self._keypad is not None:
            events.append(KeypadEvent(slot=self._keypad, digits=SecretStr(self._digits)))
        elif speech is not None:
            events.append(speech.event(late=late, unsettled_confidence=self._unsettled_confidence))
        if self._gone:
            events.append(HangupEvent())
        return Heard(
            tuple(events) or (NoInputEvent(),),
            began=None if late else self._began,
            stopped=speech.quiet_since if speech is not None else None,
            unsaid=late or self._began is None,
        )

    def _talked(self, ago: float = 0.0) -> _Speech:
        at = self._now() - ago
        if self._speech is None:
            ours = self._saying and (self._ended is None or at < self._ended + self._pace.playout)
            self._speech = _Speech(over_us=ours, quiet_since=self._now())
        self._speech.changes += 1
        self._changed.set()
        return self._speech

    def _start_saying(self) -> None:
        self._saying, self._began, self._ended = True, None, None

    async def _hush(self) -> None:
        self._saying = False
        await self._mouth.stop()

    @staticmethod
    def _now() -> float:
        return asyncio.get_running_loop().time()
