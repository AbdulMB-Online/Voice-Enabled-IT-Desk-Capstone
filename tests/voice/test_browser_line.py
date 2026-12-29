"""A live call through the page, from the browser's side, with fake speech vendors (VOI-12)."""

import asyncio
import sys
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

import pytest
from pydantic import SecretStr
from support.browser import Browser, browser, free_port
from support.models_config import URL, VOICE_READY
from support.speech import CLIP, AnySound, Recognizer, Voice

from deskagent.adapters.voice.browser import open_line_with
from deskagent.adapters.voice.line import PipecatLine
from deskagent.adapters.voice.vendors import Vendor
from deskagent.bootstrap import browser_voice
from deskagent.contracts import HangupEvent, KeypadEvent, NoInputEvent, Slot, SpeechEvent
from deskagent.settings import ConfigError, Mode, Settings, VoiceSettings, load_settings

QUESTION = "What is your employee number?"

pytestmark = pytest.mark.usefixtures("only_this_computer")


@pytest.fixture
def settings(tmp_path: Path) -> VoiceSettings:
    voice = load_settings(mode=Mode.OFFLINE, service_url=URL).voice
    return voice.model_copy(update={"page_port": free_port(), "runs_folder": tmp_path})


class Call:
    def __init__(self, line: PipecatLine, person: Browser) -> None:
        self.line, self.person = line, person


@asynccontextmanager
async def on_a_call(settings: VoiceSettings, *heard: str) -> AsyncIterator[Call]:
    """The person opens the page as soon as they are given its address."""
    joined: asyncio.Future[Browser] = asyncio.get_running_loop().create_future()
    async with AsyncExitStack() as stack:

        async def join(address: str) -> None:
            person = await stack.enter_async_context(browser(address))
            await person.join()
            joined.set_result(person)

        tasks: list[asyncio.Task[None]] = []
        vendors = [Vendor(name, Recognizer(*heard), Voice()) for name in ("one", "two")]
        async with (
            asyncio.timeout(20),
            open_line_with(
                settings,
                vendors,
                AnySound(),
                CLIP,
                lambda address: tasks.append(asyncio.create_task(join(address))),
            ) as line,
        ):
            yield Call(line, await joined)


async def test_person_hears_the_question_and_is_heard(settings: VoiceSettings) -> None:
    async with on_a_call(settings, "It is mine.") as call:
        asyncio.get_running_loop().call_later(0.8, call.person.speak)
        heard = await call.line.ask(QUESTION, patience=4)

    event = heard.events[0]
    assert isinstance(event, SpeechEvent)
    assert (event.nbest[0].text, call.person.loud > 0) == (SecretStr("it is mine"), True)


async def test_digits_typed_on_the_page_answer_the_question(settings: VoiceSettings) -> None:
    async with on_a_call(settings) as call:
        asyncio.get_running_loop().call_later(
            0.3, call.person.send, {"type": "digits", "digits": "10442"}
        )
        heard = await call.line.ask(QUESTION, patience=4, keypad=Slot.EMPLOYEE_ID)

    assert heard.events == (KeypadEvent(slot=Slot.EMPLOYEE_ID, digits=SecretStr("10442")),)


@pytest.mark.parametrize(
    "message",
    [
        {"type": "digits"},
        {"type": "digits", "digits": ""},
        {"type": "digits", "digits": "12a"},
        {"type": "digits", "digits": "1" * 13},
        {"type": "digits", "digits": 10442},
        {"type": "yes", "digits": "10442"},
        ["digits"],
        "digits",
    ],
)
async def test_message_that_is_not_a_number_is_ignored(
    settings: VoiceSettings, message: object
) -> None:
    async with on_a_call(settings) as call:
        asyncio.get_running_loop().call_later(0.1, call.person.send, message)
        heard = await call.line.ask(QUESTION, patience=0.3, keypad=Slot.EMPLOYEE_ID)

    assert heard.events == (NoInputEvent(),)


@pytest.mark.parametrize("how", ["button", "closed", "vanished"])
async def test_person_who_leaves_has_hung_up(settings: VoiceSettings, how: str) -> None:
    async with on_a_call(settings) as call:

        def leave() -> None:
            if how == "button":
                call.person.send({"type": "leave"})
            elif how == "closed":
                call.leaving = asyncio.ensure_future(call.person.close())  # type: ignore[attr-defined]
            else:
                call.person.vanish()

        asyncio.get_running_loop().call_later(0.2, leave)
        heard = await call.line.ask(QUESTION, patience=8)

    assert heard.events == (HangupEvent(),)


async def test_page_is_told_that_the_call_has_ended(settings: VoiceSettings) -> None:
    async with on_a_call(settings) as call:
        await call.line.close("Goodbye.")
        await asyncio.sleep(0.1)

        assert {"type": "ended"} in call.person.told


# How a live call opens it


class _Opened(Exception):
    pass


def _nobody_joins(address: str) -> None:
    raise _Opened(address)


@pytest.fixture
def ready(monkeypatch: pytest.MonkeyPatch) -> Settings:
    for name, value in VOICE_READY.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("DESK_VOICE__PAGE_PORT", str(free_port()))
    return load_settings(mode=Mode.LIVE, service_url=URL)


async def test_live_call_opens_the_page_with_the_vendors_of_the_settings(ready: Settings) -> None:
    with pytest.raises(_Opened, match=f"http://127.0.0.1:{ready.voice.page_port}"):
        async with browser_voice(ready, _nobody_joins):
            pass


async def test_live_call_without_the_voice_packages_says_how_to_get_them(
    ready: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "deskagent.adapters.voice.browser", None)
    with pytest.raises(ConfigError, match="uv sync --group voice"):
        async with browser_voice(ready, _nobody_joins):
            pass


async def test_live_call_before_the_vendors_are_approved_opens_no_page(ready: Settings) -> None:
    voice = ready.voice.model_copy(update={"vendors_approved": False})
    with pytest.raises(ConfigError, match="VENDORS_APPROVED"):
        async with browser_voice(ready.model_copy(update={"voice": voice}), _nobody_joins):
            pass
