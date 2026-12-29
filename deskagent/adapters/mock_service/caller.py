from deskagent.adapters.mock_service.client import ServiceClient
from deskagent.contracts import (
    AgentTurn,
    CallContext,
    CallerEvent,
    CallInfo,
    CallStart,
    CallStatus,
    CloseTurn,
    RequestContext,
)
from deskagent.contracts.service_records import Record
from deskagent.ports import TurnOutcomeUnknown


class _Reaction(Record):
    events: tuple[CallerEvent, ...]


class _Calls(Record):
    calls: tuple[CallInfo, ...]


class ServiceCaller:
    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    async def start(self, context: CallContext) -> CallStart:
        return await self._client.post(
            context, CallStart, "calls", context.call_id, "start", body={}, lost=TurnOutcomeUnknown
        )

    async def turn(self, context: CallContext, turn: AgentTurn) -> tuple[CallerEvent, ...]:
        reaction = await self._client.post(
            context,
            _Reaction,
            "calls",
            context.call_id,
            "turns",
            body=turn.model_dump(mode="json", exclude_none=True),
            lost=TurnOutcomeUnknown,
            fallback=isinstance(turn, CloseTurn),  # the breaker never holds a goodbye back
        )
        return reaction.events

    def has_spoken(self, context: CallContext) -> bool:
        return False  # the scripted caller only ever answers a turn


class ServiceCallQueue:
    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    async def calls(self, context: RequestContext) -> tuple[CallInfo, ...]:
        return (await self._client.get(context, _Calls, "calls")).calls

    async def status(self, context: CallContext) -> CallStatus:
        return await self._client.get(context, CallStatus, "calls", context.call_id)
