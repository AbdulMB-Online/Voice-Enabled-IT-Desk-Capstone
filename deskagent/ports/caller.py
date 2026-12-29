"""The caller on the line, and the queue of calls waiting to be worked."""

from typing import Protocol

from deskagent.contracts import (
    AgentTurn,
    CallContext,
    CallerEvent,
    CallInfo,
    CallStart,
    CallStatus,
    RequestContext,
)


class CallerChannel(Protocol):
    async def start(self, context: CallContext) -> CallStart: ...

    async def turn(self, context: CallContext, turn: AgentTurn) -> tuple[CallerEvent, ...]: ...

    def has_spoken(self, context: CallContext) -> bool:
        """Whether the caller has said something that no turn has given back yet.

        Not `async`, because it asks nothing of an outside system: the guard gateway calls it just
        before a write or a push leaves, and nothing may wait in between. What was said comes back
        from the next turn, as an interruption. A closing turn is never held up by it.
        Also true when speech failed since the last answer, because words may have been lost.
        """
        ...


class CallQueue(Protocol):
    async def calls(self, context: RequestContext) -> tuple[CallInfo, ...]: ...

    async def status(self, context: CallContext) -> CallStatus: ...
