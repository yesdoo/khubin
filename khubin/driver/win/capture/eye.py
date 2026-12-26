"""One monitor, for all threads of the driver: chooses how to take its picture, and goes on in another way when one breaks off.

Windows lets a process duplicate a monitor only once, so there is one `Eye` for each, see eye()."""
from __future__ import annotations

import math
import sys
import threading
import time
from typing import Any, Callable, ClassVar, Sequence

import numpy as np

from ..api import user32
from ..curtain import Cord
from ..reach import desktop_is_ours
from .duplication import Duplication
from .gdi import Gdi
from .mirror import Locked, Lost, Mirror, Refused
from .monitors import Display, describe, is_remote
from .session import Session

TRY_AGAIN = 1.0, 300.0          # seconds until a way that did not work gets another chance: at first, and at most. Twice as long each time
WORTH = 20                      # and this many times as long as the attempt took: a session that brings no picture is waited for 1.5 s
GONE_SURELY = 0.08              # seconds until our windows are out of the pictures. On GitHub's machines: 31 to 62 ms, 35 to 68 with a web page in them
GONE = 0.15                     # the same when their place goes on looking as it did
STAYS = 0.4                     # and so long after the last word the ui certainly leaves them out: curtain.AT_MOST with room to spare
BLACK = 0xFF000000
IDLE = 30.0                     # seconds without a picture after which all of it is given back: at 4K a session takes 170 MB

Place = tuple[slice, slice]     # rows and columns of the picture


class Eye:
    ways: ClassVar[list[Any]] = [Session, Duplication, Gdi]

    def __init__(self, handle: int, everything: bool = False):
        """everything: also our own windows, for somebody else who looks at the screen."""
        monitor = describe(handle)
        if monitor is None:
            raise Lost("there is no such monitor")
        self.monitor, self._everything = monitor, everything
        self.ours: tuple[int, ...] = ()                 # our windows that are to be left out, where that is possible
        self.lock = threading.RLock()
        self.mirror = Mirror(monitor.width, monitor.height)
        self._source: Any = None
        self._again: dict[str, tuple[float, float]] = {}        # a way that did not work: when it gets another chance, and after how long
        self._better_at = math.inf                      # when a way that is better than the present one does
        self._out: tuple[tuple[int, bool], ...] | None = None   # what a session leaves out now, see _as_seen
        self._behind, self._back_at = 0, 0.0            # the kinds of windows for which the curtain is drawn, and until when
        self._used, self._keeper = 0.0, False

    @property
    def way(self) -> str:
        return self._source.name if self._source else ""

    @property
    def clean(self) -> bool:
        """Are our windows missing in its pictures by themselves? Otherwise they have to be taken out."""
        return bool(self._source and self._source.leaves_out)

    # ---- the source

    def _open(self) -> Any:
        ways = [w for w in self.ways if w is not Duplication or not is_remote() and not self._everything]       # in there it can stop without a word
        due = [w for w in ways if self._due(w) <= time.perf_counter()]
        for way in (*due, *(w for w in ways if w not in due)):                          # better one of the others than no picture at all
            started, source = time.perf_counter(), None
            try:
                source = way(self.monitor)
                self.mirror = Mirror(self.monitor.width, self.monitor.height)
                source.update(self.mirror)
            except (Refused, Lost, Locked) as e:
                if source:
                    source.close()
                if isinstance(e, Locked):
                    raise
                self._did_not_work(way, e, time.perf_counter() - started)
                continue
            if source.factory and not source.factory.IsCurrent():
                source.factory = None                   # it never is on this computer, and that must not make us begin again all the time
            self._source, self._out = source, None
            self._better_at = min((self._due(w) for w in ways[:ways.index(way)]), default=math.inf)
            if not self._keeper:
                self._keeper = True
                threading.Thread(target=self._rest_when_idle, name="eye", daemon=True).start()
            return source
        raise Lost("there is no way to take a picture of this monitor")

    def _due(self, way: Any) -> float:
        return self._again.get(way.name, (0.0, 0.0))[0]

    def _did_not_work(self, way: Any, e: Exception, took: float = 0.0) -> None:
        now, (due, last), (least, most) = time.perf_counter(), self._again.get(way.name, (0.0, 0.0)), TRY_AGAIN
        longer = 2 * last if now < due + most else 0.0      # what went wrong long ago was another matter
        pause = math.inf if isinstance(e, Refused) else min(most, max(least, longer, WORTH * took))
        self._again[way.name] = now + pause, pause
        print(f"driver: no picture through {way.name}: {e}", file=sys.stderr)

    def _drop(self) -> None:
        source, self._source = self._source, None
        if source:
            source.close()

    def _with(self, work: Callable[[Any], Any]) -> Any:
        """Do something with the source. When it breaks off, begin again, if need be in another way."""
        with self.lock:
            self._used = time.monotonic()
            now = describe(self.monitor.handle)
            if now is None:
                self._drop()
                raise Lost("the monitor has been unplugged")
            if not desktop_is_ours():                       # not every way notices it by itself; an old picture must not pass for the screen
                self._drop()
                raise Locked("the lock screen or a question of Windows is up")
            if now != self.monitor or self._source and self._source.factory and not self._source.factory.IsCurrent():
                self._drop()                                # HDR has been switched on or off, say: the colours would be wrong from now on
                self.monitor = now
            elif self._source and time.perf_counter() >= self._better_at:
                self._drop()                                # a better way did not work when this one was chosen: while the resolution changed, say
            for attempt in range(4):
                try:
                    return work(self._source or self._open())
                except Locked:
                    self._drop()
                    raise
                except Lost as e:
                    if attempt and self._source:            # it opens again and again but does not do its work: the next one, please
                        self._did_not_work(type(self._source), e)
                    self._drop()
                    if attempt == 3:
                        raise
                    time.sleep(0.05 * (attempt + 1))        # while the resolution changes nothing can be had for a moment

    def _rest_when_idle(self) -> None:
        while True:
            time.sleep(IDLE / 6)
            with self.lock:
                if time.monotonic() - self._used > IDLE:
                    self._drop()
                    self._keeper = False
                    return

    # ---- pictures

    def update(self, fresh: bool = False) -> None:
        """Bring the mirror up to date. Quick: usually nothing has changed. fresh: what is on the screen now must be in it, not only what
        has arrived by now. That takes some milliseconds, also when nothing has changed."""
        def work(source: Any) -> None:
            if source.leaves_out and self._out != self._as_seen(self.ours):
                self._leave_out(source, self.ours)
            elif fresh:
                source.now(self.mirror)
            else:
                source.update(self.mirror)
        self._with(work)

    # ---- a source that leaves windows out

    @staticmethod
    def _as_seen(windows: Sequence[int]) -> tuple[tuple[int, bool], ...]:
        """These windows, and which of them are there to be seen. Windows does not leave out a handle, but what its window shows at the moment of the
        call. So the list has to be set again when one of them has come (the drawings do so all the time)."""
        return tuple((w, bool(user32.IsWindowVisible(w))) for w in windows)

    def _leave_out(self, source: Any, windows: Sequence[int]) -> None:
        self._out = self._as_seen(windows)
        source.leave_out(windows)
        source.wait(self.mirror)

    def with_window(self, window: int) -> np.ndarray | None:
        """A picture in which this one of our windows can be seen, the others not. None when it makes no difference."""
        def work(source: Any) -> np.ndarray | None:
            if not source.leaves_out:
                return None
            self._leave_out(source, [w for w in self.ours if w != window])
            seen = self.mirror.pixels.copy()
            self._leave_out(source, self.ours)
            return None if np.array_equal(seen, self.mirror.pixels) else seen
        return self._with(work)

    # ---- a source that does not

    def behind(self, cord: Cord, kinds: int, places: Sequence[Place]) -> np.ndarray | None:
        """The screen as it is now without these kinds of our windows, which are seen at `places`; None when that does not work. They stay away for a
        moment, so that the next look can follow at once; `back` brings them back earlier."""
        def work(source: Any) -> np.ndarray | None:
            missing = kinds & ~(self._behind if time.perf_counter() < self._back_at else 0)
            source.now(self.mirror)
            before = self.mirror.pixels.copy() if missing else None
            started = time.perf_counter()
            if not cord.pull(kinds, True):
                self.back(cord)
                return None
            self._behind, self._back_at = kinds | self._behind if started < self._back_at else kinds, started + STAYS
            # They leave the pictures only when Windows next puts the screen together, and nothing tells when that was. That their place looks different is
            # no proof: the bar may have moved by itself, or be on its way back from the last look. So some time has to pass in any case; and when
            # it still looks the same after that, a little more.
            while before is not None:
                waited = time.perf_counter() - started          # what counts is when the picture is taken, not when it is there
                source.now(self.mirror)                         # it waits until the screen has been put together anew
                if waited > GONE or waited > GONE_SURELY and any(not np.array_equal(before[p], self.mirror.pixels[p]) for p in places):
                    break
                time.sleep(0.002)                               # it comes back at once when nothing is being put together
            picture = self.mirror.pixels.copy()
            if before is not None and places and all(_came_out_black(before[p], picture[p]) for p in places):
                self.back(cord)                                 # a window that was hidden before does so on some systems (seen on Server 2022)
                return None
            return picture
        return self._with(work)

    def back(self, cord: Cord, wait: bool = False) -> None:
        with self.lock:
            away, self._behind = self._behind, 0
            if away:
                cord.pull(away, False)
                if wait:
                    time.sleep(GONE_SURELY)

    def away(self) -> bool:
        """Is one of our windows out of the pictures at this moment, although it is on the screen?"""
        return bool(self._behind) and time.perf_counter() < self._back_at + 2 * STAYS


def _came_out_black(before: np.ndarray, now: np.ndarray) -> bool:
    """The place is a little larger than what one sees of our window."""
    return bool((now == BLACK).mean() > 0.6 > (before == BLACK).mean())


_eyes: dict[tuple[int, bool], Eye] = {}
_eyes_lock = threading.Lock()


def eye(handle: int, everything: bool = False) -> Eye:
    """The one and only of this monitor. everything: with our own windows. Where they are never left out by themselves it is the same one."""
    with _eyes_lock:
        if (handle, everything) not in _eyes:
            _eyes[handle, everything] = Eye(handle, everything)
        return _eyes[handle, everything]
