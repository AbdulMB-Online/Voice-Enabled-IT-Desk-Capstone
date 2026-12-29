"""The browser page of a live call, served to this computer and to nobody else."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from aiohttp import web
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pydantic import BaseModel, ConfigDict, ValidationError

from deskagent.settings import ConfigError

LOOPBACK = "127.0.0.1"  # not a setting, so no setting can open the page to others
FILES = Path(__file__).with_name("page_files")
LARGEST_OFFER = 64 * 1024  # bytes
_PAGES = {
    "/": ("index.html", "text/html"),
    "/page.js": ("page.js", "text/javascript"),
    "/page.css": ("page.css", "text/css"),
}
_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "Permissions-Policy": "microphone=(self)",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


class _Offer(BaseModel):
    """What the browser sends to begin a WebRTC connection."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    type: Literal["offer"]
    sdp: str


class Page:
    """Lets one person join."""

    def __init__(self, port: int, joining_seconds: int) -> None:
        self._joining_seconds = joining_seconds
        self.address = f"http://{LOOPBACK}:{port}"
        self.listens_on: list[str] = []
        self.joined: asyncio.Future[SmallWebRTCConnection] = (
            asyncio.get_running_loop().create_future()
        )
        self._hosts = {f"{LOOPBACK}:{port}", f"localhost:{port}"}
        self._joining: SmallWebRTCConnection | None = None

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self._guarded], client_max_size=LARGEST_OFFER)
        for path in _PAGES:
            app.router.add_get(path, self._file)
        app.router.add_post("/offer", self._offered)
        return app

    async def close(self) -> None:
        if self._joining is not None:
            await self._joining.disconnect()

    @web.middleware
    async def _guarded(
        self, request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
    ) -> web.StreamResponse:
        """Refuses a website that points its own name here, or that sends an offer itself."""
        if request.host not in self._hosts:
            raise web.HTTPForbidden
        if request.method == "POST" and request.headers.get("Origin") != f"http://{request.host}":
            raise web.HTTPForbidden
        response = await handler(request)
        response.headers.update(_HEADERS)
        return response

    async def _file(self, request: web.Request) -> web.Response:
        name, kind = _PAGES[request.path]
        return web.Response(text=(FILES / name).read_text("utf-8"), content_type=kind)

    async def _offered(self, request: web.Request) -> web.Response:
        try:
            offer = _Offer.model_validate_json(await request.text())
        except ValidationError:
            raise web.HTTPBadRequest from None
        if self._joining is not None:
            raise web.HTTPConflict
        connection = self._joining = SmallWebRTCConnection(
            connection_timeout_secs=self._joining_seconds
        )
        self._watch(connection)
        try:
            await connection.initialize(offer.sdp, offer.type)
            answer = connection.get_answer() if connection.audio_input_track() else None
        except ValueError:
            answer = None
        if answer is None:
            await self._give_up(connection)
            raise web.HTTPBadRequest
        return web.json_response({"type": answer["type"], "sdp": answer["sdp"]})

    def _watch(self, connection: SmallWebRTCConnection) -> None:
        """A person has joined once the sound can flow, and until then they may try again."""

        async def changed() -> None:
            state = connection.pc.connectionState
            if state == "connected" and not self.joined.done():
                self.joined.set_result(connection)
            elif state in ("failed", "closed") and not self.joined.done():
                self._joining = None

        connection.pc.on("connectionstatechange", changed)

    async def _give_up(self, connection: SmallWebRTCConnection) -> None:
        await connection.disconnect()
        self._joining = None


@asynccontextmanager
async def open_page(port: int, joining_seconds: int) -> AsyncIterator[Page]:
    """Raises ConfigError when the port is taken."""
    page = Page(port, joining_seconds)
    runner = web.AppRunner(page.app(), access_log=None, shutdown_timeout=1)
    await runner.setup()
    try:
        try:
            await web.TCPSite(runner, LOOPBACK, port).start()
        except OSError:
            raise ConfigError(
                f"port {port} is in use: set DESK_VOICE__PAGE_PORT to another one"
            ) from None
        page.listens_on = [str(address[0]) for address in runner.addresses]
        yield page
    finally:
        await page.close()
        await runner.cleanup()
