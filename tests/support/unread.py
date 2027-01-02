"""Keeps what an agent says it could not read."""

from deskagent.contracts import RequestContext, UnreadTrace


class KeptUnread:
    def __init__(self) -> None:
        self.told: list[UnreadTrace] = []

    async def unread(self, context: RequestContext, what: UnreadTrace) -> None:
        self.told.append(what)
