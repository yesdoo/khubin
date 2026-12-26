"""One monitor, for all threads of the driver: chooses how to take its picture, and goes on in another way when one breaks off.

    session       Windows 11 with the updates of 2026: our windows are left out of our own pictures only
    duplication   Windows 10 and 11: quick, says where something has changed; for a picture without our windows the curtain is drawn
    gdi           where neither works
"""
from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, ClassVar

import numpy as np

from . import curtain
from .duplication import Duplication
from .gdi import Gdi
from .mirror import Locked, Lost, Mirror, Refused
from .monitors import describe, is_remote
from .session import Session
from .win32 import WNDENUMPROC, W

GW_OWNER = 4
TRY_AGAIN = 600.0               # seconds until a way that was refused gets another chance
GONE_SURELY = 0.05              # seconds until our windows are out of the pictures. Measured by others: 9 to 42 ms
GONE = 0.12                     # the same when the place of the bar goes on looking as it did
BLACK = 0xFF000000

Place = tuple[int, int, int, int]


@dataclass
class Own:
    """Our windows on the screen, as the ui has told. Places are pixels of the desktop: left, top, width, height."""
    bars: tuple[int, ...] = ()
    drawings: int = 0                                           # the window over the whole monitor in which the AI draws
    shown: list[Place] = field(default_factory=list)            # where one sees the bar, which is opaque there
    drawn: list[Place] = field(default_factory=list)            # where something is drawn just now; generously, for it moves and fades
    cord: curtain.Cord | None = None

    @property
    def all(self) -> tuple[int, ...]:
        return tuple(w for w in (*self.bars, self.drawings) if w)


class Screen:
    ways: ClassVar[list[Any]] = [Session, Duplication, Gdi]

    def __init__(self, handle: int):
        monitor = describe(handle)
        if monitor is None:
            raise Lost("there is no such monitor")
        self.monitor, self.own = monitor, Own()
        self.lock = threading.RLock()
        self.mirror = Mirror(monitor.width, monitor.height)
        self._source: Any = None
        self._not_before: dict[str, float] = {}
        self._out: tuple[int, ...] = ()                 # what a session leaves out now
        self.trouble: dict[str, str] = {}               # why a way was not taken; for `tandem doctor`

    @property
    def way(self) -> str:
        return self._source.name if self._source else ""

    @property
    def clean(self) -> bool:
        """Are our windows left out of `update` too? Otherwise whoever compares pictures has to leave their places out."""
        return bool(self._source and self._source.leaves_out)

    # ---- the source

    def _open(self) -> Any:
        ways = [w for w in self.ways if w is not Duplication or not is_remote()]        # there it can stop without a word (see WebRTC)
        for way in ways:
            if time.perf_counter() < self._not_before.get(way.name, 0.0):
                continue
            source = None
            try:
                source = way(self.monitor)
                self.mirror = Mirror(self.monitor.width, self.monitor.height)
                source.update(self.mirror)
            except (Refused, Lost, Locked) as e:
                if source:
                    source.close()
                if isinstance(e, Locked):
                    raise
                self.trouble[way.name] = str(e)
                print(f"screen: no picture through {way.name}: {e}", file=sys.stderr)
                self._not_before[way.name] = time.perf_counter() + (TRY_AGAIN if isinstance(e, Refused) else 1.0)
                continue
            self._source, self._out = source, ()
            return source
        raise Lost("there is no way to take a picture of this monitor")

    def _drop(self) -> None:
        source, self._source = self._source, None
        if source:
            source.close()

    def _with(self, work: Callable[[Any], Any]) -> Any:
        """Do something with the source. When it breaks off, begin again, if need be in another way."""
        with self.lock:
            now = describe(self.monitor.handle)
            if now is None:
                self._drop()
                raise Lost("the monitor has been unplugged")
            if now != self.monitor or self._source and self._source.factory and not self._source.factory.IsCurrent():
                self._drop()                                # HDR has been switched on or off, say: the colours would be wrong from now on
                self.monitor = now
            for attempt in range(4):
                try:
                    return work(self._source or self._open())
                except Locked:
                    self._drop()
                    raise
                except Lost:
                    self._drop()
                    if attempt == 3:
                        raise
                    time.sleep(0.05 * (attempt + 1))        # while the resolution changes nothing can be had for a moment

    def rest(self) -> None:
        """Nobody needs pictures for a while: give the memory and the place among the four back."""
        with self.lock:
            self._drop()

    # ---- pictures

    def update(self, fresh: bool = False) -> None:
        """Bring the mirror up to date. Quick: usually nothing has changed. fresh: what is on the screen now must be in it, not only what
        has arrived by now. That takes some milliseconds, also when nothing has changed."""
        def work(source: Any) -> None:
            if source.leaves_out and self._out != self.own.all:
                self._leave_out(source, self.own.all)
            elif fresh:
                source.now(self.mirror)
            else:
                source.update(self.mirror)
        self._with(work)

    def look(self) -> tuple[np.ndarray, np.ndarray]:
        """Two copies of the screen as it is at this very moment: one for the AI, without our bar, but with what it has drawn; and one
        without anything of ours, with which the screen is compared later. The same one twice when nothing is drawn."""
        return self._with(lambda source: (self._look if source.leaves_out else self._look_behind_the_curtain)(source))

    def _leave_out(self, source: Any, windows: tuple[int, ...]) -> None:
        source.leave_out(windows)
        self._out = windows
        source.wait(self.mirror)

    def _look(self, source: Any) -> tuple[np.ndarray, np.ndarray]:
        popups, own = popups_of(self.own.all), self.own
        drawn = None
        if own.drawings and self._places(own.drawn):
            self._leave_out(source, (*own.bars, *popups))
            drawn = self.mirror.pixels.copy()
        self._leave_out(source, (*own.all, *popups))
        clean = self.mirror.pixels.copy()
        return clean if drawn is None else drawn, clean

    def _look_behind_the_curtain(self, source: Any) -> tuple[np.ndarray, np.ndarray]:
        own, bar, drawings = self.own, self._places(self.own.shown), self._places(self.own.drawn)
        source.now(self.mirror)
        drawn = clean = self.mirror.pixels.copy()
        if not own.cord:
            return drawn, clean
        with own.cord.drawn() as draw:                          # it stays open when nothing of ours is on this monitor
            if bar:
                drawn = clean = self._without(source, draw, curtain.BAR, bar)
            if drawings:
                clean = self._without(source, draw, curtain.DRAWINGS, drawings)
                if not (clean[::8, ::8] & 0xFFFFFF).any() and (drawn[::8, ::8] & 0xFFFFFF).any():
                    clean = drawn               # it came out black, and that window covers the whole monitor: better with the drawings
        return drawn, clean

    def _without(self, source: Any, draw: Callable[[int], bool], kind: int, places: list[tuple[slice, slice]]) -> np.ndarray:
        """Our windows leave the pictures only when Windows next puts the screen together, and nothing tells when that was. That their place
        looks different is no proof: the bar may have moved by itself, or be on its way back from the last look. So some time has to pass in
        any case; and when it still looks the same after that, a little more."""
        before = [self.mirror.pixels[p].copy() for p in places]
        started = time.perf_counter()
        if not draw(kind):
            print("screen: our own windows could not be left out", file=sys.stderr)
            return self.mirror.pixels.copy()
        while True:
            W.DwmFlush()                                    # until the next time the screen has been put together
            source.now(self.mirror)
            waited = time.perf_counter() - started
            different = any(not np.array_equal(b, self.mirror.pixels[p]) for b, p in zip(before, places))
            if waited > GONE or waited > GONE_SURELY and different:
                break
            time.sleep(0.002)                               # it comes back at once when nothing is being put together
        picture = self.mirror.pixels.copy()
        for p in places if kind == curtain.BAR else ():
            if (picture[p] == BLACK).all():                 # on some computers a window that is to be left out comes out black
                self._paint_over(picture, p)
        return picture

    def _places(self, rects: list[Place]) -> list[tuple[slice, slice]]:
        """Where these places of the desktop lie in the picture, as far as they are on this monitor."""
        m, out = self.monitor, []
        for x, y, w, h in rects:
            l, t, r, b = max(0, x - m.left), max(0, y - m.top), min(m.width, x - m.left + w), min(m.height, y - m.top + h)
            if l < r and t < b:
                out.append((slice(t, b), slice(l, r)))
        return out

    @staticmethod
    def _paint_over(picture: np.ndarray, place: tuple[slice, slice]) -> None:
        """Better the colour of the surroundings than a black box, which the AI takes for a window."""
        rows, cols = place
        around = picture[max(0, rows.start - 1), cols] if rows.start else picture[min(picture.shape[0] - 1, rows.stop), cols]
        values, counts = np.unique(around, return_counts=True)
        picture[place] = values[counts.argmax()]


class Camera:
    """What one thread of the driver sees of a monitor. Several can look at the same one; each has a picture of its own, which its next
    look overwrites."""

    def __init__(self, screen: Screen):
        self.screen = screen
        self._mirror: Mirror | None = None
        self._pixels = np.zeros((0, 0), np.uint32)
        self._n = -1

    @property
    def size(self) -> tuple[int, int]:
        return self.screen.monitor.width, self.screen.monitor.height

    def grab(self) -> np.ndarray:
        """The whole monitor as (height, width) numbers 0xFFRRGGBB. The next grab overwrites it."""
        with self.screen.lock:
            self.screen.update()
            mirror = self.screen.mirror
            if mirror is not self._mirror:
                self._mirror, self._pixels, self._n = mirror, mirror.pixels.copy(), mirror.n
            elif mirror.n != self._n:
                mirror.copy_since(self._n, self._pixels)
                self._n = mirror.n
            return self._pixels

    def refresh(self) -> None:
        """What comes next is not older than this moment. To be called before one believes that the screen is at rest, and before a click."""
        self.screen.update(fresh=True)

    def part(self, rect: Place) -> np.ndarray:
        """A place of the monitor (left, top, width, height, from its own corner) as a copy."""
        x, y, w, h = rect
        with self.screen.lock:
            self.screen.update()
            return self.screen.mirror.pixels[y:y + h, x:x + w].copy()

    def look(self) -> tuple[np.ndarray, np.ndarray]:
        return self.screen.look()


def popups_of(windows: tuple[int, ...]) -> tuple[int, ...]:
    """Windows that belong to one of ours: the hint and the list of choices of a page in WebView2 are windows of Edge's own process."""
    if not windows:
        return ()
    found: list[int] = []

    @WNDENUMPROC
    def each(window: int, data: int) -> int:
        if W.GetWindow(window, GW_OWNER) in windows and window not in windows and W.IsWindowVisible(window):
            found.append(window)
        return 1
    W.EnumWindows(each, 0)
    return tuple(found)


_screens: dict[int, Screen] = {}
_screens_lock = threading.Lock()


def screen(handle: int) -> Screen:
    """The one and only `Screen` of a monitor: Windows lets a process duplicate it only once."""
    with _screens_lock:
        if handle not in _screens:
            _screens[handle] = Screen(handle)
        return _screens[handle]
