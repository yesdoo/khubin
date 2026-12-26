"""Pictures of the screen, without our own bar in them.

A `Camera` belongs to one thread: it has its own connection and its own piece of memory shared with the X server,
into which the server writes a whole 4K screen in about 3 ms.
"""
from __future__ import annotations

import ctypes as C
import io
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Iterable

import numpy as np
from PIL import Image

from . import x11
from .windows import Own, Rect, input_shape, inside, visible_rect
from .x11 import COMP, EXT, LIBC, X, Display, ShmInfo

IPC_CREAT, IPC_RMID = 0o1000, 0
SHADOW = 28                     # css px around our bar that its shadow darkens
SAME = 16                       # of 255: two colours that are the same but for a rounding error or a fading shadow
KEEP = 4                        # pictures remembered for comparing before a click
DRAWING_EDGE = 3                # half px around what we have drawn ourselves that count as part of it


class Camera:
    def __init__(self, d: Display | None = None):
        self.d = d or Display()
        self._image = None
        self._shm: ShmInfo | None = None
        self.size = (0, 0)
        self._shared = bool(EXT.XShmQueryExtension(self.d.p))

    def _open(self, w: int, h: int) -> None:
        self._close()
        self.size = (w, h)
        if not self._shared:
            return
        d, info = self.d, ShmInfo()
        image = EXT.XShmCreateImage(d.p, X.XDefaultVisual(d.p, 0), X.XDefaultDepth(d.p, 0), x11.Z_PIXMAP, None, C.byref(info), w, h)
        if not image:
            self._shared = False
            return
        info.shmid = LIBC.shmget(0, image.contents.bytes_per_line * h, IPC_CREAT | 0o600)
        info.shmaddr = LIBC.shmat(info.shmid, None, 0) if info.shmid >= 0 else None
        if info.shmid < 0 or info.shmaddr in (None, C.c_void_p(-1).value):
            self._shared = False
            return
        image.contents.data = info.shmaddr
        with d.trap() as errors:
            EXT.XShmAttach(d.p, C.byref(info))
        LIBC.shmctl(info.shmid, IPC_RMID, None)         # gone as soon as both sides let go of it, whatever happens
        if errors:
            LIBC.shmdt(info.shmaddr)
            self._shared = False
            return
        self._image, self._shm = image, info

    def _close(self) -> None:
        if self._shm:
            EXT.XShmDetach(self.d.p, C.byref(self._shm))
            self.d.sync()
            LIBC.shmdt(self._shm.shmaddr)
            X.XFree(self._image)
            self._image = self._shm = None

    def close(self) -> None:
        self._close()
        self.d.close()

    def grab(self) -> np.ndarray:
        """The whole screen as (height, width) numbers 0xXXRRGGBB. The next grab overwrites it."""
        while True:
            w, h = self.d.size()
            if (w, h) != self.size:
                self._open(w, h)                        # a new monitor, xrandr, a remote session of another size
            if self._image and EXT.XShmGetImage(self.d.p, self.d.root, self._image, 0, 0, x11.ALL_PLANES):
                stride = self._image.contents.bytes_per_line
                flat = np.ctypeslib.as_array(C.cast(self._shm.shmaddr, C.POINTER(C.c_uint32)), shape=(h, stride // 4))
                return flat[:, :w]
            try:
                return self.part((0, 0, w, h))
            except OSError:
                if self.d.size() == (w, h):             # otherwise it has changed in this very moment: once more
                    raise

    def part(self, rect: Rect, drawable: int = 0) -> np.ndarray:
        """A rectangle of the screen, or of a window's own picture, as a copy."""
        x, y, w, h = rect
        image = X.XGetImage(self.d.p, drawable or self.d.root, x, y, w, h, x11.ALL_PLANES, x11.Z_PIXMAP)
        if not image:
            raise OSError("the X server gave no picture")
        i = image.contents
        try:
            return np.frombuffer(C.string_at(i.data, i.bytes_per_line * h), np.uint32).reshape(h, -1)[:, :w].copy()
        finally:
            i.destroy_image(C.cast(image, C.c_void_p))

    # ---- what our bar hides

    def without(self, own: Own, screen: np.ndarray, scale: float) -> list[Rect]:
        """Replace what our bar has drawn in the picture by what lies under it. Returns the places. Only pixels in which one
        really sees the bar are touched: GNOME's own panel and its notifications are no windows, nobody could put them back."""
        d, margin, (sw, sh) = self.d, round(SHADOW * scale), self.size
        places = []
        for bar in own.bars:
            a = d.attributes(bar)
            if a is None or a.map_state != x11.VIEWABLE:
                continue
            shown = [(a.x + x - margin, a.y + y - margin, w + 2 * margin, h + 2 * margin) for x, y, w, h in input_shape(d, bar)]
            for x, y, w, h in _merged(shown):
                x0, y0, x1, y1 = max(0, x, a.x), max(0, y, a.y), min(sw, x + w, a.x + a.width), min(sh, y + h, a.y + a.height)
                rect = (x0, y0, x1 - x0, y1 - y0)
                if x1 <= x0 or y1 <= y0 or (drawn := self._of_window(bar, (x0 - a.x, y0 - a.y, *rect[2:]))) is None:
                    continue
                below, part = self._below(own, rect, _colour_around(screen, rect)), screen[y0:y1, x0:x1]
                expected = below.copy()
                _blend(expected, drawn)
                part[:] = np.where((drawn >> 24 != 0) & (_apart(expected, part) <= SAME), below, part)
                places.append(rect)
        return places

    def without_drawings(self, own: Own, screen: np.ndarray, part: np.ndarray, rect: Rect) -> None:
        """Take the AI's own drawings out of a part of the picture, above all the arrowhead beside the mouse, which would
        cover the very button that is to be read."""
        a = self.d.attributes(own.overlay) if own.overlay else None
        if a is None or a.map_state != x11.VIEWABLE:
            return
        x, y, w, h = rect
        ix, iy = max(x, a.x), max(y, a.y)
        iw, ih = min(x + w, a.x + a.width) - ix, min(y + h, a.y + a.height) - iy
        if iw <= 0 or ih <= 0 or (glass := self._of_window(own.overlay, (ix - a.x, iy - a.y, iw, ih))) is None:
            return
        drawn = np.zeros((h, w), bool)
        drawn[iy - y:iy - y + ih, ix - x:ix - x + iw] = glass >> 24 != 0
        if drawn.any():                                 # only there: composing all that lies below a whole screen takes half a second
            (top, bottom), (left, right) = ((int(at[0]), int(at[-1]) + 1) for at in (np.flatnonzero(drawn.any(axis=1)), np.flatnonzero(drawn.any(axis=0))))
            spot, place = np.s_[top:bottom, left:right], (x + left, y + top, right - left, bottom - top)
            part[spot][drawn[spot]] = self._below(own, place, _colour_around(screen, place))[drawn[spot]]

    def shows(self, window: int, screen: np.ndarray, scale: float) -> bool:
        """Can a program's new window be seen in this picture of the screen as it has drawn itself? Not when it is still empty,
        when the window manager has yet to show it, or while it is flying in. Five lines across it are compared: the title,
        the buttons at the bottom, and three in between."""
        d, top = self.d, self.d.toplevel(window)
        r, a = visible_rect(d, window), d.attributes(top) if top else None
        if r is None or a is None or r[2] < 8 or r[3] < 8:
            return True                                 # it has gone again, or there is nothing to see of it
        (sh, sw), (x, y, w, h) = screen.shape, r
        x0, x1, edge = max(x, a.x, 0), min(x + w, a.x + a.width, sw), min(round(22 * scale), h // 2)
        empty, same = True, []
        for row in (edge, h * 3 // 10, h // 2, h * 7 // 10, h - 1 - edge):
            if x1 - x0 < 8 or not (0 <= y + row < sh and a.y <= y + row < a.y + a.height):
                continue
            line = self._of_window(top, (x0 - a.x, y + row - a.y, x1 - x0, 1))
            if line is None:
                return True                             # nobody can tell
            empty = empty and line.min() == line.max()
            same.append(((line[0] ^ screen[y + row, x0:x1]) & 0xF8F8F8 == 0).mean())
        return not same or not empty and sum(same) / len(same) > 0.7

    def hidden(self, own: Own, rect: Rect) -> np.ndarray:
        """Which pixels of a place, in half size, lie below our bar, a card that is just fading away, or our drawings."""
        x, y, w, h = rect
        spots = np.zeros(((h + 1) // 2, (w + 1) // 2), bool)
        for window in own.windows:
            a = self.d.attributes(window)
            if a is None or a.map_state != x11.VIEWABLE:
                continue
            ix, iy = max(x, a.x), max(y, a.y)
            iw, ih = min(x + w, a.x + a.width) - ix, min(y + h, a.y + a.height) - iy
            if iw > 0 and ih > 0 and (glass := self._of_window(window, (ix - a.x, iy - a.y, iw, ih))) is not None:
                rows, cols = np.nonzero(glass >> 24 if a.depth == 32 else np.ones_like(glass))
                spots[(rows + iy - y) // 2, (cols + ix - x) // 2] = True
        for _ in range(DRAWING_EDGE if spots.any() else 0):         # they fade and grow while we look
            spots = _wider(spots)
        return spots

    def _of_window(self, window: int, rect: Rect) -> np.ndarray | None:
        """A window's own picture, whatever lies above it."""
        with self.d.trap() as errors:
            pixmap = COMP.XCompositeNameWindowPixmap(self.d.p, window)
        if errors or not pixmap:
            return None
        try:
            return self.part(rect, pixmap)
        except OSError:
            return None
        finally:
            X.XFreePixmap(self.d.p, pixmap)

    def programs(self, own: Own, rect: Rect) -> np.ndarray | None:
        """A place as the programs' windows have drawn it, whatever lies above them: our own things, a notification of GNOME.
        None when a window there cannot be read."""
        return self._below(own, rect, 0xFF000000, complete=True)

    def _below(self, own: Own, rect: Rect, paper: int, complete: bool = False) -> np.ndarray | None:
        x, y, w, h = rect
        d, layers = self.d, []
        for window in reversed(d.children(d.root)):     # from the top
            if window in own.windows:
                continue
            a = d.attributes(window)
            if a is None or a.map_state != x11.VIEWABLE or a.window_class == x11.INPUT_ONLY:
                continue
            ix, iy = max(x, a.x), max(y, a.y)
            iw, ih = min(x + w, a.x + a.width) - ix, min(y + h, a.y + a.height) - iy
            if iw <= 0 or ih <= 0:
                continue
            pixels = self._of_window(window, (ix - a.x, iy - a.y, iw, ih))
            if pixels is None:
                if complete:
                    return None
                continue
            if a.depth != 32:
                pixels |= 0xFF000000                    # no transparency: what is in the top byte means nothing
            layers.append((ix - x, iy - y, pixels))
            if (iw, ih) == (w, h) and (pixels >> 24).min() == 255:
                break                                   # nothing further down can be seen
        base = np.full((h, w), paper, np.uint32)
        for lx, ly, pixels in reversed(layers):
            ph, pw = pixels.shape
            _blend(base[ly:ly + ph, lx:lx + pw], pixels)
        d.log_errors()
        return base


def _apart(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The greatest difference in one colour, pixel by pixel."""
    x, y = (np.ascontiguousarray(p).view(np.uint8).reshape(*p.shape, 4)[..., :3].astype(np.int16) for p in (a, b))
    return np.abs(x - y).max(axis=2)


def _wider(mask: np.ndarray) -> np.ndarray:
    """The marked pixels and those next to them."""
    out = mask.copy()
    out[1:] |= mask[:-1]
    out[:-1] |= mask[1:]
    out[:, 1:] |= mask[:, :-1]
    out[:, :-1] |= mask[:, 1:]
    return out


def _merged(rects: list[Rect]) -> list[Rect]:
    """One rectangle around those that touch, so that nothing is composed twice."""
    out: list[Rect] = []
    for r in rects:
        while hit := next((o for o in out if r[0] < o[0] + o[2] and o[0] < r[0] + r[2] and r[1] < o[1] + o[3] and o[1] < r[1] + r[3]), None):
            out.remove(hit)
            x0, y0 = min(r[0], hit[0]), min(r[1], hit[1])
            r = (x0, y0, max(r[0] + r[2], hit[0] + hit[2]) - x0, max(r[1] + r[3], hit[1] + hit[3]) - y0)
        out.append(r)
    return out


def _colour_around(screen: np.ndarray, rect: Rect) -> int:
    """The commonest colour right above and below a place: a good guess for a wallpaper, which is no window."""
    x, y, w, h = rect
    rows = [screen[r, x:x + w] for r in (y - 1, y + h) if 0 <= r < screen.shape[0]]
    if not rows:
        return 0xFF202020
    values, counts = np.unique(np.concatenate(rows) | 0xFF000000, return_counts=True)
    return int(values[counts.argmax()])


def _blend(below: np.ndarray, above: np.ndarray) -> None:
    """Lay a picture with (premultiplied) transparency over another, in place."""
    alpha = above >> 24
    if alpha.min() == 255:
        below[:] = above
        return
    rest = 255 - alpha
    a, b = above.view(np.uint8).reshape(*above.shape, 4), below.view(np.uint8).reshape(*below.shape, 4)
    mixed = a + (b.astype(np.uint16) * rest[..., None] // 255).astype(np.uint16)
    b[:] = np.minimum(mixed, 255).astype(np.uint8)


# ------------------------------------------------------------------ pictures for the AI and for the phone


_bands = ThreadPoolExecutor(4, thread_name_prefix="shrink")     # Pillow lets go of Python's lock while it computes


def _in_bands(source: Image.Image, size: tuple[int, int], make: Callable[[Image.Image, int, int], Image.Image]) -> Image.Image:
    """Build a picture of this size from four strips made at the same time."""
    out = Image.new(source.mode, size)
    edges = [round(size[1] * i / 4) for i in range(5)]
    for top, strip in zip(edges, _bands.map(lambda i: make(source, edges[i], edges[i + 1]), range(4))):
        out.paste(strip, (0, top))
    return out


def shrunk(pixels: np.ndarray, most: tuple[int, int]) -> tuple[Image.Image, np.ndarray]:
    """The picture in at most this size, and its half-size version for later comparison."""
    h, w = pixels.shape
    whole = Image.frombuffer("RGBX", (w, h), np.ascontiguousarray(pixels), "raw", "RGBX", 0, 1)     # really BGRX: turned round below
    half = _in_bands(whole, ((w + 1) // 2, (h + 1) // 2), lambda im, a, b: im.reduce(2, (0, 2 * a, w, min(h, 2 * b)))) if h >= 16 else whole.reduce(2)
    f = max(w / most[0], h / most[1], 1.0)
    size = (round(w / f), round(h / f))
    small = whole if size == (w, h) else half if f >= 2 else whole
    if small.size != size:
        ky, bilinear = small.height / size[1], Image.Resampling.BILINEAR
        small = _in_bands(small, size, lambda im, a, b: im.resize((size[0], b - a), bilinear, (0, a * ky, im.width, b * ky))) if size[1] >= 16 \
            else small.resize(size, bilinear)
    return Image.frombuffer("RGB", size, small.tobytes(), "raw", "BGRX", 0, 1), np.asarray(half)


def jpeg(image: Image.Image, quality: int) -> bytes:
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality)
    return out.getvalue()


@dataclass
class Shot:
    """A picture the AI was shown, or a part of one."""
    n: int
    k: float                                # screen px per picture px
    size: tuple[int, int]
    origin: tuple[int, int] = (0, 0)        # screen px
    half: np.ndarray | None = None
    hidden: tuple[tuple[tuple[int, int], np.ndarray], ...] = ()     # in `half`: where our bar and our drawings were
    windows: tuple[tuple[int, Rect], ...] = ()                      # of the programs, topmost first

    def screen(self, x: float, y: float) -> tuple[int, int]:
        return round(self.origin[0] + (x + 0.5) * self.k), round(self.origin[1] + (y + 0.5) * self.k)

    def window_at(self, x: int, y: int) -> int:
        return window_at(self.windows, x, y)

    def picture(self, x: float, y: float) -> tuple[int, int]:
        return round((x - self.origin[0]) / self.k), round((y - self.origin[1]) / self.k)


def window_at(windows: Iterable[tuple[int, Rect]], x: int, y: int) -> int:
    """The topmost of these windows at a point of the screen, 0 for none."""
    return next((w for w, r in windows if inside(r, x, y)), 0)


class Album:
    """The last few pictures, by number. Used by several threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._shots: OrderedDict[int, Shot] = OrderedDict()
        self._n = 0
        self.last: Shot | None = None       # the last picture of the whole screen

    def add(self, **what) -> Shot:
        with self._lock:
            self._n += 1
            shot = self._shots[self._n] = Shot(self._n, **what)
            if shot.half is not None:
                self.last = shot
                whole = [n for n, s in self._shots.items() if s.half is not None]
                for n in whole[:-KEEP]:
                    self._shots[n].half, self._shots[n].hidden = None, ()       # still good for its coordinates
            while len(self._shots) > 200:
                self._shots.popitem(last=False)
            return shot

    def before(self, shot: Shot) -> list[Shot]:
        """Earlier pictures of the whole screen that are still remembered, the latest first."""
        with self._lock:
            return [s for n, s in reversed(self._shots.items()) if n < shot.n and s.half is not None]

    def get(self, n: int) -> Shot | None:
        with self._lock:
            return self._shots.get(n)
