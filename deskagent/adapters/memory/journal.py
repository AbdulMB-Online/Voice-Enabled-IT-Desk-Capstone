from deskagent.adapters.memory.outage import Outage
from deskagent.contracts import CallId, JournalEntry, JournalState, WriteKind
from deskagent.ports import StoreConflict


def begun(
    held: JournalEntry | None, call_id: CallId, key: str, kind: WriteKind, target: str
) -> JournalEntry:
    if held is not None and held.state is not JournalState.NOT_RECORDED:
        raise StoreConflict
    return JournalEntry(call_id=call_id, key=key, kind=kind, target=target)


def settled(held: JournalEntry | None, state: JournalState, reference: str | None) -> JournalEntry:
    if held is None:
        raise StoreConflict
    changed = JournalEntry(
        call_id=held.call_id,
        key=held.key,
        kind=held.kind,
        target=held.target,
        state=state,
        reference=reference,
    )
    if held.state is JournalState.COMMITTED and changed != held:
        raise StoreConflict
    return changed


class MemoryJournal:
    def __init__(self, outage: Outage) -> None:
        self._outage = outage
        self._entries: dict[tuple[CallId, str], JournalEntry] = {}

    async def begin(self, call_id: CallId, key: str, kind: WriteKind, target: str) -> None:
        self._outage.check()
        held = self._entries.get((call_id, key))
        self._entries[call_id, key] = begun(held, call_id, key, kind, target)

    async def settle(
        self, call_id: CallId, key: str, state: JournalState, reference: str | None = None
    ) -> None:
        self._outage.check()
        self._entries[call_id, key] = settled(self._entries.get((call_id, key)), state, reference)

    async def entries(self, call_id: CallId) -> tuple[JournalEntry, ...]:
        self._outage.check()
        return tuple(entry for entry in self._entries.values() if entry.call_id == call_id)
