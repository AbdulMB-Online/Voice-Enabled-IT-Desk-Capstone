from deskagent.adapters.memory.outage import Outage
from deskagent.contracts import CallCheckpoint, CallId, SubmissionEntry
from deskagent.ports import StoreConflict


def begun(held: CallCheckpoint | None, call_id: CallId) -> CallCheckpoint:
    if held is not None and held.entry is not None:
        raise StoreConflict
    return CallCheckpoint(call_id=call_id)


def settled(held: CallCheckpoint | None, entry: SubmissionEntry) -> CallCheckpoint:
    if held is None or held.entry not in (None, entry):
        raise StoreConflict
    return held.model_copy(update={"entry": entry})


def redrafted(held: CallCheckpoint | None, note: str) -> CallCheckpoint:
    if held is None or held.entry is None:
        raise StoreConflict
    return held.model_copy(update={"entry": held.entry.model_copy(update={"note": note})})


def closed(held: CallCheckpoint | None) -> CallCheckpoint:
    if held is None or held.entry is None:
        raise StoreConflict
    return held.model_copy(update={"closed": True})


class MemoryCheckpoints:
    def __init__(self) -> None:
        self.outage = Outage()
        self._held: dict[CallId, CallCheckpoint] = {}

    async def begin(self, call_id: CallId) -> None:
        self.outage.check()
        self._held[call_id] = begun(self._held.get(call_id), call_id)

    async def settle(self, call_id: CallId, entry: SubmissionEntry) -> None:
        self.outage.check()
        self._held[call_id] = settled(self._held.get(call_id), entry)

    async def redraft(self, call_id: CallId, note: str) -> None:
        self.outage.check()
        self._held[call_id] = redrafted(self._held.get(call_id), note)

    async def close(self, call_id: CallId) -> None:
        self.outage.check()
        self._held[call_id] = closed(self._held.get(call_id))

    async def all(self) -> tuple[CallCheckpoint, ...]:
        self.outage.check()
        return tuple(self._held.values())
