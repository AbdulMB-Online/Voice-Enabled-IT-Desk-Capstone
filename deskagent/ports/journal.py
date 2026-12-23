"""The write journal: what was about to be sent, and what became of it.

A write is sent only after begin returns. If the journal is unavailable, nothing is sent.
The one exception is a handoff with a predefined text, which can always be made (VOI-5).
"""

from typing import Protocol

from deskagent.contracts import CallId, JournalEntry, JournalState, WriteKind


class WriteJournal(Protocol):
    async def begin(self, call_id: CallId, key: str, kind: WriteKind, target: str) -> None:
        """Raises StoreConflict unless the key is new or its write was proved not recorded."""
        ...

    async def settle(
        self, call_id: CallId, key: str, state: JournalState, reference: str | None = None
    ) -> None:
        """Raises StoreConflict for a write that never began, or to change a committed one."""
        ...

    async def entries(self, call_id: CallId) -> tuple[JournalEntry, ...]:
        """In the order they began, so a call can resume after a crash."""
        ...
