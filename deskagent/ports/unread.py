"""Where an agent says that a record reached it and could not be read."""

from typing import Protocol

from deskagent.contracts import RequestContext, UnreadTrace


class UnreadRecords(Protocol):
    async def unread(self, context: RequestContext, what: UnreadTrace) -> None:
        """Changes nothing about the call, and never raises because it could not be kept."""
        ...
