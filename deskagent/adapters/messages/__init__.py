"""Ways to send a message. The stand-in is used unless real messages are switched on."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from deskagent.adapters.messages.clicksend import open_clicksend
from deskagent.adapters.messages.pretend import PretendMessages
from deskagent.ports import MessageSender
from deskagent.settings import NotifierSettings

__all__ = ["PretendMessages", "open_messages"]


@asynccontextmanager
async def open_messages(settings: NotifierSettings) -> AsyncIterator[MessageSender]:
    if not settings.real_messages:
        yield PretendMessages()
        return
    async with open_clicksend(settings) as sender:
        yield sender
