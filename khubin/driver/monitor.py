"""The live picture for phone and Mac, and the news that much of the screen has changed. Sleeps while nobody wants either.
It shows the screen in use, whichever that is at the moment."""
from __future__ import annotations

import threading
import time
import traceback
from typing import TYPE_CHECKING, Callable

import numpy as np
from PIL import Image, ImageDraw

from .pictures import jpeg, shrunk

if TYPE_CHECKING:
    from .system import Screen

ARROW = ((0, 0), (0, 17), (4, 13), (7, 19), (10, 18), (7, 12), (12, 12))     # css px; the pictures have no pointer in them
JUDGE_EVERY = 0.25              # seconds between two looks whether much has changed
MUCH = 0.05                     # share of the screen that has to be different for that


class Monitor(threading.Thread):
    def __init__(self, new_screen: Callable[[], Screen], scale: float, tell: Callable[..., None],
                 send_frame: Callable[[bytes, int, tuple[int, int]], None]):
        super().__init__(name="monitor", daemon=True)
        self._new_screen, self.scale, self._tell, self._send = new_screen, scale, tell, send_frame
        self._wake = threading.Condition()
        self._stream: tuple[int, tuple[int, int], int] | None = None       # fps, size, quality
        self._changes = False
        self._leave = False
        self._fresh = False
        # from here on only for the thread
        self._screen: Screen | None = None
        self._before: np.ndarray | None = None          # the last picture; the same object as long as nothing has moved
        self._judged: np.ndarray | None = None          # the one at the last judgement
        self._judge_at = 0.0
        self._pointer, self._n = (-1, -1), 0            # as in the last picture that was sent, and how many there were

    def stream(self, on: bool, fps: int = 10, most: tuple[int, int] = (1920, 1080), quality: int = 80) -> None:
        with self._wake:
            self._stream = (max(1, min(30, fps)), most, quality) if on else None
            self._fresh = True                          # somebody new is looking: they need a picture even of a still screen
            self._wake.notify_all()

    def changes(self, on: bool) -> None:
        with self._wake:
            self._changes = on
            self._wake.notify_all()

    def end(self) -> None:
        with self._wake:
            self._leave = True
            self._wake.notify_all()

    def run(self) -> None:
        while True:
            with self._wake:
                while not (self._stream or self._changes or self._leave):
                    self._rest()
                    self._wake.wait()
                if self._leave:
                    break
                stream, changes, fresh, self._fresh = self._stream, self._changes, self._fresh, False
            started = time.monotonic()
            try:
                self._look(stream, fresh)
                self._judge(changes, started)
            except Exception:                           # one picture that cannot be had must not end all of this for good
                traceback.print_exc()
                self._rest()
                time.sleep(1)
            time.sleep(max(0.005, started + (1 / stream[0] if stream else JUDGE_EVERY) - time.monotonic()))
        self._rest()

    def _look(self, stream: tuple[int, tuple[int, int], int] | None, fresh: bool) -> None:
        self._screen = self._screen or self._new_screen()
        now, p, before = self._screen.grab(), self._screen.pointer(), self._before
        moved = before is None or before.shape != now.shape or not np.array_equal(before, now)
        if stream and (moved or fresh or (p.x, p.y) != self._pointer):
            picture, _ = shrunk(now, stream[1])
            self._draw_pointer(picture, p.x, p.y, now.shape[1] / picture.width)
            self._n += 1
            self._send(jpeg(picture, stream[2]), self._n, picture.size)
            self._pointer = (p.x, p.y)
        if moved:
            self._before = now.copy()

    def _judge(self, wanted: bool, at: float) -> None:
        """Has much changed since the last judgement? Not only since the last picture: a phone gets many of them in between."""
        if not wanted:
            self._judged = None
        elif at >= self._judge_at:
            self._judge_at = at + JUDGE_EVERY
            old, new = self._judged, self._before
            self._judged = new
            if old is not None and old is not new and old.shape == new.shape:
                share = float((old[::4, ::4] != new[::4, ::4]).mean())
                if share > MUCH:
                    self._tell("changed", share=round(share, 3))

    def _rest(self) -> None:
        """Nobody is watching: give the memory back."""
        if self._screen:
            self._screen.close()
        self._screen = self._before = self._judged = None

    def _draw_pointer(self, picture: Image.Image, x: int, y: int, k: float) -> None:
        f = self.scale / k * 1.15
        points = [(x / k + ax * f, y / k + ay * f) for ax, ay in ARROW]
        ImageDraw.Draw(picture).polygon(points, fill=(12, 14, 18), outline=(255, 255, 255))
