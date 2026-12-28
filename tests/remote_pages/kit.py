"""For the tests of the page for phone and Mac: a core that only takes notes, and a phone without a browser."""
from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import socket
import time
from typing import Any, AsyncIterator

import aiohttp
import numpy as np
from aiohttp import web
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from PIL import Image, ImageDraw

from khubin.remote.access import Limits, fingerprint
from khubin.remote.server import Remote
from khubin.remote.sound import PACKET


class FakeHub:
    """Stands in for the core: writes down what it was asked."""

    def __init__(self):
        self.asked: list[tuple] = []
        self.sound = bytearray()
        self.mic, self.device = False, ""
        self.can_listen = True
        self.broken = ""                # name of a method that fails
        self.state = {"state": "idle", "text": "", "language": "en"}
        self.card: dict | None = None

    def _note(self, name: str, *args: Any) -> None:
        self.asked.append((name, *args))
        if name == self.broken:
            raise RuntimeError("broken on purpose")

    def submit(self, text: str, spoken: bool = False) -> None:
        self._note("submit", text)

    def stop(self) -> None:
        self._note("stop")

    def resume(self) -> None:
        self._note("resume")

    def answer(self, id: str, yes: bool, all_: bool = False) -> None:
        self._note("answer", id, yes, all_)

    def reply(self, id: str, text: str) -> None:
        self._note("reply", id, text)

    def listen(self, on: bool, dropped: bool = False, device: str = "") -> None:
        self.mic, self.device = on and self.can_listen, device
        self._note("listen", on, *["dropped"] * dropped)

    def pcm(self, data: bytes) -> None:
        self.sound += data

    def watch_screen(self, on: bool, fps: int = 10) -> None:
        self._note("watch", on, fps)

    def now(self) -> dict:
        return {**self.state, "mic": self.mic, "card": self.card}

    def changed(self) -> None:
        self._note("changed")

    def drafting(self, on: bool) -> None:
        self._note("drafting", on)

    def shown(self, id: str) -> None:
        self._note("shown", id)

    def all(self, name: str) -> list[tuple]:
        return [a[1:] for a in self.asked if a[0] == name]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.asynccontextmanager
async def page_server(hub: FakeHub | None = None, *, owner: str | None = None, devices: list[dict] | None = None,
                      port: int = 0, origin: str = "", **limits: Any) -> AsyncIterator[Remote]:
    port = port or free_port()
    r = Remote(hub or FakeHub(), origin=origin or f"http://localhost:{port}", owner=owner, devices=devices or [], port=port,
               language="en", limits=Limits(**limits))
    await r.start()
    try:
        yield r
    finally:
        await r.stop()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def pack(sound: bytes) -> bytes:
    """16 bit sound -> 8 bit, as the page sends it; what mic-worklet.js does."""
    x = np.frombuffer(sound, "<i2") / 32767
    return (np.round(127 * np.log1p(255 * np.minimum(1, np.abs(x))) / np.log(256)) * np.sign(x)).astype(np.int8).tobytes()


class Phone:
    """A phone as the server sees it. It keeps its key like the page does and can also misbehave."""

    def __init__(self, remote: Remote, **headers: str):
        self.remote, self.headers = remote, headers
        self.private = ec.generate_private_key(ec.SECP256R1())
        self.key = b64(self.private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
        self.id = ""
        self.nonce = ""
        self.got: list[dict] = []
        self.pictures: list[bytes] = []
        self.ws: aiohttp.ClientWebSocketResponse | None = None
        self.closed: tuple[int | None, str] | None = None
        self.answers_pings = True
        self._web: aiohttp.ClientSession | None = None
        self._reader: asyncio.Task | None = None

    def sign(self, text: str) -> str:
        r, s = decode_dss_signature(self.private.sign(text.encode(), ec.ECDSA(hashes.SHA256())))
        return b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))

    async def open(self, path: str = "/ws", **headers: str | None) -> int:
        """Connect without signing in. Returns the HTTP status."""
        await self.leave()
        self.got, self.pictures, self.closed = [], [], None
        self._web = aiohttp.ClientSession()
        sent = {"Host": self.remote.origin.split("//")[1], "Origin": self.remote.origin, **self.headers, **headers}
        try:
            self.ws = await self._web.ws_connect(f"http://127.0.0.1:{self.remote.port}{path}", autoping=False,
                                                 headers={k: v for k, v in sent.items() if v is not None}, max_msg_size=0)
        except aiohttp.WSServerHandshakeError as e:
            await self._web.close()
            return e.status
        self._reader = asyncio.create_task(self._read())
        return 101

    async def _read(self) -> None:
        async for m in self.ws:
            if m.type is aiohttp.WSMsgType.TEXT:
                self.got.append(m.json())
            elif m.type is aiohttp.WSMsgType.BINARY:
                self.pictures.append(m.data)
            elif m.type is aiohttp.WSMsgType.PING and self.answers_pings:
                await self.ws.pong(m.data)
        self.closed = (self.ws.close_code, self.ws._close_message if hasattr(self.ws, "_close_message") else "")

    async def next(self, what: str, seconds: float = 3) -> dict:
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            for m in self.got:
                if m["t"] == what:
                    self.got.remove(m)
                    return m
            if self.closed:
                raise AssertionError(f"closed with {self.closed} while waiting for {what}")
            await asyncio.sleep(0.005)
        raise AssertionError(f"no {what} within {seconds} s; got {[m['t'] for m in self.got]}")

    async def end(self, seconds: float = 8) -> int:
        """Wait until the server has closed the connection. Returns the close code."""
        await asyncio.wait_for(asyncio.shield(self._reader), seconds)
        return self.closed[0]

    async def send(self, what: str, **more: Any) -> None:
        await self.ws.send_json({"t": what, **more})

    async def pair(self, code: str, name: str = "iPhone (Safari)") -> int | None:
        """Pair and go live. Returns None, or the close code when refused."""
        assert await self.open() == 101
        try:
            self.nonce = (await self.next("hello"))["nonce"]
            await self.send("pair", code=code, key=self.key, name=name, sig=self.sign(f"pair|{self.remote.origin}|{self.nonce}"))
            self.id = (await self.next("paired"))["id"]
            await self.next("ok")
        except AssertionError:
            return await self.end()
        return None

    async def speak(self, sound: bytes) -> None:
        """At once, however long it is: 16 kHz, mono, 16 bit; whole packets of 20 ms."""
        packed = pack(sound)
        for i in range(0, len(packed), 2 * PACKET):
            await self.ws.send_bytes(b"\2" + packed[i:i + 2 * PACKET])

    async def sign_in(self, sig: str = "", **more: Any) -> int | None:
        """Come back as a paired device. Returns None, or the close code when refused."""
        assert await self.open() == 101
        try:
            self.nonce = (await self.next("hello"))["nonce"]
            await self.send("auth", id=self.id, sig=sig or self.sign(f"auth|{self.remote.origin}|{self.id}|{self.nonce}"), **more)
            await self.next("ok")
        except AssertionError:
            return await self.end()
        return None

    async def start(self, video: str = "jpeg", **more: Any) -> None:
        await self.send("start", video=video, **more)
        await self.next("state")

    async def decide(self, card: dict, word: str = "true", **instead: Any) -> None:
        """Answer a question the way the page does."""
        mark = instead.pop("mark", None) or fingerprint(card["id"], card["kind"], card["title"], card["detail"], card["note"])
        await self.send("answer", **{"id": card["id"], "word": word, "sig": self.sign(f"decide|{instead.pop('nonce', self.nonce)}|{card['id']}|{mark}|{word}")} | instead)

    async def leave(self) -> None:
        if self.ws and not self.ws.closed:
            await self.ws.close()
        if self._reader:
            self._reader.cancel()
            await asyncio.gather(self._reader, return_exceptions=True)
        if self._web:
            await self._web.close()


async def paired(remote: Remote, **headers: str) -> Phone:
    phone = Phone(remote, **headers)
    refused = await phone.pair(remote.new_code()["code"])
    assert refused is None, f"pairing was refused with {refused}"
    return phone


async def calm(page) -> None:
    """Until nothing glides any more. The browser knows: on a busy computer a picture may stand still for long, also before it has begun to move."""
    await page.evaluate("""async () => {
      const until = performance.now() + 5000, going = () => document.getAnimations().filter((a) => a.playState === "running" && a.effect.getComputedTiming().endTime < Infinity);
      for (let on = going(); on.length && performance.now() < until; on = going())
        await Promise.race([Promise.allSettled(on.map((a) => a.finished)), new Promise((go) => setTimeout(go, 1000))]);
    }""")


async def at_rest(where, seconds=5):
    """What `where` finds as soon as it finds the same twice in a row: a page glides, and on a busy computer it takes its time."""
    before, end = object(), time.monotonic() + seconds
    while (now := await where()) != before and time.monotonic() < end:
        before = now
        await asyncio.sleep(0.12)
    return now


async def until(what, seconds: float = 3) -> None:
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "waited too long"
        await asyncio.sleep(0.005)


def picture(n: int = 0, size: tuple[int, int] = (1920, 1080)) -> bytes:
    """A desktop-like JPEG, a little different for every n."""
    im = Image.new("RGB", size, (24, 30, 44))
    d = ImageDraw.Draw(im)
    d.rectangle((60, 60, size[0] // 2, size[1] - 60), fill=(244, 245, 247))
    for i in range(12):
        d.text((90, 90 + i * 40), f"Line {i + n} of the text on the screen", fill=(18, 21, 28))
    d.rectangle((40 + n * 17 % 900, 20, 80 + n * 17 % 900, 50), fill=(255, 122, 26))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=80)
    return out.getvalue()


@contextlib.asynccontextmanager
async def weak_line(to: int, kbit: float) -> AsyncIterator[int]:
    """A mobile signal that takes only so much on its way to the computer; all connections share it, and it keeps little.
    Yields its own port."""
    free_at = 0.0

    async def up(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal free_at
        while data := await reader.read(1400):
            free_at = max(free_at, time.monotonic()) + (len(data) + 60) * 8 / (kbit * 1000)
            await asyncio.sleep(free_at - time.monotonic())
            writer.write(data)

    async def down(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while data := await reader.read(65536):
            writer.write(data)

    async def carry(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        there, back = await asyncio.open_connection("127.0.0.1", to)
        with contextlib.suppress(ConnectionError):
            await asyncio.wait([asyncio.create_task(up(reader, back)), asyncio.create_task(down(there, writer))], return_when=asyncio.FIRST_COMPLETED)
        back.close()
        writer.close()

    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
    s.bind(("127.0.0.1", 0))
    line = await asyncio.start_server(carry, sock=s, limit=2048)
    try:
        yield s.getsockname()[1]
    finally:
        line.close()


@contextlib.asynccontextmanager
async def tailscale(to: int, **headers: str) -> AsyncIterator[int]:
    """Passes everything on to a page's port the way `tailscale serve` does: with who it is, and with 502 while nobody is
    there. Yields its own port."""
    async def pass_on(request: web.Request) -> web.StreamResponse:
        sent = {k: v for k, v in request.headers.items() if not k.lower().startswith("tailscale-")} | {"X-Forwarded-For": "100.64.0.7", **headers}
        try:
            if request.headers.get("Upgrade", "").lower() != "websocket":
                async with client.request(request.method, f"http://127.0.0.1:{to}{request.path_qs}", headers=sent, allow_redirects=False) as r:
                    kept = {k: v for k, v in r.headers.items() if k.lower() not in ("transfer-encoding", "connection", "content-length")}
                    return web.Response(status=r.status, headers=kept, body=await r.read())
            for k in [k for k in sent if k.lower().startswith("sec-websocket") or k.lower() in ("upgrade", "connection")]:
                del sent[k]
            async with client.ws_connect(f"http://127.0.0.1:{to}{request.path_qs}", headers=sent, max_msg_size=0) as there:
                here = web.WebSocketResponse(max_msg_size=0)
                await here.prepare(request)

                async def pump(a, b) -> None:
                    async for m in a:
                        await (b.send_str(m.data) if m.type is aiohttp.WSMsgType.TEXT else b.send_bytes(m.data))
                    await b.close(code=a.close_code or 1000, message=(a._close_message or b"") if hasattr(a, "_close_message") else b"")

                await asyncio.gather(pump(there, here), pump(here, there))
                return here
        except aiohttp.WSServerHandshakeError as e:
            return web.Response(status=e.status)
        except aiohttp.ClientConnectionError:
            return web.Response(status=502)

    # Windows tries for two seconds when nobody is there
    client, port = aiohttp.ClientSession(auto_decompress=False, timeout=aiohttp.ClientTimeout(total=None, sock_connect=0.3)), free_port()
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", pass_on)
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=0.2)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    try:
        yield port
    finally:
        await client.close()
        await runner.cleanup()
