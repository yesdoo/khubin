"""Notices the person: their mouse and keys among our own, Esc twice, the shortcut, their clicks.

XInput2 raw events come to us whatever else goes on, even while a menu has grabbed the mouse, and taking note of them
takes nothing away from anybody. What we sent ourselves is on the ledger; everything else was the person.
"""
from __future__ import annotations

import ctypes as C
import math
import select
import threading
import time
import traceback
from collections import deque
from typing import Callable

from . import keys, x11
from .keymap import Keymap
from .ledger import Ledger
from .stop import Stop
from .windows import Own, active, client_in, top_at
from .x11 import INT, XI, X, Display, RawEvent, XEvent, XIEventMask, XkbState, event_mask

NUDGE = 6                       # css px within NUDGE_TIME that do not count as taking the mouse
NUDGE_TIME = 0.4
SMALL = 60                      # screen px; see _moved
TWICE = 1.0                     # seconds for Esc Esc
REAL = x11.SHIFT | x11.CONTROL | x11.MOD1 | x11.MOD4          # without Caps Lock and Num Lock
MODS = {"Control_L": x11.CONTROL, "Shift_L": x11.SHIFT, "Alt_L": x11.MOD1, "Super_L": x11.MOD4}


class Watcher(threading.Thread):
    def __init__(self, ledger: Ledger, stop: Stop, own: Own, scale: float, tell: Callable[..., None], layout_changed: Callable[[], None]):
        super().__init__(name="watch", daemon=True)
        self._ledger, self._stop, self._own, self.scale, self._tell = ledger, stop, own, scale, tell
        self._layout_changed = layout_changed
        self._d = Display()
        self._xi, self._xkb = self._d.extension("XInputExtension"), -1          # numbers by which their events are known
        self._keymap = Keymap(self._d)
        self.armed = False
        self.moved_at = 0.0             # when the person last moved the mouse
        self._moves = True             # whether moving the mouse counts, or only clicks and keys
        self.clicks = False
        self._after = False             # after a takeover: say from time to time that the hand is still there
        self._told = 0.0
        self._way: deque[tuple[float, float]] = deque()             # when, how far
        self._at: tuple[int, int] | None = None
        self._escaped = 0.0
        self._held: set[int] = set()
        self._alone = 0                 # the Super key, as long as nothing else has been pressed since
        self.modifier_at = -math.inf    # when the person last pressed Ctrl, Super or the like
        self._hotkey: tuple[frozenset[int], int] | None = None      # key codes, modifiers
        self._grabbed = 0
        self._regrab = False
        self._leave = False
        self.typed: dict[int, int] = {}                             # window -> how many keys the person has pressed there

    # ---- what the driver asks of us, from other threads

    def arm(self, on: bool, moves: bool = True) -> None:
        if on and self._stop.ended_by_person:
            return                      # it has crossed their takeover on the way; the core will hear of that in a moment
        self._moves = moves
        self._way.clear()
        if on:
            self._after = False
        self.armed = on

    def set_hotkey(self, text: str) -> str:
        """Returns "" or what is wrong: bad, taken."""
        try:
            combo, = keys.parse(text)
        except ValueError:
            return "bad"
        stroke = self._keymap.shortcut(combo.key)
        mods = 0
        for m in combo.mods:
            mods |= MODS.get(m, 0)
        if stroke is None or not mods:
            return "bad"
        d = Display()                   # a connection of its own: ours is busy in the other thread
        try:
            with d.trap() as errors:
                X.XGrabKey(d.p, stroke.code, mods, d.root, 0, 1, 1)
        finally:
            d.close()                   # which lets go of the grab
        if any(e.code == x11.BAD_ACCESS for e in errors) or self._gnome_has(stroke.code, mods):
            return "taken"
        self._hotkey = (frozenset({stroke.code}), mods)
        self._regrab = True
        return ""

    def _gnome_has(self, code: int, mods: int) -> bool:
        """GNOME takes its own shortcuts, like Super+A, in a newer way that an old fashioned grab does not run into."""
        d = Display()
        try:
            want, nothing = (x11.XIGrabModifiers * 1)(x11.XIGrabModifiers(mods, 0)), event_mask()
            return bool(XI.XIGrabKeycode(d.p, x11.XI_ALL_MASTERS, code, d.root, 1, 1, 0, C.byref(XIEventMask(x11.XI_ALL_MASTERS, len(nothing), nothing)), 1, want))
        finally:
            d.close()

    def end(self) -> None:
        self._leave = True

    # ---- the thread

    def run(self) -> None:
        d = self._d
        major, minor = INT(2), INT(2)
        XI.XIQueryVersion(d.p, C.byref(major), C.byref(minor))
        bits = event_mask(x11.XI_RAW_KEY_PRESS, x11.XI_RAW_KEY_RELEASE, x11.XI_RAW_BUTTON_PRESS, x11.XI_RAW_BUTTON_RELEASE,
                          x11.XI_RAW_MOTION, x11.XI_RAW_TOUCH_BEGIN)
        mask = XIEventMask(x11.XI_ALL_MASTERS, len(bits), bits)
        XI.XISelectEvents(d.p, d.root, C.byref(mask), 1)
        X.XSelectInput(d.p, d.root, x11.PROPERTY_CHANGE)
        xkb = INT()
        X.XkbQueryExtension(d.p, None, C.byref(xkb), None, None, None)
        self._xkb = xkb.value
        X.XkbSelectEvents(d.p, x11.XKB_CORE_KEYBOARD, 1 << x11.XKB_NEW_KEYBOARD, 1 << x11.XKB_NEW_KEYBOARD)
        d.sync()
        event = XEvent()
        self._front(active(d))
        while not self._leave:
            if self._regrab:
                self._regrab = False
                self._grab_on(self._grabbed or active(d), again=True)
            if not X.XPending(d.p):
                select.select([d.fd], [], [], 0.2)
                continue
            X.XNextEvent(d.p, C.byref(event))
            try:
                self._take(event)
            except Exception:                           # without this thread nobody can take over or press Esc: it must go on
                traceback.print_exc()
            d.log_errors()
        d.close()

    def _take(self, event: XEvent) -> None:
        d, kind = self._d, event.type
        if kind == x11.GENERIC_EVENT and event.cookie.extension == self._xi:
            if X.XGetEventData(d.p, C.byref(event.cookie)):
                try:
                    self._raw(event.cookie.evtype, C.cast(event.cookie.data, C.POINTER(RawEvent)).contents)
                finally:
                    X.XFreeEventData(d.p, C.byref(event.cookie))
        elif kind == x11.PROPERTY_NOTIFY and event.property.atom == d.atom("_NET_ACTIVE_WINDOW"):
            self._front(active(d))
        elif kind == self._xkb and event.xkb.xkb_type == x11.XKB_NEW_KEYBOARD:
            self._keymap = Keymap(d)
            self._layout_changed()

    def _front(self, window: int) -> None:
        if window and window not in self._own.windows:
            self._own.last_front = window
        self._grab_on(window)

    def _grab_on(self, window: int, again: bool = False) -> None:
        """Take the shortcut away from the program in front, so that it does not type a letter there. GNOME keeps
        combinations with the Super key from reaching a grab on the root window, but not one on the window itself."""
        if window == self._grabbed and not again:
            return
        d = self._d
        with d.trap():                                  # either window may have closed
            if self._grabbed:
                X.XUngrabKey(d.p, 0, 1 << 15, self._grabbed)
            if window and self._hotkey:
                for code in self._hotkey[0]:
                    for locks in (0, x11.LOCK, x11.MOD2, x11.LOCK | x11.MOD2):
                        X.XGrabKey(d.p, code, self._hotkey[1] | locks, window, 0, 1, 1)
        self._grabbed = window

    # ---- one event

    def _raw(self, kind: int, e: RawEvent) -> None:
        if kind == x11.XI_RAW_MOTION:
            values = {}
            j = 0
            for i in range(e.valuators.mask_len * 8):
                if e.valuators.mask[i >> 3] & (1 << (i & 7)):
                    values[i] = e.raw_values[j]
                    j += 1
            if 0 in values or 1 in values:
                x, y = round(values.get(0, 0)), round(values.get(1, 0))
                if self._ledger.is_ours(("move", x, y)):
                    self._at = (x, y)
                else:
                    self._moved(x, y)
            elif values:
                self._person("scroll")                  # a wheel that reports fractions of a notch
        elif kind in (x11.XI_RAW_BUTTON_PRESS, x11.XI_RAW_BUTTON_RELEASE):
            if e.flags & x11.XI_POINTER_EMULATED:
                return                                  # the same turn of the wheel, reported a second time
            pressed = kind == x11.XI_RAW_BUTTON_PRESS
            if self._ledger.is_ours(("button", e.detail, pressed)) or not pressed:
                return
            if 4 <= e.detail <= 7:
                self._person("scroll")
                return
            self._alone = 0
            p = self._d.pointer()
            if self.clicks and top_at(self._d, p.x, p.y) not in self._own.windows:
                self._tell("person_click", x=p.x, y=p.y, button=e.detail)
            if e.detail == 2:
                self._has_typed(client_in(self._d, top_at(self._d, p.x, p.y), p.x, p.y))        # the middle button pastes
            self._person("button")
        elif kind in (x11.XI_RAW_KEY_PRESS, x11.XI_RAW_KEY_RELEASE):
            pressed = kind == x11.XI_RAW_KEY_PRESS
            if self._ledger.is_ours(("key", e.detail, pressed)):
                return
            self._key(e.detail, pressed)
        elif kind == x11.XI_RAW_TOUCH_BEGIN:
            self._person("button")

    def _moved(self, x: int, y: int) -> None:
        """A hand on the mouse, unless it is a tremor.

        A real mouse reports how far it went, a remote desktop where the pointer shall be. Both come as two numbers;
        small ones are taken for a way, which is right except in the very corner of the screen, where it does no harm.
        """
        if abs(x) < SMALL and abs(y) < SMALL:
            step = math.hypot(x, y)
            if self._at:
                self._at = (self._at[0] + x, self._at[1] + y)
        else:
            before, self._at = self._at or self._d.pointer()[:2], (x, y)
            step = math.hypot(x - before[0], y - before[1])
        self.moved_at = now = time.monotonic()
        self._way.append((now, step))
        while self._way[0][0] < now - NUDGE_TIME:
            self._way.popleft()
        if sum(s for _, s in self._way) >= NUDGE * self.scale:
            self._person("move")

    def _key(self, code: int, pressed: bool) -> None:
        if not pressed:
            self._held.discard(code)
            if code == self._alone:                     # GNOME opens its overview now, which would get whatever we type
                self._alone = 0
                self._person("key")
            return
        repeated = code in self._held
        self._held.add(code)
        if len(self._held) > 12:
            self._held = {code}                         # releases got lost, for instance over a remote desktop
        modifier = self._keymap.modifier.get(code, 0)
        self._alone = code if modifier & x11.MOD4 else 0
        if self._hotkey and code in self._hotkey[0] and not repeated and self._mods() == self._hotkey[1]:
            self._tell("hotkey", name="open")
            return
        escape = self._keymap.shortcut("Escape")
        now = time.monotonic()
        if escape and code == escape.code and not repeated:
            if now - self._escaped <= TWICE:
                self._escaped = 0.0
                self._stop.person()
                self._tell("esc2")
                return
            self._escaped = now
        elif modifier:
            self.modifier_at = self.modifier_at if repeated else now
            return                                      # it does nothing yet: the beginning of a shortcut, perhaps of ours
        else:
            self._escaped = 0.0
            self._has_typed(active(self._d))
        self._person("key")

    def _has_typed(self, window: int) -> None:
        """What stands on the command line of a terminal may be theirs, even if they wrote it before they asked for anything."""
        if window not in self._own.windows:
            self.typed[window] = self.typed.pop(window, 0) + 1
            if len(self.typed) > 100:
                self.typed.pop(next(iter(self.typed)), None)        # the one that was used least lately

    def _mods(self) -> int:
        """Which of them are held. The keys that we have seen go down tell it best: until we get here, the server may be
        several keys further on. It knows of those that were down before we began."""
        held = 0
        for code in self._held:
            held |= self._keymap.modifier.get(code, 0)
        if not held & REAL:
            s = XkbState()
            X.XkbGetState(self._d.p, x11.XKB_CORE_KEYBOARD, C.byref(s))
            held = s.mods
        return held & REAL

    def _person(self, kind: str) -> None:
        if not self.armed and not self._after or self.armed and kind == "move" and not self._moves:
            return
        if self._in_our_bar(kind):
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
            return active(self._d) in self._own.windows
        p = self._d.pointer()
        return top_at(self._d, p.x, p.y) in self._own.windows or self._own.is_at(self._d, p.x, p.y)
