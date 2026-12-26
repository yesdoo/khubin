"""Notices the person: their mouse and keys among our own, Esc twice, their clicks.

An event tap that only listens. It gets a copy of everything that enters the session, real devices and remote desktops alike, and cannot
hold up or lose a single event, however busy Python is. (A tap that may change events makes every key of the person wait for us, and when
somebody takes our permission away while it is open, macOS lets no input through at all until we are gone.)

What carries the number of our process was us; everything else was the person: 0 is a real device, any other number a program such as
AnyDesk. While a program hides the keyboard ("secure event input": a password field, or Terminal when it is set so) no tap gets any key.
Mouse, wheel and modifiers come all the same, and that a key was pressed can perhaps still be read from the counter of the hardware.
"""
from __future__ import annotations

import math
import threading
import time
import traceback
from collections import deque
from typing import Any, Callable

import Quartz as Q

from ..stop import Stop
from . import carbon, quartz
from .keymap import ESCAPE
from .quartz import MOVES, PRESSES, UP, Echo

NUDGE = 6                       # points within NUDGE_TIME that do not count as taking the mouse
NUDGE_TIME = 0.4
TWICE = 1.0                     # seconds for Esc Esc
AFTER = 30.0                    # so long after a takeover we go on watching the mouse for the end of its movements
SAME = 1.0                      # a tool for the mouse (Mos, LinearMouse) takes our scrolling and sends it again under its own number
COUNT_HIDDEN_KEYS = False       # set this when experiment 7 has shown that the counter of the hardware goes on during secure input
REAL = Q.kCGEventFlagMaskShift | Q.kCGEventFlagMaskControl | Q.kCGEventFlagMaskAlternate | Q.kCGEventFlagMaskCommand
BUTTONS = (*PRESSES, *UP.values())
KEYS = (Q.kCGEventKeyDown, Q.kCGEventKeyUp, Q.kCGEventFlagsChanged)
WHEEL, KEY_DOWN = (Q.kCGEventScrollWheel,), (Q.kCGEventKeyDown,)
OFF = (Q.kCGEventTapDisabledByTimeout, Q.kCGEventTapDisabledByUserInput)
SETS = {"main": (*BUTTONS, *KEYS, Q.kCGEventScrollWheel), "moves": MOVES}       # two taps: the many movements wake us only while they matter


class Watcher(threading.Thread):
    def __init__(self, echo: Echo, stop: Stop, tell: Callable[..., None], ours_at: Callable[[float, float], bool], ours_have_keys: Callable[[], bool],
                 front: Callable[[], int] = lambda: 0):
        """ours_at: is one of our own windows at this place? ours_have_keys: does one of them get the keys? front: the window that gets them."""
        super().__init__(name="watch", daemon=True)
        self._echo, self._stop, self._tell = echo, stop, tell
        self._ours_at, self._ours_have_keys, self._front = ours_at, ours_have_keys, front
        self._taps: dict[str, tuple[Any, Any]] = {}
        self._loop: Any = None
        self._tried = -math.inf
        self.armed = False
        self._moves = True              # whether moving the mouse counts, or only clicks and keys
        self._after = 0.0               # when the last takeover was; 0: none since we were armed
        self._told = 0.0
        self.moved_at = 0.0             # when the person last moved the mouse
        self.modifier_at = -math.inf    # when they last pressed Cmd, Ctrl or the like
        self.clicks = False
        self.hotkey: tuple[int, int] | None = None      # key code, flags; macOS itself takes care of it, see hotkey.py
        self.typed: dict[int, int] = {}                 # window -> how many keys the person has pressed there
        self._way: deque[tuple[float, float]] = deque()
        self._at: quartz.Point | None = None
        self._escaped = 0.0
        self._counted: dict[tuple[int, ...], int] = {}  # see _second_eye
        self._at_work = threading.Event()               # set while we are armed
        self._leave = threading.Event()
        self.ready = threading.Event()

    # ---- what the driver asks of us, from other threads

    def arm(self, on: bool, moves: bool = True) -> None:
        if on and self._stop.ended_by_person:
            return                      # it has crossed their takeover on the way; the core will hear of that in a moment
        self._moves = moves
        self._way.clear()
        if on:
            self._after = 0.0
            self._counted = {kinds: quartz.hardware_count(*kinds) for kinds in self._blind_for()}
        self.armed = on
        (self._at_work.set if on else self._at_work.clear)()
        self._watch_moves()

    def alive(self) -> bool:
        """Would we notice the person? If not, nothing may be done."""
        tap = self._taps.get("main")
        return bool(tap and Q.CGEventTapIsEnabled(tap[0]))

    def hidden(self) -> bool:
        """The person's keys stay hidden from us at this moment."""
        return not COUNT_HIDDEN_KEYS and carbon.secure_input()

    def end(self) -> None:
        self._leave.set()

    # ---- the threads

    def run(self) -> None:
        self._loop = Q.CFRunLoopGetCurrent()
        self._look_after()
        self.ready.set()
        threading.Thread(target=self._second_eye, name="watch-hardware", daemon=True).start()
        while not self._leave.is_set():
            if Q.CFRunLoopRunInMode(Q.kCFRunLoopDefaultMode, 0.5, False) == Q.kCFRunLoopRunFinished:
                self._leave.wait(0.5)           # there is no tap: we may not listen (yet)
            self._look_after()
        self._close()

    def _look_after(self) -> None:
        """macOS switches taps off by itself, after the screen was unlocked or for no known reason, and does not always say so."""
        for name, (tap, _) in list(self._taps.items()):
            wanted = self._wanted(name)
            if bool(Q.CGEventTapIsEnabled(tap)) != wanted:
                Q.CGEventTapEnable(tap, wanted)
                if wanted and not Q.CGEventTapIsEnabled(tap):
                    self._close()
                    break
        if not self._taps and time.monotonic() - self._tried > 2.0:
            self._tried = time.monotonic()
            self._open()

    def _open(self) -> None:
        for name, kinds in SETS.items():
            tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap, Q.kCGEventTapOptionListenOnly, sum(1 << k for k in kinds), self._came, name)
            if tap is None:
                self._close()
                return
            source = Q.CFMachPortCreateRunLoopSource(None, tap, 0)
            Q.CFRunLoopAddSource(self._loop, source, Q.kCFRunLoopCommonModes)
            self._taps[name] = tap, source
        self._watch_moves()

    def _close(self) -> None:
        for tap, source in self._taps.values():
            Q.CGEventTapEnable(tap, False)
            Q.CFRunLoopRemoveSource(self._loop, source, Q.kCFRunLoopCommonModes)
            Q.CFMachPortInvalidate(tap)
        self._taps = {}

    def _wanted(self, name: str) -> bool:
        return name == "main" or self.armed or bool(self._after) and time.monotonic() - self._after < AFTER

    def _watch_moves(self) -> None:
        if tap := self._taps.get("moves"):
            Q.CGEventTapEnable(tap[0], self._wanted("moves"))

    def _blind_for(self) -> list[tuple[int, ...]]:
        """The kinds of events that the tap does not see at this moment."""
        if not self.alive():
            return [PRESSES, WHEEL, KEY_DOWN]
        return [KEY_DOWN] if COUNT_HIDDEN_KEYS and carbon.secure_input() else []

    def _second_eye(self) -> None:
        """When the tap cannot see them: what the counters of the hardware say. They know nothing of a remote desktop."""
        while not self._leave.is_set():
            if not self._at_work.wait(0.5):
                continue
            now = {kinds: quartz.hardware_count(*kinds) for kinds in self._blind_for()}
            before, self._counted = self._counted, now
            for kinds, n in now.items():
                if n > before.get(kinds, n):
                    kind = {PRESSES: "button", KEY_DOWN: "key"}.get(kinds, "scroll")
                    self._person(kind, None if kind == "key" else quartz.pointer())
            self._leave.wait(0.02)

    # ---- one event

    def _came(self, _proxy: Any, kind: int, event: Any, name: str) -> Any:
        """An exception that left this function would end the whole process."""
        try:
            if kind in OFF:
                if self._wanted(name) and name in self._taps:
                    Q.CGEventTapEnable(self._taps[name][0], True)
            else:
                self._take(kind, event)
        except Exception:
            traceback.print_exc()
        return event

    def _take(self, kind: int, event: Any) -> None:
        pid, now = Q.CGEventGetIntegerValueField(event, Q.kCGEventSourceUnixProcessID), time.monotonic()
        if pid == quartz.ME:
            if kind in BUTTONS:
                self._echo.seen("button")
            elif kind in KEYS:
                self._echo.seen("key")
            if kind in MOVES:
                p = Q.CGEventGetLocation(event)
                self._at = p.x, p.y
            return
        if pid and (kind in MOVES or kind == Q.kCGEventScrollWheel) and now - self._echo.at.get(kind, -math.inf) < SAME:
            return
        if kind in MOVES:
            self._moved(event, bool(pid), now)
        elif kind == Q.kCGEventScrollWheel:
            self._person("scroll", self._place(event))
        elif kind in PRESSES:
            x, y = self._place(event)
            if self.clicks and not self._ours_at(x, y):
                self._tell("person_click", x=x, y=y, button=Q.CGEventGetIntegerValueField(event, Q.kCGMouseEventButtonNumber) + 1)
            self._person("button", (x, y))
        elif kind == Q.kCGEventKeyDown:
            self._key(event, now)
        elif kind == Q.kCGEventFlagsChanged and Q.CGEventGetFlags(event) & REAL:
            self.modifier_at = now              # it does nothing yet: the beginning of a shortcut, perhaps of ours

    @staticmethod
    def _place(event: Any) -> quartz.Point:
        p = Q.CGEventGetLocation(event)
        return p.x, p.y

    def _moved(self, event: Any, program: bool, now: float) -> None:
        """A hand on the mouse, unless it is a tremor. A real mouse says how far it went, a remote desktop only where the pointer shall be."""
        place, before = self._place(event), self._at
        self._at = place
        if program:
            step = math.dist(place, before) if before else 0.0
        else:
            step = math.hypot(Q.CGEventGetIntegerValueField(event, Q.kCGMouseEventDeltaX), Q.CGEventGetIntegerValueField(event, Q.kCGMouseEventDeltaY))
        self.moved_at = now
        self._way.append((now, step))
        while self._way[0][0] < now - NUDGE_TIME:
            self._way.popleft()
        if sum(s for _, s in self._way) >= NUDGE:
            self._person("move", place)

    def _key(self, event: Any, now: float) -> None:
        code = Q.CGEventGetIntegerValueField(event, Q.kCGKeyboardEventKeycode)
        repeated = Q.CGEventGetIntegerValueField(event, Q.kCGKeyboardEventAutorepeat)
        flags = Q.CGEventGetFlags(event) & REAL
        if (code, flags) == self.hotkey:
            return
        if code == ESCAPE and not flags and not repeated:
            if now - self._escaped <= TWICE:
                self._escaped = 0.0
                self._stop.person()
                self._tell("esc2")
                return
            self._escaped = now
        else:
            self._escaped = 0.0
            if not self._ours_have_keys():
                window = self._front()
                self.typed[window] = self.typed.pop(window, 0) + 1
                if len(self.typed) > 100:
                    self.typed.pop(next(iter(self.typed)), None)        # the one that was used least lately
        self._person("key", None)

    def _person(self, kind: str, place: quartz.Point | None) -> None:
        if not self.armed and not self._after or self.armed and kind == "move" and not self._moves:
            return
        if self._ours_have_keys() if kind == "key" else place is not None and self._ours_at(*place):
            return
        now = time.monotonic()
        if self.armed:
            self._stop.person()                         # first of all: the hands of the AI stop here
            self.armed, self._after, self._told = False, now, now
            self._at_work.clear()
            self._tell("takeover", kind=kind)
        elif now - self._told >= 0.2 or kind != "move":
            self._told = now
            self._tell("person", kind=kind)
