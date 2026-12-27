"""What counts as the person: a hand on the mouse but no tremor, a key, Esc twice, our own shortcut. And what follows from it.

A system hears all input, leaves out what we have sent ourselves, and tells the rest to the one `Person`, always on the same
thread (its Watch, see system.py):

    turned_to(window)                   another window has the keyboard now
    moved(way)                          the mouse has gone so many px
    button(number, x, y)                a button went down there: 1 left, 2 middle, 3 right, and whatever else a mouse has
    wheel()  touched()                  the wheel has turned; a finger on the screen
    key(code, pressed, kind, is_ours)   a key went down or up
    shortcut()                          our own shortcut, on a system that finds that out by itself
"""
from __future__ import annotations

import math
import os
import time
from collections import deque
from typing import TYPE_CHECKING, Callable

from .own import Own
from .stop import Stop

if TYPE_CHECKING:
    from .system import Screen

NUDGE = 6                       # css px within NUDGE_TIME that do not count as taking the mouse
NUDGE_TIME = 0.4
TWICE = 1.0                     # seconds for Esc Esc
LET_GO = 0.25                   # how long to wait for a modifier somebody still holds
BEGUN = 2.0                     # and for one that the person has just pressed: it begins a shortcut, and not everybody is quick


class Person:
    def __init__(self, screen: Screen, stop: Stop, own: Own, scale: float, tell: Callable[..., None]):
        """screen: a view of its own, for the thread on which all this is told."""
        self.screen, self._stop, self._own, self.scale, self._tell = screen, stop, own, scale, tell
        self.driver = os.getpid()       # the process whose Hand and Keyboard are ours, see Watch in system.py
        self.gaps = 0                   # how often nobody has listened for a while, so that nobody knows what was typed then
        self.armed, self._armed_at = False, 0.0
        self.at = math.inf              # when that happened which the system tells just now, if it is late to tell: see _did
        self.moved_at = 0.0             # when the person last moved the mouse
        self._moves = True              # whether moving the mouse counts, or only clicks and keys
        self.clicks = False
        self._after = False             # after a takeover: say from time to time that the hand is still there
        self._told = 0.0
        self._way: deque[tuple[float, float]] = deque()             # when, how far
        self._escaped = 0.0
        self.held: set[int] = set()     # the keys that are down
        self._alone: int | None = None  # the Super key, as long as nothing else has been pressed since
        self.modifier_at = -math.inf    # when the person last pressed Ctrl, Super or the like
        self.typed: dict[int, int] = {}                             # window -> how many keys the person has pressed there

    def arm(self, on: bool, moves: bool = True) -> None:
        """From another thread."""
        if on and self._stop.ended_by_person:
            return                      # it has crossed their takeover on the way; the core will hear of that in a moment
        self._moves = moves
        self._way.clear()
        if on:
            self._after = False
            if not self.armed:
                self._armed_at = time.monotonic()
        self.armed = on

    @property
    def own(self) -> Own:
        return self._own

    def keys_in(self, window: int) -> int:
        """How many keys the person has pressed there. Another number than before also when they may have."""
        return self.typed.get(window, 0) + self.gaps

    def keys(self) -> int:
        """The same for all windows together."""
        return sum(self.typed.values()) + self.gaps

    # ---- what the system tells

    def turned_to(self, window: int) -> None:
        if window and window not in self._own.windows:
            self._own.last_front = window

    def moved(self, way: float) -> None:
        """A hand on the mouse, unless it is a tremor."""
        self.moved_at = now = time.monotonic()
        self._way.append((now, way))
        while self._way[0][0] < now - NUDGE_TIME:
            self._way.popleft()
        if sum(s for _, s in self._way) >= NUDGE * self.scale:
            self._did("move")

    def button(self, number: int, x: int, y: int) -> None:
        self._alone = None
        if self.clicks and self.screen.top_at(x, y) not in self._own.windows:
            self._tell("person_click", x=x, y=y, button=number)
        if number == 2:
            self._has_typed(self.screen.client_at(x, y))            # the middle button pastes
        self._did("button")

    def wheel(self) -> None:
        self._did("scroll")

    def touched(self) -> None:
        self._did("button")

    def key(self, code: int, pressed: bool, kind: str = "", is_ours: Callable[[], bool] | None = None) -> None:
        """code: whatever tells one key from another. A key that is held may come again and again.
        kind: "escape"; "modifier" for Ctrl, Shift, Alt, and Cmd on a Mac; "super" for a modifier that opens something when it is
        pressed and let go by itself: the overview of GNOME, the Start menu; "" for everything else.
        is_ours: is this our shortcut, together with what is `held`? Not for a system that calls `shortcut`."""
        if not pressed:
            self.held.discard(code)
            if code == self._alone:                     # GNOME opens its overview now, which would get whatever we type
                self._alone = None
                self._did("key")
            return
        repeated = code in self.held
        self.held.add(code)
        if len(self.held) > 12:
            self.held = {code}                          # releases got lost, for instance over a remote desktop
        self._alone = code if kind == "super" else None
        if not repeated and is_ours and is_ours():
            self.shortcut()
            return
        now = time.monotonic()
        if kind == "escape":
            if not repeated and now - self._escaped <= TWICE:
                self._escaped = 0.0
                self._stop.person()
                self._tell("esc2")
                return
            self._escaped = self._escaped if repeated else now          # while it is held it comes again and again on some systems
        elif kind in ("modifier", "super"):
            self.modifier_at = self.modifier_at if repeated else now
            return                                      # it does nothing yet: the beginning of a shortcut, perhaps of ours
        else:
            self._escaped = 0.0
            self._has_typed(self.screen.active())
        self._did("key")

    def shortcut(self) -> None:
        self._alone = None
        self._tell("hotkey", name="open")

    # ---- what follows

    def _has_typed(self, window: int) -> None:
        """What stands on the command line of a terminal may be theirs, even if they wrote it before they asked for anything."""
        if window not in self._own.windows:
            self.count(window)

    def count(self, window: int) -> None:
        self.typed[window] = self.typed.pop(window, 0) + 1
        if len(self.typed) > 100:
            self.typed.pop(next(iter(self.typed)), None)            # the one that was used least lately

    def _did(self, kind: str) -> None:
        import sys
        if self.at < 1e300:
            print(f"TRY {kind} {(time.monotonic() - self.at) * 1000:.1f} ms late, armed {self.armed} {(time.monotonic() - self._armed_at) * 1000:.1f} ms ago, bar {self._in_our_bar(kind)}", file=sys.stderr, flush=True)
        if not self.armed and not self._after or self.armed and kind == "move" and not self._moves:
            return
        if self._in_our_bar(kind) or self.armed and self.at < self._armed_at:       # the Enter that has begun the request, heard only now
            return
        now = time.monotonic()
        if self.armed:
            self._stop.person()                         # first of all: the hands of the AI stop here
            self.armed, self._after, self._told = False, True, now
            self._tell("takeover", kind=kind)
        elif now - self._told >= 0.2 or kind != "move":
            self._told = now
            self._tell("person", kind=kind)

    def _in_our_bar(self, kind: str) -> bool:
        if not self._own.windows:
            return False
        if kind == "key":
            return self.screen.active() in self._own.windows
        p = self.screen.pointer()
        return self.screen.top_at(p.x, p.y) in self._own.windows or self._own.is_at(self.screen, p.x, p.y)


def wait_for_modifiers(held: Callable[[], bool], pressed_at: Callable[[], float], stop: Stop, generation: int) -> bool:
    """For a Keyboard: somebody holds Ctrl, Shift or the like. Give them a moment. False when it is still held after that: a remote
    desktop often leaves one hanging when its window loses the keyboard. Too early, and their Ctrl+C would write a "c" into our text.
    pressed_at: when they last pressed one."""
    since = time.monotonic()
    while time.monotonic() < max(since + LET_GO, pressed_at() + BEGUN):
        stop.wait(0.01, generation)
        if not held():
            return True
    return False
