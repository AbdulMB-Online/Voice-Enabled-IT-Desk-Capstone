"""How far each call got. Kept through a crash, unlike anything else about a call."""

from typing import Protocol

from deskagent.contracts import CallCheckpoint, CallId, SubmissionEntry


class Checkpoints(Protocol):
    """Every method raises StoreUnavailable when it cannot be sure the change was kept."""

    async def begin(self, call_id: CallId) -> None:
        """Before the call is started. Raises StoreConflict when it already has a result."""
        ...

    async def settle(self, call_id: CallId, entry: SubmissionEntry) -> None:
        """Before the call is closed. Raises StoreConflict to replace a different result."""
        ...

    async def redraft(self, call_id: CallId, note: str) -> None:
        """Replaces the summary of a settled call, and nothing else. Raises StoreConflict for a
        call with no result."""
        ...

    async def close(self, call_id: CallId) -> None:
        """Raises StoreConflict for a call with no result."""
        ...

    async def all(self) -> tuple[CallCheckpoint, ...]: ...
