"""Who is told when a request is retried or a breaker changes."""

from typing import Protocol

from deskagent.contracts import RequestContext, ResilienceEvent


class ResilienceListener(Protocol):
    async def report(
        self,
        dependency: str,
        event: ResilienceEvent,
        context: RequestContext,
        *,
        attempt: int | None = None,
    ) -> None:
        """The context is the request that caused the event. Only a retry has an attempt."""
        ...
