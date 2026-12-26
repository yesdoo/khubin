"""Hears the mouse and the keys of the person among our own.

XInput2 raw events come to us whatever else goes on, even while a menu has grabbed the mouse, and taking note of them
takes nothing away from anybody. What we sent ourselves is on the ledger; everything else was the person.
"""
from __future__ import annotations

import ctypes as C
import math
import select
import threading
import traceback
from typing import Callable

from ..keys import Combo
from ..own import Own
from ..person import Person
from . import x11
from .keymap import Keymap
from .ledger import ledger
from .windows import active
from .x11 import INT, XI, X, Display, RawEvent, XEvent, XIEventMask, XkbState, event_mask

SMALL = 60                      # screen px; see _moved
REAL = x11.SHIFT | x11.CONTROL | x11.MOD1 | x11.MOD4          # without Caps Lock and Num Lock
MODS = {"Control_L": x11.CONTROL, "Shift_L": x11.SHIFT, "Alt_L": x11.MOD1, "Super_L": x11.MOD4}


class Watch(threading.Thread):
    """See Watch in driver/system.py."""

    def __init__(self, person: Person, own: Own, layout_changed: Callable[[], None]):
        super().__init__(name="watch", daemon=True)
        self._person, self._layout_changed = person, layout_changed
        self._d = person.screen.d       # for our events too: this is the thread that it belongs to
        self._xi, self._xkb = self._d.extension("XInputExtension"), -1          # numbers by which their events are known
        self._keymap = Keymap(self._d)
        self._at: tuple[int, int] | None = None
        self._hotkey: tuple[frozenset[int], int] | None = None      # key codes, modifiers
        self._grabbed = 0
        self._regrab = False
        self._leave = False

    # ---- what the driver asks of us, from other threads

    def set_hotkey(self, combo: Combo) -> str:
        """Returns "" or what is wrong: bad, taken."""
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

    def sees(self) -> bool:
        return self.is_alive()

    def rest(self, on: bool) -> None:
        """Nobody is bothered by our listening."""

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
        self._person.turned_to(window)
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
                if ledger.is_ours(("move", x, y)):
                    self._at = (x, y)
                else:
                    self._moved(x, y)
            elif values:
                self._person.wheel()                    # one that reports fractions of a notch
        elif kind in (x11.XI_RAW_BUTTON_PRESS, x11.XI_RAW_BUTTON_RELEASE):
            if e.flags & x11.XI_POINTER_EMULATED:
                return                                  # the same turn of the wheel, reported a second time
            pressed = kind == x11.XI_RAW_BUTTON_PRESS
            if ledger.is_ours(("button", e.detail, pressed)) or not pressed:
                return
            if 4 <= e.detail <= 7:
                self._person.wheel()
                return
            self._person.button(e.detail, *self._d.pointer())
        elif kind in (x11.XI_RAW_KEY_PRESS, x11.XI_RAW_KEY_RELEASE):
            pressed = kind == x11.XI_RAW_KEY_PRESS
            if ledger.is_ours(("key", e.detail, pressed)):
                return
            self._key(e.detail, pressed)
        elif kind == x11.XI_RAW_TOUCH_BEGIN:
            self._person.touched()

    def _moved(self, x: int, y: int) -> None:
        """How far has it gone?

        A real mouse reports how far it went, a remote desktop where the pointer shall be. Both come as two numbers;
        small ones are taken for a way, which is right except in the very corner of the screen, where it does no harm.
        """
        if abs(x) < SMALL and abs(y) < SMALL:
            step = math.hypot(x, y)
            if self._at:
                self._at = (self._at[0] + x, self._at[1] + y)
        else:
            before, self._at = self._at or Display.pointer(self._d)[:2], (x, y)
            step = math.hypot(x - before[0], y - before[1])
        self._person.moved(step)

    def _key(self, code: int, pressed: bool) -> None:
        escape, modifier = self._keymap.shortcut("Escape"), self._keymap.modifier.get(code, 0)
        kind = "escape" if escape and code == escape.code else "super" if modifier & x11.MOD4 else "modifier" if modifier else ""
        self._person.key(code, pressed, kind, lambda: bool(self._hotkey) and code in self._hotkey[0] and self._mods() == self._hotkey[1])

    def _mods(self) -> int:
        """Which of them are held. The keys that we have seen go down tell it best: until we get here, the server may be
        several keys further on. It knows of those that were down before we began."""
        held = 0
        for code in self._person.held:
            held |= self._keymap.modifier.get(code, 0)
        if not held & REAL:
            s = XkbState()
            X.XkbGetState(self._d.p, x11.XKB_CORE_KEYBOARD, C.byref(s))
            held = s.mods
        return held & REAL
