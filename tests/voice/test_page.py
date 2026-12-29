"""The browser page of a live call: who may open it, who may join, and what it may do (VOI-12)."""

import re
import socket
from collections.abc import AsyncIterator
from pathlib import Path

import aiohttp
import pytest
from support.browser import browser, free_port, post_offer

from deskagent.adapters.voice.page import FILES, Page, open_page
from deskagent.settings import ConfigError

pytestmark = pytest.mark.usefixtures("only_this_computer")


@pytest.fixture
async def page() -> AsyncIterator[Page]:
    async with open_page(free_port(), 15) as opened:
        yield opened


async def get(url: str, **headers: str) -> tuple[int, str, dict[str, str]]:
    async with aiohttp.ClientSession() as web, web.get(url, headers=headers) as answer:
        return answer.status, await answer.text(), dict(answer.headers)


@pytest.mark.parametrize("path", ["/", "/page.js", "/page.css"])
async def test_page_is_served(page: Page, path: str) -> None:
    status, body, _ = await get(page.address + path)

    assert (status, bool(body)) == (200, True)


async def test_page_is_open_to_this_computer_only(page: Page) -> None:
    assert page.listens_on == ["127.0.0.1"]


async def test_page_opened_under_another_name_is_refused(page: Page) -> None:
    """A website can point its own name at this computer."""
    status, _, _ = await get(page.address, Host="desk.example.com")

    assert status == 403


@pytest.mark.parametrize("origin", ["https://example.com", "null", ""])
async def test_offer_from_another_website_is_refused(page: Page, origin: str) -> None:
    status, _ = await post_offer(page.address, {}, {"Origin": origin})

    assert status == 403


@pytest.mark.parametrize(
    "body", [{}, [], {"type": "answer", "sdp": "v=0"}, {"type": "offer", "sdp": "nonsense"}]
)
async def test_offer_that_is_not_one_is_refused(page: Page, body: object) -> None:
    status, _ = await post_offer(page.address, body)

    assert status == 400


async def test_person_can_join_after_an_offer_that_failed(page: Page) -> None:
    await post_offer(page.address, {"type": "offer", "sdp": "nonsense"})
    async with browser(page.address) as person:
        assert await person.join() == 200


async def test_second_person_cannot_join(page: Page) -> None:
    async with browser(page.address) as first, browser(page.address) as second:
        assert (await first.join(), await second.join()) == (200, 409)


async def test_page_may_load_and_reach_nothing_but_the_desk(page: Page) -> None:
    _, _, headers = await get(page.address)

    assert headers["Content-Security-Policy"].startswith("default-src 'none'")


async def test_page_is_kept_by_no_browser(page: Page) -> None:
    _, _, headers = await get(page.address)

    assert headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("name", sorted(path.name for path in FILES.iterdir()))
def test_page_names_no_other_address_and_records_nothing(name: str) -> None:
    text = (FILES / name).read_text("utf-8")

    assert not re.search(r"https?://|stun:|turn:|MediaRecorder|localStorage", text)


async def test_port_that_is_taken_is_a_config_error() -> None:
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        with pytest.raises(ConfigError, match="DESK_VOICE__PAGE_PORT"):
            async with open_page(other.getsockname()[1], 15):
                pass


def test_page_files_are_part_of_the_package() -> None:
    assert Path(__file__).parents[2] / "deskagent" in FILES.parents
