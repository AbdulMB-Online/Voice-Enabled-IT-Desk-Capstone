"""A live call's voice line, from the browser page to the speech vendors."""

import asyncio
import re
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADAnalyzer
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport

from deskagent.adapters.voice.clip import Clip, speech_lost
from deskagent.adapters.voice.floor import Floor, FloorPace
from deskagent.adapters.voice.line import LineLimits, PipecatLine
from deskagent.adapters.voice.page import open_page
from deskagent.adapters.voice.quiet import quiet_libraries
from deskagent.adapters.voice.vendors import Vendor, vendors
from deskagent.settings import PaceSettings, VoiceSettings

_NUMBER = re.compile(r"[0-9]{1,12}")

Invite = Callable[[str], None]


def open_line(
    settings: VoiceSettings, lost_words: str, invite: Invite
) -> AbstractAsyncContextManager[PipecatLine]:
    """Gives `invite` the page's address, and the line once a person has joined there."""
    quiet_libraries()
    return open_line_with(
        settings, vendors(settings), SileroVADAnalyzer(), speech_lost(lost_words), invite
    )


@asynccontextmanager
async def open_line_with(
    settings: VoiceSettings,
    speech: Sequence[Vendor],
    listener: VADAnalyzer,
    clip: Clip,
    invite: Invite,
) -> AsyncIterator[PipecatLine]:
    quiet_libraries()  # before the page, which receives the digits a person types
    async with open_page(settings.page_port, settings.pace.joining_seconds) as page:
        invite(page.address)
        connection = await page.joined
        browser = SmallWebRTCTransport(
            connection, TransportParams(audio_in_enabled=True, audio_out_enabled=True)
        )
        line = PipecatLine(
            browser.input(),
            browser.output(),
            speech,
            listener,
            _floor_pace(settings.pace),
            _limits(settings),
            clip,
            connection.send_app_message,
        )
        there = asyncio.Event()  # or gone already

        async def connected(*_: object) -> None:
            there.set()

        async def left(*_: object) -> None:
            line.floor.caller_left()
            there.set()

        async def told(_: object, message: object, _sender: object) -> None:
            _pass_on(line.floor, message)

        browser.add_event_handler("on_client_connected", connected)
        browser.add_event_handler("on_client_disconnected", left)
        browser.add_event_handler("on_app_message", told)

        async def watch() -> None:
            """Pipecat knows that a browser went silent, but does not tell."""
            while connection.is_connected():
                await asyncio.sleep(settings.pace.browser_check_seconds)
            line.floor.caller_left()

        async with line.running():
            await there.wait()
            watching = asyncio.create_task(watch())
            try:
                yield line
                await asyncio.sleep(settings.pace.playout_seconds)  # the last word is on its way
            finally:
                watching.cancel()


def _pass_on(floor: Floor, message: object) -> None:
    match message:
        case {"type": "digits", "digits": str(digits)} if _NUMBER.fullmatch(digits):
            floor.digits_typed(digits)
        case {"type": "leave"}:
            floor.caller_left()
        case _:
            pass  # the page sends nothing else


def _floor_pace(pace: PaceSettings) -> FloorPace:
    return FloorPace(
        pause=pace.pause_seconds,
        number_pause=pace.number_pause_seconds,
        first_sound=pace.first_sound_seconds,
        no_words=pace.no_words_seconds,
        last_words=pace.last_words_seconds,
        playout=pace.playout_seconds,
        recognizer_lag=pace.recognizer_lag_seconds,
        longest=pace.longest_turn_seconds,
    )


def _limits(settings: VoiceSettings) -> LineLimits:
    return LineLimits(
        starting=settings.pace.starting_seconds,
        quiet=settings.pace.quiet_seconds,
        names=settings.most_names,
        unsettled_confidence=settings.unsettled_confidence,
        unknown_confidence=settings.unknown_confidence,
    )
