"""The desktop on its way to the phone: H.264 where the computer and the phone can, JPEG where not.

The driver hands us JPEG pictures, only when something changed. Rules that keep the delay short on a phone network:
encode the newest picture only when the page has room for it, never have more than two on the way that it has not painted
yet, and never throw away one that is already encoded (the next one builds on it).
"""
from __future__ import annotations

import asyncio
import io
import logging
import struct
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from fractions import Fraction
from typing import Awaitable, Callable

try:
    import av
    from av.video.frame import PictureType
    from av.video.reformatter import VideoReformatter
except ImportError:                     # the page then gets JPEG: about ten times the data, but it works
    av = None
try:
    from PIL import Image
except ImportError:                     # the page then gets the driver's own JPEG
    Image = None

log = logging.getLogger("tandem.remote")

CALM, LIVELY = 10, 15                   # pictures per second: normally, and while a lot moves
WINDOW = 2                              # pictures on their way that the page has not painted yet
HEAD = struct.Struct(">BBIdHH")         # kind, key, number, time in ms, width, height; the picture follows
JPEG, H264 = 1, 2

_ENCODERS = (                           # best first; the options are those measured on the target computer
    ("h264_nvenc", {"preset": "p4", "tune": "ull", "rc": "vbr", "cq": "26", "maxrate": "4M", "bufsize": "4M",
                    "zerolatency": "1", "delay": "0", "forced-idr": "1", "g": "9999", "profile": "high"}),
    ("libx264", {"preset": "veryfast", "tune": "zerolatency", "crf": "23", "maxrate": "4M", "bufsize": "1M",
                 "g": "9999", "profile": "high"}),
)
# With so little data allowed per picture, one sent while things moved is blurred, libx264's more than the graphics
# card's. Nothing new comes once the screen is still, so the same picture is encoded again until it is sharp.
POLISH = 10                             # at most so many times
POLISHED = 1500                         # bytes: a repeat this small had nothing left to improve


@dataclass(frozen=True)
class Shot:
    """One picture from the driver."""
    jpeg: bytes
    size: tuple[int, int]
    at: float                           # time.time() in ms


class BadPicture(Exception):
    """The driver's picture could not be read; the next one may be fine."""


class Encoder:
    """Turns the driver's pictures into what a page shows, in a thread of its own. There is one for all pages, one after
    another: opening it takes a fifth of a second, and the graphics card's encoder does not give all its memory back when
    it is opened in one thread and closed in another."""

    def __init__(self) -> None:
        self.kind = JPEG                                            # of the last picture
        self._h264 = False
        self._left: list[tuple[str, dict]] = []                     # encoders that have not failed; the first is in use
        self._codec = None
        self._size = (0, 0)
        self._n = 0
        self._thread = ThreadPoolExecutor(1, "picture")

    def begin(self, h264: bool) -> None:
        """A new page is there; `h264`: it can show that."""
        self._thread.submit(self._begin, h264)

    async def encode(self, shot: Shot, key: bool) -> tuple[int, bool, bytes]:
        """(JPEG or H264, whether it stands on its own, the data)"""
        return await asyncio.get_running_loop().run_in_executor(self._thread, self._encode, shot, key)

    def rest(self) -> None:
        """Nobody is watching for the time being: give the memory back."""
        self._thread.submit(self._drop)

    def close(self) -> None:
        self.rest()
        self._thread.shutdown(wait=False)

    # ---------------------------------------------------------------- in the thread

    def _begin(self, h264: bool) -> None:
        self._h264 = h264 and av is not None
        if self._codec is None:
            self._left = list(_ENCODERS)                            # one that failed may have been busy with something else

    def _drop(self) -> None:
        self._codec = None

    def _encode(self, shot: Shot, key: bool) -> tuple[int, bool, bytes]:
        while self._h264 and self._left:
            frame = self._read(shot)
            size = (frame.width & ~1, frame.height & ~1)            # H.264 stores colour for squares of 2x2
            try:
                if self._codec is None or size != self._size:
                    self._open(size)
                    key = True
                data = self._pack(frame, key)
                self.kind = H264
                return H264, key, data
            except Exception as e:                                  # whatever it is, the next one gets its chance
                log.warning("the encoder %s does not work here: %r", self._left[0][0], e)
                self._left.pop(0)
                self._codec, key = None, True
        self.kind = JPEG
        return JPEG, True, _smaller(shot.jpeg)

    def _read(self, shot: Shot):
        try:
            # A new decoder each time costs nothing and cannot hold on to anything of the picture before.
            reader = av.CodecContext.create("mjpeg", "r")
            reader.thread_count = 1                                 # with more it would answer one picture late
            return reader.decode(av.Packet(shot.jpeg))[0]
        except (av.error.FFmpegError, IndexError, ValueError) as e:
            raise BadPicture(str(e)) from e

    def _open(self, size: tuple[int, int]) -> None:
        name, options = self._left[0]
        c = av.CodecContext.create(name, "w")
        c.width, c.height = size
        c.pix_fmt = "yuv420p"
        c.framerate, c.time_base = LIVELY, Fraction(1, LIVELY)
        c.max_b_frames = 0                                          # nothing may wait for a later picture
        c.color_primaries = c.color_trc = c.colorspace = 1          # BT.709, written into the stream
        c.color_range = 1                                           # 16 to 235
        c.options = options
        self._codec, self._size, self._shape = c, size, VideoReformatter()

    def _pack(self, frame, key: bool) -> bytes:
        w, h = self._size
        out = self._shape.reformat(frame, width=w, height=h, format="yuv420p", dst_colorspace="ITU709", dst_color_range="MPEG")
        self._n += 1
        out.pts = self._n
        out.pict_type = PictureType.I if key else PictureType.NONE
        data = b"".join(bytes(p) for p in self._codec.encode(out))
        if not data:
            raise ValueError("it keeps pictures back")
        return data


def _smaller(jpeg: bytes) -> bytes:
    """The same picture with less data."""
    if Image is None:
        return jpeg
    try:
        out = io.BytesIO()
        Image.open(io.BytesIO(jpeg)).save(out, "JPEG", quality=60)
        return min(out.getvalue(), jpeg, key=len)
    except (OSError, ValueError) as e:
        raise BadPicture(str(e)) from e


class Pace:
    """How often to ask the driver for a picture: more often while a lot moves."""

    def __init__(self):
        self.fps = CALM
        self._at: deque[float] = deque(maxlen=LIVELY)

    def picture(self) -> None:
        self._at.append(time.monotonic())

    def turn(self) -> bool:
        """Asked about once a second. True when `fps` has changed."""
        lately = sum(time.monotonic() - t < 1 for t in self._at)
        fps = LIVELY if lately >= CALM * 0.8 else CALM if lately <= CALM * 0.3 else self.fps
        changed, self.fps = fps != self.fps, fps
        return changed


class Film:
    """Sends the desktop to one page."""

    def __init__(self, send: Callable[[bytes], Awaitable[None]], encoder: Encoder):
        self._encoder = encoder
        self._running = True
        self._send = send
        self._shot: Shot | None = None
        self._news = asyncio.Event()                    # something changed that may let the next picture go
        self._unpainted: set[int] = set()
        self._key = True
        self._n = 0
        self._polish = 0                                # how often to send the last picture again

    def picture(self, shot: Shot) -> None:
        self._shot = shot
        self._news.set()

    def painted(self, n: object) -> None:
        self._unpainted.discard(n)
        self._news.set()

    def start_over(self) -> None:
        """The page lost its place (it was hidden, or its decoder failed): begin again with a complete picture."""
        self._unpainted.clear()
        self._key = True
        self._news.set()

    def pause(self) -> None:
        self._running = False
        self._shot = None                               # by the time the person is back it is old

    def go_on(self) -> None:
        self._running = True
        self.start_over()

    async def run(self) -> None:
        last: Shot | None = None
        while True:
            shot = await self._next(last)
            key, self._key = self._key, False
            try:
                kind, whole, data = await self._encoder.encode(shot, key)
            except BadPicture as e:
                log.warning("a picture could not be read: %s", e)
                self._key, last, self._polish = self._key or key, shot, 0
                continue
            if shot is not last:
                self._polish = POLISH if kind == H264 else 0
            else:
                self._polish = self._polish - 1 if len(data) > POLISHED else 0
            last = shot
            self._n = (self._n + 1) & 0xFFFFFFFF
            self._unpainted.add(self._n)
            await self._send(HEAD.pack(kind, whole, self._n, shot.at, *shot.size) + data)

    async def _next(self, last: Shot | None) -> Shot:
        """The newest picture, as soon as the page has room; or the last one again while that still makes it sharper."""
        while True:
            self._news.clear()
            shot = self._shot
            if shot and self._running and len(self._unpainted) < WINDOW:
                if shot is not last or self._key:
                    return shot
                if self._polish > 0:
                    try:
                        await asyncio.wait_for(self._news.wait(), 1 / CALM)
                    except asyncio.TimeoutError:
                        return shot
                    continue
            await self._news.wait()
