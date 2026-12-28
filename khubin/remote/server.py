"""The page for phone and Mac: a small web server inside the core, reachable only through the person's own Tailscale.

It listens on 127.0.0.1. `tailscale serve` brings requests from the person's other devices here and adds who they are.
One page at a time is in control; a second one takes over and the first is told so.
"""
from __future__ import annotations

import asyncio
import contextlib
import gzip
import hashlib
import json
import logging
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Protocol

from aiohttp import WSMsgType, web

from .access import CLOSED, IDLE, REFUSED, REMOVED, TAKEN, TOO_MANY, Devices, Failures, Gate, Limits, PairingCode, Strangers, headers, signed
from .page import GOODBYE, Page
from .story import Story
from .video import Encoder, Pace, Shot

log = logging.getLogger("khubin.remote")

PORT = 8899
WEB = Path(__file__).with_name("web")
KINDS = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png",
         ".woff2": "font/woff2", ".webmanifest": "application/manifest+json", ".txt": "text/plain"}
MADE_HERE = {"/index.html", "/sw.js"}           # these name the build, the language and the files
SHRINK = {".js", ".css", ".svg", ".txt"}        # the rest is packed already
FOR_EVER = {"Cache-Control": "private, max-age=31536000, immutable"}
ASK_AGAIN = 10                                  # seconds without a picture before the driver is asked once more
KEEP_ENCODER = 300                              # seconds after the last page has left; phones come back often
HEAR_WHY = 1                                    # seconds for a connection that was refused to take note of the reason
NOT_YOURS = ("หน้านี้เปิดได้เฉพาะเจ้าของเครื่อง ผ่าน Tailscale ของตัวเอง\n"
             "Only the owner of this computer can open this page, through their own Tailscale.\n")


class Hub(Protocol):
    """What the page may ask of the core; implemented in core/app.py. Every method returns at once."""

    def submit(self, text: str, spoken: bool = False) -> None: ...
    def stop(self) -> None: ...
    def resume(self) -> None: ...
    def answer(self, id: str, yes: bool | None, all_: bool = False) -> None: ...        # None: nobody answered in time
    def reply(self, id: str, text: str) -> None: ...
    def listen(self, on: bool, dropped: bool = False, device: str = "") -> None: ...        # device: what it is called. dropped: nobody has ended
    #   it (the line broke, the page was left, another device took over, Stop), so what was being said was not said to its end and must not count
    def pcm(self, data: bytes) -> None: ...
    def drafting(self, on: bool) -> None: ...           # they begin to say or write something: no countdown may run out now
    def shown(self, id: str) -> None: ...               # only now does a phone show this question: words from before are no answer
    def watch_screen(self, on: bool, fps: int = 10) -> None: ...
    def now(self) -> dict: ...
    def changed(self) -> None: ...


@dataclass(frozen=True)
class File:
    """One of the files of the page, as it is sent."""
    kind: str
    data: bytes
    packed: bytes | None


class Refused(Exception):
    """A connection that may not go on: the close code and a word for the page."""

    def __init__(self, code: int, why: str):
        super().__init__(why)
        self.code, self.why = code, why


class Remote:
    def __init__(self, hub: Hub, *, origin: str, owner: str | None, devices: list[dict], port: int = PORT, language: str = "th",
                 limits: Limits = Limits()):
        self.hub, self.origin, self.port, self.limits = hub, origin, port, limits
        self.story = Story(language)
        self.shot: Shot | None = None           # the newest picture, while somebody watches
        self._gate, self._headers = Gate(origin, owner), headers(origin)
        self._devices = Devices(devices, limits)
        self._code, self._failures, self._strangers = PairingCode(limits), Failures(limits), Strangers(limits)
        self._page: Page | None = None          # the one in control
        self._signs: dict[str, float] = {}      # id of a device -> when somebody last gave a sign of being at its page
        self._pace, self._shot_at = Pace(), 0.0
        self._encoder: Encoder | None = None    # lives from start to stop
        self._encoder_rests: asyncio.TimerHandle | None = None
        self._files, self._build = _load_files()
        self._runner: web.AppRunner | None = None

    # ================================================================ for the core

    async def start(self) -> None:
        """Raises OSError when the port is taken."""
        app = web.Application(middlewares=[self._guard])
        app.router.add_get("/ws", self._socket)
        app.router.add_get("/alive", self._alive)
        app.router.add_get("/{name:.*}", self._file)
        app.on_response_prepare.append(self._no_version)
        self._runner = web.AppRunner(app, access_log=None, logger=log, shutdown_timeout=1)
        await self._runner.setup()
        try:
            await web.TCPSite(self._runner, "127.0.0.1", self.port).start()
        except OSError:
            await self._runner.cleanup()
            raise
        self._encoder = Encoder()
        log.info("the page for phone and Mac is on, with %d paired devices", len(self._devices.list))

    async def stop(self) -> None:
        if page := self._page:
            page.end(CLOSED, "closed")
            await page.wait_closed(1.5)
        if self._runner:
            await self._runner.cleanup()
        if self._encoder_rests:
            self._encoder_rests.cancel()
        encoder, self._encoder = self._encoder, None
        if encoder:
            encoder.close()

    def new_code(self) -> dict:
        """{"code", "url", "expires_at"}. A new code ends the one before."""
        code, seconds = self._code.new()
        return {"code": code, "url": f"{self.origin}/#pair={code}", "expires_at": round(time.time() + seconds)}

    @property
    def devices(self) -> list[dict]:
        return self._devices.list

    @property
    def connected(self) -> list[str]:
        return [self._page.device["name"]] if self._page else []

    def revoke(self, id: str) -> None:
        """Forget a device. If it is connected, it is out at once."""
        if not self._devices.remove(id):
            return
        self._signs.pop(id, None)
        log.info("a device was removed")
        if (page := self._page) and page.device["id"] == id:
            page.end(REMOVED, "removed")
        self.hub.changed()

    def frame(self, jpeg: bytes, size: tuple[int, int]) -> None:
        if not self._page or not self._page.watching or (self.shot and self.shot.jpeg == jpeg):
            return
        self._shot_at = time.monotonic()
        self._pace.picture()
        self.shot = Shot(jpeg, (int(size[0]), int(size[1])), time.time() * 1000)
        self._page.picture(self.shot)

    def event(self, name: str, /, **p: object) -> None:
        page = self._page
        if page and name == "mic":
            page.core_microphone(bool(p.get("on") and p.get("from")))
        elif page and name == "transcript":
            page.heard()
        messages = self.story.event(name, p)
        if page:
            page.tell(messages)

    # ================================================================ for the page that is signed in

    def left(self, page: Page) -> None:
        if self._devices.find(id_ := page.device["id"]):
            self._signs[id_] = max(page.used, self._signs.get(id_, page.used))
        if self._page is page:
            self._page = None
            self._encoder_rests = asyncio.get_running_loop().call_later(KEEP_ENCODER, self._encoder.rest)
            self.hub.changed()

    def encoder_for(self, h264: bool) -> Encoder:
        if self._encoder_rests:
            self._encoder_rests.cancel()
        self._encoder.begin(h264)
        return self._encoder

    def watch(self, on: bool) -> None:
        self._pace = Pace()
        self._shot_at = time.monotonic()
        self.shot = None                        # never show an old picture as if it were live
        self.hub.watch_screen(on, self._pace.fps)

    def now(self) -> dict:
        try:
            return self.hub.now()
        except Exception:                       # the page must open even when the core has a problem: it has Stop
            log.exception("the core could not say what is going on")
            return {}

    def keep_language(self) -> None:
        """The person can change the language of the app while the page is open, and nobody tells us."""
        if (code := self.now().get("language")) and code != self.story.language:
            self.event("language", code=code)

    def keep_watching(self) -> None:
        """Once a second while somebody watches: faster or slower, and again if nothing came for a while. A driver that
        was restarted has forgotten that we are watching."""
        now = time.monotonic()
        if self._pace.turn() or now - self._shot_at > ASK_AGAIN:
            self._shot_at = now
            self.hub.watch_screen(True, self._pace.fps)

    # ================================================================ HTTP

    @web.middleware
    async def _guard(self, request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]) -> web.StreamResponse:
        if status := self._gate.refuse(request.headers, request.path):
            return web.Response(status=status, headers=self._headers, text=NOT_YOURS if status == 403 else None)
        try:
            answer = await handler(request)
        except web.HTTPException as e:
            return web.Response(status=e.status, headers=self._headers)
        if not answer.prepared:
            for k, v in self._headers.items():
                answer.headers.setdefault(k, v)
        return answer

    async def _no_version(self, request: web.Request, answer: web.StreamResponse) -> None:
        answer.headers.pop("Server", None)      # nobody needs to know which program and version answers

    async def _file(self, request: web.Request) -> web.Response:
        """The page asks for its parts under /v/<build>/: those a phone may keep, so that from the second time on it opens
        without loading them again. There is nothing private in them."""
        path, more = request.path if request.path != "/" else "/index.html", {}
        if path.startswith("/v/"):
            build, _, name = path.removeprefix("/v/").partition("/")
            path = "/" + name
            if build == self._build:
                more = dict(FOR_EVER)
        file = self._files.get(path)
        if not file:
            raise web.HTTPNotFound()
        data = file.data
        if path in MADE_HERE:
            for what, words in (("language", self.story.language), ("build", self._build), ("files", " ".join(n for n in self._files if n not in MADE_HERE))):
                data = data.replace(b"{%s}" % what.encode(), words.encode())
        elif file.packed and "gzip" in request.headers.get("Accept-Encoding", ""):
            data, more["Content-Encoding"] = file.packed, "gzip"
            more["Vary"] = "Accept-Encoding"
        return web.Response(body=data, content_type=file.kind, charset="utf-8" if file.kind.startswith("text/") else None, headers=more)

    async def _alive(self, request: web.Request) -> web.Response:
        """Lets a page that lost its connection find out whether Khubin is closed or the computer is asleep."""
        return web.Response(status=204)

    # ================================================================ signing in

    async def _socket(self, request: web.Request) -> web.WebSocketResponse:
        if self._gate.refuse_socket(request.headers, request.query_string):
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(max_msg_size=self.limits.message, autoping=False, compress=False, timeout=GOODBYE)
        try:
            await ws.prepare(request)
            nonce = secrets.token_urlsafe(32)
            device, used = await self._sign_in(ws, nonce, (request.headers.get("X-Forwarded-For") or request.remote or "")[:64])
        except Refused as e:
            log.info("a connection was refused: %s", e.why)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(ws.close(code=e.code, message=e.why.encode()), HEAR_WHY)
            return ws
        except ConnectionError:
            return ws
        await self._serve(Page(self, ws, request.transport, device, nonce, used))
        return ws

    async def _sign_in(self, ws: web.WebSocketResponse, nonce: str, address: str) -> tuple[dict, float]:
        """Who is this? The page proves that it has the private key of a paired device, or the code for pairing one.
        Returns the device, and when somebody last gave a sign of being at its page."""
        await ws.send_json({"t": "hello", "nonce": nonce, "build": self._build})
        m = await self._first_message(ws, address)
        if m.get("t") == "pair":
            if self._failures.blocked(address):         # a device that has a key may come in even then: it may bring Stop
                raise Refused(TOO_MANY, "wait")
            key = m.get("key")
            if not self._code.matches(m.get("code")) or not isinstance(key, str) or not signed(key, m.get("sig"), f"pair|{self.origin}|{nonce}"):
                self._failures.add(address)
                raise Refused(REFUSED, "code")
            if self._devices.full:
                raise Refused(REFUSED, "full")
            self._code.end()
            device = self._devices.add(m.get("name"), key)
            log.info("a new device was paired")
            await ws.send_json({"t": "paired", "id": device["id"]})
            return device, time.monotonic()
        if m.get("t") != "auth":
            raise Refused(REFUSED, "order")
        device = self._devices.find(m.get("id"))
        if not device or not signed(device["key"], m.get("sig"), f"auth|{self.origin}|{device['id']}|{nonce}"):
            self._failures.add(address)
            raise Refused(REFUSED, "unknown")
        used = self._last_sign(device["id"], m.get("quiet"))
        if time.monotonic() - used > self.limits.idle_s:
            raise Refused(IDLE, "idle")
        if "quiet" in m and (other := self._page) and other.device is not device and used < other.used:
            raise Refused(TAKEN, other.device["name"])  # it came back by itself, and the person is at another device by now
        device["seen_at"] = round(time.time())
        return device, used

    def _last_sign(self, id_: str, quiet: object) -> float:
        """When somebody was last at the page of this device. The clock that locks it must not start anew when its line
        breaks and it comes back by itself. `quiet`: the seconds without a sign of them, as the page counts; it also knows
        of touches while there was no line, and we know of words."""
        now, known = time.monotonic(), []
        if id_ in self._signs:
            known.append(self._signs[id_])
        if isinstance(quiet, (int, float)) and quiet >= 0:
            known.append(now - quiet)
        return max(known, default=now)

    async def _first_message(self, ws: web.WebSocketResponse, address: str) -> dict:
        try:
            async with self._strangers.patience(address):
                while (m := await ws.receive()).type in (WSMsgType.PING, WSMsgType.PONG):
                    pass
        except TimeoutError:
            raise Refused(REFUSED, "time") from None
        if m.type is not WSMsgType.TEXT:
            raise Refused(REFUSED, "order")
        try:
            said = json.loads(m.data)
        except (ValueError, RecursionError):
            raise Refused(REFUSED, "order") from None
        if not isinstance(said, dict):
            raise Refused(REFUSED, "order")
        return said

    async def _serve(self, page: Page) -> None:
        before, self._page = self._page, page
        if before:
            before.end(TAKEN, page.device["name"])
        self.story.adopt(self.now())
        log.info("a page is connected")
        self.hub.changed()
        try:
            await page.run()
        finally:
            log.info("a page has left")
            self.left(page)


def _load_files() -> tuple[dict[str, File], str]:
    """Everything in web/, by address. Only these files can be asked for. The mark of the build tells a page that is
    still open after an update to load itself again."""
    files, build = {}, hashlib.sha256()
    for f in sorted(WEB.rglob("*")):
        if f.is_file() and f.suffix in KINDS:
            data, name = f.read_bytes(), "/" + f.relative_to(WEB).as_posix()
            files[name] = File(KINDS[f.suffix], data, gzip.compress(data, 9, mtime=0) if f.suffix in SHRINK and name not in MADE_HERE else None)
            build.update(name.encode() + data)
    return files, build.hexdigest()[:12]
