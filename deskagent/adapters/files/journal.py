from pydantic import TypeAdapter

from deskagent.adapters.files.atomic import CallFiles
from deskagent.adapters.memory.journal import begun, settled
from deskagent.contracts import CallId, JournalEntry, JournalState, WriteKind

_SHAPE = TypeAdapter(tuple[JournalEntry, ...])


class FileJournal:
    """An entry still pending after a crash stops the write from ever being sent again."""

    def __init__(self, files: CallFiles) -> None:
        self._files = files

    async def begin(self, call_id: CallId, key: str, kind: WriteKind, target: str) -> None:
        held = self._held(call_id)
        self._keep(call_id, held, begun(held.get(key), call_id, key, kind, target))

    async def settle(
        self, call_id: CallId, key: str, state: JournalState, reference: str | None = None
    ) -> None:
        held = self._held(call_id)
        self._keep(call_id, held, settled(held.get(key), state, reference))

    async def entries(self, call_id: CallId) -> tuple[JournalEntry, ...]:
        return tuple(self._held(call_id).values())

    def _held(self, call_id: CallId) -> dict[str, JournalEntry]:
        return {entry.key: entry for entry in self._files.read(call_id, _SHAPE) or ()}

    def _keep(self, call_id: CallId, held: dict[str, JournalEntry], changed: JournalEntry) -> None:
        held[changed.key] = changed
        self._files.write(call_id, _SHAPE, tuple(held.values()))
