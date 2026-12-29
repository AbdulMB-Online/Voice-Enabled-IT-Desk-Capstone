"""A person's browser on this computer: the page's part of a live call, with aiortc for WebRTC."""

import asyncio
import json
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from fractions import Fraction
from typing import Any

import aiohttp
import av
from aiortc import (
    MediaStreamTrack,
    RTCConfiguration,
    RTCPeerConnection,
    RTCSessionDescription,
)

RATE = 48000
FRAME = RATE // 50


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


class _Microphone(MediaStreamTrack):
    kind = "audio"

    def __init__(self) -> None:
        super().__init__()
        self.voiced = 0  # frames of voice still to send
        self._sent = 0

    async def recv(self) -> av.AudioFrame:
        await asyncio.sleep(0.02)
        frame = av.AudioFrame(format="s16", layout="mono", samples=FRAME)
        loud = self.voiced > 0
        wave = (b"\x00\x20" * 24 + b"\x00\xe0" * 24) * (FRAME // 48)  # 1 kHz
        frame.planes[0].update(wave if loud else bytes(FRAME * 2))
        frame.sample_rate, frame.time_base = RATE, Fraction(1, RATE)
        frame.pts, self._sent = self._sent, self._sent + FRAME
        self.voiced -= 1
        return frame


class Browser:
    def __init__(self, address: str) -> None:
        self.address = address.rstrip("/")
        self.told: list[dict[str, Any]] = []  # what the desk's messages said
        self.loud = 0  # frames of sound that reached the person
        self._microphone = _Microphone()
        self._pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self._channel = self._pc.createDataChannel("desk")
        self._open = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []

    async def join(self) -> int:
        """The answer's status."""
        self._pc.addTrack(self._microphone)
        self._channel.on("open", self._opened)
        self._channel.on("message", lambda text: self.told.append(json.loads(text)))
        self._pc.on("track", lambda track: self._start(self._listen(track)))
        await self._pc.setLocalDescription(await self._pc.createOffer())
        offer = self._pc.localDescription
        status, answer = await post_offer(self.address, {"type": offer.type, "sdp": offer.sdp})
        if status == 200:
            await self._pc.setRemoteDescription(RTCSessionDescription(**answer))
            await self._open.wait()
        return status

    def _opened(self) -> None:
        self._open.set()
        self._start(self._ping())

    def _start(self, work: Any) -> None:
        self._tasks.append(asyncio.create_task(work))

    async def _ping(self) -> None:
        while True:
            self._channel.send("ping")
            await asyncio.sleep(0.5)

    async def _listen(self, track: MediaStreamTrack) -> None:
        with suppress(Exception):  # the desk hung up
            while True:
                frame = await track.recv()
                self.loud += abs(frame.to_ndarray()).max() > 1000

    def speak(self, lasting: float = 0.3) -> None:
        self._microphone.voiced = round(lasting / 0.02)

    def send(self, message: object) -> None:
        self._channel.send(json.dumps(message))

    async def close(self) -> None:
        for task in self._tasks:
            task.cancel()
        await self._pc.close()

    def vanish(self) -> None:
        """The computer sleeps: nothing more is sent, and no goodbye."""
        for task in self._tasks:
            task.cancel()


async def post_offer(
    address: str, body: object, headers: dict[str, str] | None = None
) -> tuple[int, Any]:
    sent = {"Origin": address, **(headers or {})}
    async with (
        aiohttp.ClientSession() as web,
        web.post(f"{address}/offer", json=body, headers=sent) as answer,
    ):
        return answer.status, await answer.json() if answer.status == 200 else None


@asynccontextmanager
async def browser(address: str) -> AsyncIterator[Browser]:
    person = Browser(address)
    try:
        yield person
    finally:
        await person.close()
