from collections.abc import Iterable

from deskagent.contracts import CallId, QueueId
from deskagent.ports import UnconfirmedHandoff


class MemoryUnconfirmed:
    def __init__(self, held: Iterable[UnconfirmedHandoff] = ()) -> None:
        self._held = {(handoff.call_id, handoff.queue): handoff for handoff in held}

    async def add(self, handoff: UnconfirmedHandoff) -> None:
        key = (handoff.call_id, handoff.queue)
        earlier = self._held.get(key)
        self._held[key] = handoff if earlier is None else earlier.with_later(handoff)

    async def clear(self, call_id: CallId, queue: QueueId) -> None:
        self._held.pop((call_id, queue), None)

    async def all(self) -> tuple[UnconfirmedHandoff, ...]:
        return tuple(self._held.values())
