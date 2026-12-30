"""What is particular to ClickSend: what it is sent, and how its answers are read (VOI-17)."""

import base64
import logging
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from support.broken_service import reply, stall
from support.clicksend import (
    ADDRESS,
    KEY,
    PHONE,
    USERNAME,
    ClickSendServer,
    Fault,
    answered,
    clicksend_server,
    notifier_settings,
)
from support.notices import MESSAGE, SENT_AT

from deskagent.adapters.messages.clicksend import ClickSend, open_clicksend
from deskagent.ports import (
    MessageOutcomeUnknown,
    MessageRefused,
    PortError,
    ServiceUnreachable,
    UnexpectedReply,
)


@pytest.fixture
def server() -> Iterator[ClickSendServer]:
    with clicksend_server() as running:
        yield running


@pytest.fixture
async def sender(server: ClickSendServer) -> AsyncIterator[ClickSend]:
    async with open_clicksend(notifier_settings(server.url)) as opened:
        yield opened


async def test_clicksend_email_goes_to_one_address_as_safe_html(
    server: ClickSendServer, sender: ClickSend
) -> None:
    await sender.send(MESSAGE)

    assert server.emails == [
        {
            "to": [{"email": ADDRESS, "name": "IT incident list"}],
            "from": {"email_address_id": 7, "name": "IT Service Desk"},
            "subject": MESSAGE.subject,
            "body": "Mail is down.<br>Say &lt;hello&gt; &amp; wait.",
        }
    ]


async def test_clicksend_email_for_a_site_with_its_own_list_goes_there(
    server: ClickSendServer,
) -> None:
    lists = {"SITE-1": "harbor@example.com"}
    async with open_clicksend(notifier_settings(server.url, site_addresses=lists)) as sender:
        await sender.send(MESSAGE)

    assert server.emails[0]["to"][0]["email"] == "harbor@example.com"


async def test_clicksend_email_for_a_site_nobody_listed_is_refused_and_not_sent(
    server: ClickSendServer,
) -> None:
    settings = notifier_settings(
        server.url, site_addresses={"SITE-2": "other@example.com"}, test_address=None
    )
    async with open_clicksend(settings) as sender:
        with pytest.raises(MessageRefused):
            await sender.send(MESSAGE)

    assert server.requests == []


async def test_clicksend_signs_in_with_the_username_and_key(
    server: ClickSendServer, sender: ClickSend
) -> None:
    await sender.send(MESSAGE)

    expected = base64.b64encode(f"{USERNAME}:{KEY}".encode()).decode()
    assert server.requests[0][1]["authorization"] == f"Basic {expected}"


async def test_clicksend_text_goes_to_the_phone_of_the_person_on_call(
    server: ClickSendServer, sender: ClickSend
) -> None:
    await sender.send_text("Mail is down.")

    assert server.texts == [{"to": PHONE, "body": "Mail is down.", "source": "deskagent"}]


async def test_clicksend_text_that_it_took_and_did_not_queue_is_refused(
    server: ClickSendServer, sender: ClickSend
) -> None:
    """The request as a whole still says SUCCESS then."""
    server.text_status = "INVALID_RECIPIENT"

    with pytest.raises(MessageRefused):
        await sender.send_text("Mail is down.")


@pytest.mark.parametrize("data", [{"queued_count": 1}, {"messages": []}])
async def test_clicksend_text_with_no_word_on_the_message_itself_is_unknown(
    server: ClickSendServer, sender: ClickSend, data: object
) -> None:
    server.text_answer = answered(data)

    with pytest.raises(MessageOutcomeUnknown):
        await sender.send_text("Mail is down.")


async def test_clicksend_answer_with_a_code_other_than_success_is_a_refusal(
    server: ClickSendServer, sender: ClickSend
) -> None:
    server.email_answer = answered(None, "INSUFFICIENT_CREDIT")

    with pytest.raises(MessageRefused):
        await sender.send(MESSAGE)


async def test_clicksend_looks_on_the_next_page_when_one_is_full(
    server: ClickSendServer, sender: ClickSend
) -> None:
    server.emails = [{"subject": f"Another {n}"} for n in range(100)]
    server.emails.append({"subject": MESSAGE.subject})

    assert await sender.was_sent(MESSAGE.marker, SENT_AT)


def page(*subjects: str, last: int) -> Any:
    """The other shape in ClickSend's documentation: the list inside a numbered page."""
    return answered({"last_page": last, "data": [{"subject": subject} for subject in subjects]})


@pytest.mark.parametrize(("subject", "expected"), [(MESSAGE.subject, True), ("Another", False)])
async def test_clicksend_history_may_come_as_a_numbered_page(
    server: ClickSendServer, sender: ClickSend, subject: str, expected: bool
) -> None:
    server.history = page(subject, last=1)

    assert await sender.was_sent(MESSAGE.marker, SENT_AT) is expected


async def test_clicksend_page_that_is_short_and_not_the_last_does_not_mean_not_sent(
    server: ClickSendServer, sender: ClickSend
) -> None:
    """They may give fewer at once than we ask for."""
    server.history = page("Another", last=9)

    with pytest.raises(UnexpectedReply):
        await sender.was_sent(MESSAGE.marker, SENT_AT)


async def test_clicksend_history_too_long_to_read_is_no_answer(
    server: ClickSendServer, sender: ClickSend
) -> None:
    """Not finding it would allow a second email."""
    server.emails = [{"subject": f"Another {n}"} for n in range(400)]

    with pytest.raises(UnexpectedReply):
        await sender.was_sent(MESSAGE.marker, SENT_AT)


@pytest.mark.parametrize(
    "history",
    [
        reply(200, "<html>"),
        answered({"emails": []}),
        answered([{"title": "no subject"}]),
        answered([], "SOMETHING_ELSE"),
        reply(302, ""),
    ],
    ids=["not_json", "another_shape", "no_subject", "not_a_success", "elsewhere"],
)
async def test_clicksend_history_it_cannot_read_never_means_not_sent(
    server: ClickSendServer, sender: ClickSend, history: Any
) -> None:
    server.history = history

    with pytest.raises(PortError):
        await sender.was_sent(MESSAGE.marker, SENT_AT)


async def test_clicksend_history_is_asked_for_from_a_little_before_the_email(
    server: ClickSendServer, sender: ClickSend
) -> None:
    """Their clock and ours need not agree."""
    await sender.was_sent(MESSAGE.marker, SENT_AT)

    asked = parse_qs(urlsplit(server.requests[0][0]).query)["date_from"]
    earlier = (SENT_AT - timedelta(minutes=10)).replace(tzinfo=UTC)
    assert asked == [str(int(earlier.timestamp()))]


async def test_clicksend_that_is_not_there_was_sent_nothing() -> None:
    async with open_clicksend(notifier_settings("http://127.0.0.1:9")) as sender:
        with pytest.raises(ServiceUnreachable):
            await sender.send(MESSAGE)


async def test_clicksend_that_does_not_answer_in_time_may_have_sent_it(
    server: ClickSendServer, sender: ClickSend
) -> None:
    server.email_answer = stall

    with pytest.raises(MessageOutcomeUnknown):
        await sender.send(MESSAGE)


async def test_clicksend_that_says_it_ran_out_of_time_may_have_sent_it(
    server: ClickSendServer, sender: ClickSend
) -> None:
    server.email_answer = answered(None, "TIMEOUT", 408)

    with pytest.raises(MessageOutcomeUnknown):
        await sender.send(MESSAGE)


async def test_clicksend_history_that_ran_out_of_time_can_be_asked_for_again(
    server: ClickSendServer, sender: ClickSend
) -> None:
    server.history = answered(None, "TIMEOUT", 408)

    with pytest.raises(ServiceUnreachable):
        await sender.was_sent(MESSAGE.marker, SENT_AT)


async def test_clicksend_key_is_not_sent_on_to_another_address(
    server: ClickSendServer, sender: ClickSend
) -> None:
    server.email_answer = reply(302, "")

    with pytest.raises(MessageOutcomeUnknown):
        await sender.send(MESSAGE)

    assert [path for path, _ in server.requests] == ["/v3/email/send"]


async def test_clicksend_logs_no_address_number_or_key(
    server: ClickSendServer, sender: ClickSend, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    server.faults.append(Fault.REFUSED)
    with pytest.raises(MessageRefused):
        await sender.send(MESSAGE)
    await sender.send_text("Mail is down.")

    assert [secret for secret in (ADDRESS, PHONE, USERNAME, KEY) if secret in caplog.text] == []


async def test_clicksend_history_may_hold_an_email_without_a_subject(
    server: ClickSendServer, sender: ClickSend
) -> None:
    server.emails = [{"subject": ""}, {"subject": MESSAGE.subject}]

    assert await sender.was_sent(MESSAGE.marker, SENT_AT)
