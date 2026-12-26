"""Everything we do with mouse and keyboard goes out here, and carries our mark.

Windows puts the mark (dwExtraInfo) next to the event wherever it is reported, also in raw input, where it has 32 bits. So the
watch need not guess who it was. The mark also says which call of SendInput it was. That is how we find out what Windows never tells:
whether it has thrown something away. What does not come back to the watch was not done, see Sender.seen and ledger.py.
"""
from __future__ import annotations

import ctypes as C
import os
import threading
import time
from functools import cache

from ..stop import Refused
from .api import (INPUT, INPUT_KEYBOARD, INPUT_MOUSE, KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_MOVE,
                  MOUSEEVENTF_VIRTUALDESK, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, error, kernel32, user32)
from .ledger import Ledger, ledger_of
from .strokes import Stroke, units

MARK = 0x4B420000           # "KB", and behind it a number. Not 0xFF5157xx: that is what Windows itself writes on the mouse events of pens and touch
OURS = 0xFFFF0000           # the part of the mark that says that it is ours
NUMBERS = 0x4000            # they run below this and begin again. Our ui marks its own empty event 0x4B424D31: ours as well, but none of these
BACK = 1.0                  # seconds until a press of ours must be back at the watch. It takes a millisecond, but after a false alarm the AI would press again
LOOK = 0.0005               # and so often we look for it, after a first millisecond without a pause. time.sleep is exact on Windows since Python 3.11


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
    """Windows lets nobody else's mouse or key into one call, unless some program looks at every event before it is delivered (a low level hook)."""

    def __init__(self, ledger: Ledger) -> None:
        self._ledger, self._lock = ledger, threading.Lock()

    def send(self, *events: INPUT) -> None:
        """All of it in one piece."""
        ledger = self._ledger
        with self._lock:
            now = kernel32.GetTickCount()
            if any(e.type == INPUT_MOUSE or e.ki.wVk for e in events):
                ledger.number = (ledger.number + 1) % NUMBERS       # raw input is silent about the rest: characters without a key
            mark = MARK | ledger.number
            for e in events:
                if e.type == INPUT_MOUSE:
                    e.mi.dwExtraInfo = mark
                else:
                    e.ki.dwExtraInfo = mark
                    if e.ki.wVk:
                        ledger.sent(e.ki.wVk, not e.ki.dwFlags & KEYEVENTF_KEYUP, now)
            taken = user32.SendInput(len(events), (INPUT * len(events))(*events), C.sizeof(INPUT))
            why = error()
        if taken != len(events):
            # 5: another desktop has the screen (lock screen, a question of Windows). That a window is out of our reach is never told.
            raise Refused("locked" if why == 5 else "error", f"Windows took {taken} of {len(events)} events (error {why})")

    def seen(self) -> None:
        """Wait until the last of it is back at the watch. When it does not come, Windows has thrown it away, or the watch would
        not see the person either. In both cases nothing more may be done."""
        wanted, since = self._ledger.number, time.monotonic()
        while (self._ledger.back - wanted) % NUMBERS >= NUMBERS // 2:
            if (waited := time.monotonic() - since) > BACK:
                raise Refused("blind", "Windows has thrown away what we sent, or we do not see what comes in")
            time.sleep(0 if waited < 0.001 else LOOK)

    def character(self, ch: str) -> None:
        """Raw input does not show it. So an event that says nothing goes along behind it: when that one is back, Windows has dealt with
        the character as well, and it lies in the queue of the program."""
        self.send(*character(ch), mouse(0))
        self.seen()

    def nudge(self) -> None:
        """An event that says nothing. Whoever has sent the last input may bring a window forward."""
        self.send(mouse(0))

    def shortcut(self) -> tuple[int, int]:
        """Our own one: virtual key and MOD_ bits. (0, 0) when there is none."""
        said = self._ledger.shortcut
        return said & 0xFF, said >> 8


@cache
def sender() -> Sender:
    """The one of this process: that of our hands."""
    return Sender(ledger_of(os.getpid()))
