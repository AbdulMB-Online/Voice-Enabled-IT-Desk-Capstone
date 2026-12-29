"""A voice line on which a test decides what the caller does. It has no sound and no vendor."""

from collections.abc import Iterable
from dataclasses import dataclass, field

from deskagent.contracts import CallerEvent, HangupEvent, NoInputEvent, Slot, SpeechEvent
from deskagent.ports import Heard, SpeechLost, SpeechSwitched

Answer = Heard | SpeechSwitched | SpeechLost


@dataclass(frozen=True)
class Asked:
    words: str
    patience: float | None
    keypad: Slot | None


@dataclass
class FakeVoice:
    """Each question takes the next answer. With none left, the caller says nothing."""

    answers: list[Answer] = field(default_factory=list)
    asked: list[Asked] = field(default_factory=list)
    filled: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    closed: list[str | None] = field(default_factory=list)
    apologies: int = 0
    switches: int = 0
    fills_at: float = 0.0
    _late: tuple[CallerEvent, ...] = ()
    _lost: bool = False
    _gone: bool = False

    async def ask(self, words: str, *, patience: float | None, keypad: Slot | None = None) -> Heard:
        if self._lost:
            raise SpeechLost
        if self._late:
            late, self._late = self._late, ()
            return Heard(late, unsaid=True)
        if self._gone:
            return Heard((HangupEvent(),), unsaid=True)
        self.asked.append(Asked(words, patience, keypad))
        answer = self.answers.pop(0) if self.answers else Heard((NoInputEvent(),))
        if isinstance(answer, SpeechSwitched):
            self.switches += 1
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def fill(self, words: str) -> float | None:
        self.filled.append(words)
        return self.fills_at

    async def close(self, words: str | None) -> None:
        self.closed.append(words)

    async def apologise(self) -> None:
        self.apologies += 1

    def has_spoken(self) -> bool:
        return self._lost or self._gone or bool(self._late)

    async def expect(self, names: Iterable[str]) -> None:
        self.names += names

    def speaks_late(self, said: SpeechEvent) -> None:
        self._late = (said,)

    def lose(self) -> None:
        """The last vendor fails while nothing is being asked."""
        self._lost = True

    def leave(self) -> None:
        """The person hangs up while nothing is being asked."""
        self._gone = True

    def switch(self) -> None:
        """A vendor is replaced while nothing is being asked."""
        self.switches += 1
