"""What the orchestrator needs from whatever writes a call summary."""

from typing import Protocol

from deskagent.contracts import CallId
from deskagent.domain.call.summary import LogLine


class SummaryDrafter(Protocol):
    async def draft(self, call_id: CallId, lines: tuple[LogLine, ...]) -> str | None:
        """A fuller call summary, or None to keep the template."""
        ...
