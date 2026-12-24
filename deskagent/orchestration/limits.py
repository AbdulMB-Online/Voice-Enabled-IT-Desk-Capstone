"""When a call has gone on long enough. The caller is then handed to a person."""

from collections import Counter

from deskagent.contracts import (
    AgentTurn,
    CallOpening,
    CloseTurn,
    ConfirmableWrite,
    HangupEvent,
    HeardReply,
)
from deskagent.ports import CallNotActive, GuardedLine
from deskagent.settings import CallSettings


class CallLimitReached(Exception):
    """Not a PortError, so an agent that handles those cannot carry on past the limit."""


class CallBudget:
    """Counts one call's turns, steps and repeated questions, and knows when it is over."""

    def __init__(self, settings: CallSettings) -> None:
        self._settings = settings
        self._turns_left = settings.turns
        self._steps_left = settings.steps
        self._asked: Counter[str] = Counter()
        self.ended = False  # closed, or the caller hung up

    def turn(self) -> None:
        if self._turns_left == 0:
            raise CallLimitReached("turns")
        self._turns_left -= 1

    def step(self) -> None:
        if self._steps_left == 0:
            raise CallLimitReached("steps")
        self._steps_left -= 1

    def asked(self, question: str) -> None:
        """The same question means nothing was learned since it was last asked."""
        if self._asked[question] == self._settings.rounds_without_progress:
            raise CallLimitReached("no progress")
        self._asked[question] += 1

    def leave_room_to_finish(self) -> None:
        self._turns_left = self._settings.turns_to_finish

    def leave_room_to_close(self) -> None:
        """Whatever Conversation used, the call can still be closed."""
        self._turns_left = 1


class LimitedLine:
    """An agent's guarded line, held to the limits of the call it is on."""

    def __init__(self, line: GuardedLine, budget: CallBudget) -> None:
        self._line = line
        self._budget = budget

    @property
    def ended(self) -> bool:
        return self._budget.ended

    async def start(self) -> CallOpening:
        opening = await self._line.start()
        self._budget.ended = any(isinstance(event, HangupEvent) for event in opening.events)
        return opening

    async def say(
        self,
        turn: AgentTurn,
        *,
        about: ConfirmableWrite | None = None,
        template: str | None = None,
        plain: str | None = None,
    ) -> HeardReply:
        self._budget.turn()
        try:
            reply = await self._line.say(turn, about=about, template=template, plain=plain)
        except CallNotActive:
            self._budget.ended = True
            raise
        hung_up = any(isinstance(event, HangupEvent) for event in reply.events)
        if hung_up or isinstance(turn, CloseTurn):
            self._budget.ended = True
        return reply
