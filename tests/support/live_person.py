"""A person who plays a live call from the card of the service's own caller (VOI-12)."""

from collections.abc import Callable
from dataclasses import replace

from deskagent.adapters.fake.voice import FakeVoice
from deskagent.adapters.live.replies import interrupted
from deskagent.bootstrap import Backing, live_backing
from deskagent.contracts import AgentTurn, CallContext, CallerEvent, CallStart, NoInputEvent, Slot
from deskagent.ports import CallerChannel, Heard
from deskagent.settings import Settings


class Card:
    """What the service's caller says to each turn, which a person would read from their card."""

    def __init__(self, caller: CallerChannel) -> None:
        self._caller = caller
        self._lines: list[tuple[CallerEvent, ...]] = []

    def read(self) -> tuple[CallerEvent, ...]:
        """An interruption comes first: the service is then asked again, which nobody hears."""
        lines, self._lines = self._lines, []
        return next(filter(interrupted, lines), lines[-1] if lines else ())

    async def start(self, context: CallContext) -> CallStart:
        started = await self._caller.start(context)
        self._lines.append(started.events)
        return started

    async def turn(self, context: CallContext, turn: AgentTurn) -> tuple[CallerEvent, ...]:
        self._lines.append(await self._caller.turn(context, turn))
        return self._lines[-1]

    def has_spoken(self, context: CallContext) -> bool:
        return False


class CardVoice(FakeVoice):
    """Says what is on the card, unless `instead` has other words for this question."""

    def __init__(self, card: Card, instead: Callable[[str], Heard | None] = lambda _: None) -> None:
        super().__init__()
        self._card = card
        self._instead = instead

    async def ask(self, words: str, *, patience: float | None, keypad: Slot | None = None) -> Heard:
        line = self._card.read()
        self.answers = [self._instead(words) or Heard(line or (NoInputEvent(),))]
        return await super().ask(words, patience=patience, keypad=keypad)


class LivePerson:
    """Puts a person on the line of a run. `voice` is there once the run has begun."""

    voice: CardVoice

    def __init__(self, instead: Callable[[str], Heard | None] = lambda _: None) -> None:
        self._instead = instead

    def __call__(self, settings: Settings, backing: Backing) -> Backing:
        card = Card(backing.service.caller)
        self.voice = CardVoice(card, self._instead)
        on_card = replace(backing, service=replace(backing.service, caller=card))
        return live_backing(settings, on_card, self.voice)[0]
