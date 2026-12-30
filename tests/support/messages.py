"""The two ways to send a message, each with a hand on how it fails."""

from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import datetime

from deskagent.adapters.messages import PretendMessages
from deskagent.adapters.messages.clicksend import open_clicksend
from deskagent.ports import (
    IncidentMessage,
    MessageOutcomeUnknown,
    MessageRefused,
    MessageSender,
    SenderBusy,
    ServiceUnreachable,
    UnexpectedReply,
)
from support.clicksend import Fault, clicksend_server, notifier_settings


class FaultyMessages(PretendMessages):
    """The stand-in, failing as ClickSend does."""

    def __init__(self) -> None:
        super().__init__()
        self.faults: deque[Fault] = deque()
        self.always: Fault | None = None
        self.text_faults = self.faults  # a test can give texts their own
        self.texting: Callable[[], Awaitable[None]] | None = None  # what a text waits for
        self.looks = 0
        self.history_unreadable = False
        self.late_looks = 0  # how many looks come too early to see what was sent
        self.tries = 0

    def _next(self) -> Fault | None:
        return self.faults.popleft() if self.faults else self.always

    async def send(self, message: IncidentMessage) -> None:
        self.tries += 1
        fault = self._next()
        if fault in (None, Fault.LOST_SENT, Fault.UNREADABLE):
            await super().send(message)
        _raise_for(fault, MessageOutcomeUnknown)

    async def send_text(self, text: str) -> None:
        if self.texting is not None:
            await self.texting()
        fault = self.text_faults.popleft() if self.text_faults else None
        if fault in (None, Fault.LOST_SENT, Fault.UNREADABLE):
            await super().send_text(text)
        _raise_for(fault, MessageOutcomeUnknown)

    async def was_sent(self, marker: str, since: datetime) -> bool:
        self.looks += 1
        if self.history_unreadable:
            raise UnexpectedReply
        if self.late_looks:
            self.late_looks -= 1
            return False
        _raise_for(self._next(), ServiceUnreachable)
        return await super().was_sent(marker, since)


def _raise_for(fault: Fault | None, no_answer: type[Exception]) -> None:
    if fault is Fault.BUSY:
        raise SenderBusy
    if fault in (Fault.REFUSED, Fault.BAD_KEY):
        raise MessageRefused
    if fault is not None:
        raise no_answer


@dataclass
class MessageHarness:
    sender: MessageSender
    faults: deque[Fault]


@asynccontextmanager
async def stand_in() -> AsyncIterator[MessageHarness]:
    messages = FaultyMessages()
    yield MessageHarness(messages, messages.faults)


@asynccontextmanager
async def clicksend() -> AsyncIterator[MessageHarness]:
    with clicksend_server() as server:
        async with open_clicksend(notifier_settings(server.url)) as sender:
            yield MessageHarness(sender, server.faults)


MakeHarness = Callable[[], AbstractAsyncContextManager[MessageHarness]]
