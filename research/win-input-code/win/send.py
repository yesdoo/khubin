"""Everything we do with mouse and keyboard goes out here, and carries our mark.

Windows puts the mark (dwExtraInfo) next to the event wherever it is reported, also in raw input, where it has 32 bits. So the
watcher need not guess who it was. A few programs take a key away and send it again without the mark: PowerToys when it has
changed a key, some input methods. For those the last keys are kept for a moment, see Echo.

The mark also says which call of SendInput it was. That is how we find out what Windows never tells: whether it has thrown
something away. What does not come back to the watcher was not done, see Sender.seen.
"""
from __future__ import annotations

import ctypes as C
import threading
import time
from collections import deque

from tandem.driver.stop import Refused

from .api import (INPUT, INPUT_KEYBOARD, INPUT_MOUSE, KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, MOUSEEVENTF_ABSOLUTE,
                  MOUSEEVENTF_MOVE, MOUSEEVENTF_VIRTUALDESK, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN,
                  SM_YVIRTUALSCREEN, cursor, error, kernel32, user32)
from .strokes import Stroke, sided, units

MARK = 0x54440000           # "TD", and behind it a number. Not 0xFF5157xx: that is what Windows itself writes on the mouse events of pens and touch
NUMBERS = 0x4000            # they run below this and begin again. Our bar sends 0x54444D31: ours as well, but none of these
KEEP = 0.3                  # seconds
BACK = 1.0                  # seconds until a press of ours must be back at the watcher. It takes a millisecond, but after a false alarm the AI would press again


class Echo:
    """Keys that we have sent just now. One that comes back without the mark, and from no keyboard, is one of these."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sent: deque[tuple[float, int, bool]] = deque()

    def sent(self, vk: int, pressed: bool) -> None:
        with self._lock:
            self._sent.append((time.monotonic() + KEEP, sided(vk), pressed))

    def is_ours(self, vk: int, pressed: bool) -> bool:
        now = time.monotonic()
        with self._lock:
            while self._sent and self._sent[0][0] < now:
                self._sent.popleft()
            for entry in self._sent:
                if entry[1:] == (sided(vk), pressed):
                    self._sent.remove(entry)
                    return True
        return False


def moved(x: int, y: int) -> INPUT:
    """Go to this pixel of the whole desktop, over all screens."""
    left, top = user32.GetSystemMetrics(SM_XVIRTUALSCREEN), user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    width, height = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN), user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    return mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, 0, middle(x - left, width), middle(y - top, height))


def middle(p: int, size: int) -> int:
    """A pixel, as the number from 0 to 65535 in its middle. Aimed at its edge, rounding makes it the neighbour."""
    return (2 * min(max(p, 0), size - 1) + 1) * 32768 // size


def mouse(flags: int, data: int = 0, dx: int = 0, dy: int = 0) -> INPUT:
    e = INPUT(type=INPUT_MOUSE)
    e.mi.dx, e.mi.dy, e.mi.mouseData, e.mi.dwFlags = dx, dy, data & 0xFFFFFFFF, flags
    return e


def key(s: Stroke, pressed: bool) -> INPUT:
    e = INPUT(type=INPUT_KEYBOARD)
    e.ki.wVk, e.ki.wScan = s.vk, s.scan & 0xFF
    e.ki.dwFlags = (KEYEVENTF_EXTENDEDKEY if s.scan >> 8 == 0xE0 else 0) | (0 if pressed else KEYEVENTF_KEYUP)
    return e


def character(ch: str) -> list[INPUT]:
    """A character that needs no key. An emoji has two halves; each is pressed and let go, and both go out together. AutoHotkey does
    it so, and Windows Terminal, Firefox and Tk put the halves together again in that order."""
    out = []
    for unit in units(ch):
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            e = INPUT(type=INPUT_KEYBOARD)
            e.ki.wScan, e.ki.dwFlags = unit, flags
            out.append(e)
    return out


class Sender:
    """`echo` and `at` are read by the watcher, and it says `came_back` for each event with our mark."""

    def __init__(self) -> None:
        self.echo = Echo()
        self.at = 0                             # when we sent something last, on the clock of last_input()
        self._news = threading.Condition()
        self._number = self._back = 0           # the last call that raw input has to show, and the last that it has shown

    def send(self, *events: INPUT) -> None:
        """All of it in one piece: Windows lets nobody else's mouse or key in between, unless some program looks at every event
        before it is delivered (a low level hook)."""
        with self._news:
            if any(e.mi.dwFlags if e.type == INPUT_MOUSE else e.ki.wVk for e in events):
                self._number = (self._number + 1) % NUMBERS     # raw input is silent about the rest: characters without a key
            mark = MARK | self._number
        for e in events:
            if e.type == INPUT_MOUSE:
                e.mi.dwExtraInfo = mark
            else:
                e.ki.dwExtraInfo = mark
                if e.ki.wVk:
                    self.echo.sent(e.ki.wVk, not e.ki.dwFlags & KEYEVENTF_KEYUP)
        self.at = kernel32.GetTickCount()       # before as well: the watcher may look between the two
        taken = user32.SendInput(len(events), (INPUT * len(events))(*events), C.sizeof(INPUT))
        why = error()
        self.at = kernel32.GetTickCount()
        if taken != len(events):
            # 5: another desktop has the screen (lock screen, a UAC prompt). That a window is out of our reach is never told.
            raise Refused("locked" if why == 5 else "error", f"Windows took {taken} of {len(events)} events (error {why})")

    def came_back(self, mark: int | None = None) -> None:
        """They come back in the order in which they went out. No mark: another program has taken the last one and sent it again."""
        number = self._number if mark is None else mark & 0xFFFF
        if number < NUMBERS:
            with self._news:
                self._back = number
                self._news.notify_all()

    def seen(self) -> None:
        """Wait until the last of it is back at the watcher. When it does not come, Windows has thrown it away, or the watcher would
        not see the person either. In both cases nothing more may be done."""
        wanted = self._number
        with self._news:
            if not self._news.wait_for(lambda: (self._back - wanted) % NUMBERS < NUMBERS // 2, BACK):
                raise Refused("blind", "Windows has thrown away what we sent, or we do not see what comes in")

    def probe(self) -> None:
        """Does it arrive, and is it seen? For text, whose characters raw input does not show. The mouse goes a pixel aside and is back
        in the same moment."""
        if at := cursor():
            x, y = at
            self.send(moved(x - 1, y), moved(x + 1, y), moved(x, y))
            self.seen()

    def nudge(self) -> None:
        """An event that says nothing. Whoever has sent the last input may bring a window forward."""
        self.send(mouse(0))
