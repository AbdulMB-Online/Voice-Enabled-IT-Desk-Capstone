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


class CallQueue(Protocol):
    async def calls(self, context: RequestContext) -> tuple[CallInfo, ...]: ...

    async def status(self, context: CallContext) -> CallStatus: ...
