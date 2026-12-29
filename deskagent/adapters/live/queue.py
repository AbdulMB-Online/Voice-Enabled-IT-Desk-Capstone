"""A queue of one: the call a person asked to take by hand."""

from deskagent.contracts import CallContext, CallId, CallInfo, CallStatus, RequestContext
from deskagent.ports import CallQueue


class UnknownCall(Exception):
    """The service has no such call. The message is safe to print."""


class OneCall:
    def __init__(self, queue: CallQueue, call_id: CallId) -> None:
        self._queue = queue
        self._call_id = call_id

    async def calls(self, context: RequestContext) -> tuple[CallInfo, ...]:
        calls = await self._queue.calls(context)
        chosen = tuple(call for call in calls if call.call_id == self._call_id)
        if not chosen:
            raise UnknownCall("the service has no call with that ID")
        return chosen

    async def status(self, context: CallContext) -> CallStatus:
        return await self._queue.status(context)
