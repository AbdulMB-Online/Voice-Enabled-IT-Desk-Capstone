"""What every way of sending a message must do, and how each failure is told (VOI-17)."""

from collections.abc import AsyncIterator

import pytest
from support.clicksend import Fault
from support.messages import MessageHarness, clicksend, stand_in
from support.notices import MESSAGE, SENT_AT

from deskagent.ports import (
    MessageOutcomeUnknown,
    MessageRefused,
    PortError,
    SenderBusy,
    ServiceUnreachable,
)


@pytest.fixture(params=[stand_in, clicksend], ids=["stand_in", "clicksend"])
async def messages(request: pytest.FixtureRequest) -> AsyncIterator[MessageHarness]:
    async with request.param() as harness:
        yield harness


async def test_email_that_was_sent_is_found_by_its_marker(messages: MessageHarness) -> None:
    await messages.sender.send(MESSAGE)

    assert await messages.sender.was_sent(MESSAGE.marker, SENT_AT)


async def test_email_that_was_never_sent_is_not_found(messages: MessageHarness) -> None:
    await messages.sender.send(MESSAGE)

    assert not await messages.sender.was_sent("INC-9999/ab12", SENT_AT)


@pytest.mark.parametrize(
    ("fault", "error"),
    [
        (Fault.BUSY, SenderBusy),
        (Fault.REFUSED, MessageRefused),
        (Fault.BAD_KEY, MessageRefused),
        (Fault.SERVER_ERROR, MessageOutcomeUnknown),
        (Fault.LOST_UNSENT, MessageOutcomeUnknown),
        (Fault.LOST_SENT, MessageOutcomeUnknown),
        (Fault.UNREADABLE, MessageOutcomeUnknown),
    ],
    ids=lambda value: getattr(value, "name", getattr(value, "__name__", "")),
)
@pytest.mark.parametrize("kind", ["email", "text"])
async def test_message_that_fails_says_how(
    messages: MessageHarness, kind: str, fault: Fault, error: type[PortError]
) -> None:
    messages.faults.append(fault)
    sender = messages.sender

    with pytest.raises(error):
        await (sender.send(MESSAGE) if kind == "email" else sender.send_text("Down."))


@pytest.mark.parametrize(("fault", "found"), [(Fault.LOST_SENT, True), (Fault.LOST_UNSENT, False)])
async def test_email_with_a_lost_answer_can_be_looked_for(
    messages: MessageHarness, fault: Fault, found: bool
) -> None:
    messages.faults.append(fault)
    with pytest.raises(MessageOutcomeUnknown):
        await messages.sender.send(MESSAGE)

    assert await messages.sender.was_sent(MESSAGE.marker, SENT_AT) is found


@pytest.mark.parametrize(
    ("fault", "error"),
    [
        (Fault.BUSY, SenderBusy),
        (Fault.REFUSED, MessageRefused),
        (Fault.SERVER_ERROR, ServiceUnreachable),
        (Fault.LOST_UNSENT, ServiceUnreachable),
    ],
    ids=lambda value: getattr(value, "name", getattr(value, "__name__", "")),
)
async def test_look_that_fails_says_how(
    messages: MessageHarness, fault: Fault, error: type[PortError]
) -> None:
    messages.faults.append(fault)

    with pytest.raises(error):
        await messages.sender.was_sent(MESSAGE.marker, SENT_AT)
