"""The voice line of a live call: say this, and tell me what the caller did (VOI-12).

Listening, speaking, both speech vendors and the switch between them are behind it.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from deskagent.contracts import CallerEvent, NoInputEvent, Slot


class SpeechSwitched(Exception):
    """Another vendor took over while something was being asked. Ask all of it again: what the
    caller said to the part they heard is not an answer. Not a PortError, so no agent sees it."""


@dataclass(frozen=True)
class Heard:
    """What the caller did. The times are seconds on the line's own clock, for measuring only."""

    events: tuple[CallerEvent, ...]
    began: float | None = None  # when the first sound of our words was played
    stopped: float | None = None  # when the caller finished speaking, if they spoke
    unsaid: bool = False  # none of our words were heard, because the caller was speaking

    @property
    def silent(self) -> bool:
        return all(isinstance(event, NoInputEvent) for event in self.events)


class VoiceLine(Protocol):
    async def ask(self, words: str, *, patience: float | None, keypad: Slot | None = None) -> Heard:
        """Says the words, then waits up to `patience` seconds for the caller to begin to answer.

        With no patience, nothing is waited for once the words are said. Speech over the words
        stops them, and is an interruption. If the caller has spoken since the last answer, the
        words are not said, and what they said comes back as an interruption. Digits count only
        when `keypad` says which number they are.

        Raises SpeechSwitched, or SpeechLost once no vendor is left.
        """
        ...

    async def fill(self, words: str) -> float | None:
        """A holding phrase. Gives the time of its first sound. Speech over it is kept for later."""
        ...

    async def close(self, words: str | None) -> None:
        """Says the last words, whatever the caller does, and ends the line. Never raises for
        speech that fails."""
        ...

    async def apologise(self) -> None:
        """Plays the saved clip, which needs no vendor, and shows its words."""
        ...

    def has_spoken(self) -> bool:
        """Whether the caller has begun to say something that no answer has given back. Always true
        once speech is lost or the caller has left, because a change of mind can't be heard."""
        ...

    @property
    def switches(self) -> int:
        """How often on this call a vendor was replaced, or dropped the line and came back."""
        ...

    async def expect(self, names: Iterable[str]) -> None:
        """Names the caller may say, so they are recognized better. A hint, never a limit."""
        ...
