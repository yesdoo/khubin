"""Which key is it? From the names that tandem/driver/keys.py gives, and from characters, to the key codes of the Mac.

A shortcut belongs to the key that types its letter: Cmd+A is another key on a French keyboard than on an American one. On a Thai one
no key types an "a" at all, but with Cmd held it does. So the layout is asked in that order, and the American places are the last resort,
as they are for macOS itself.
"""
from __future__ import annotations

import re
import threading
from typing import Callable, NamedTuple

import Quartz as Q

from .. import keys

FN, PAD, HELP = Q.kCGEventFlagMaskSecondaryFn, Q.kCGEventFlagMaskNumericPad, Q.kCGEventFlagMaskHelp

# name -> key code, its flag, the bit that says "the left one of the two"
MODIFIERS = {
    "Super_L": (0x37, Q.kCGEventFlagMaskCommand, 0x08), "Shift_L": (0x38, Q.kCGEventFlagMaskShift, 0x02), "Shift_R": (0x3C, Q.kCGEventFlagMaskShift, 0x04),
    "Alt_L": (0x3A, Q.kCGEventFlagMaskAlternate, 0x20), "ISO_Level3_Shift": (0x3D, Q.kCGEventFlagMaskAlternate, 0x40),
    "Control_L": (0x3B, Q.kCGEventFlagMaskControl, 0x01), "Control_R": (0x3E, Q.kCGEventFlagMaskControl, 0x2000),
}
MODIFIER_CODES = frozenset({0x36, 0x37, 0x38, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F})
ESCAPE, RETURN, TAB = 0x35, 0x24, 0x30

NAMED = {
    "Return": RETURN, "KP_Enter": 0x4C, "Escape": ESCAPE, "Tab": TAB, "space": 0x31, "BackSpace": 0x33, "Delete": 0x75, "Insert": 0x72, "Help": 0x72,
    "Up": 0x7E, "Down": 0x7D, "Left": 0x7B, "Right": 0x7C, "Home": 0x73, "End": 0x77, "Prior": 0x74, "Next": 0x79, "Caps_Lock": 0x39,
    "Num_Lock": 0x47, "Menu": 0x6E,
    **{f"F{n}": code for n, code in enumerate((0x7A, 0x78, 0x63, 0x76, 0x60, 0x61, 0x62, 0x64, 0x65, 0x6D, 0x67, 0x6F, 0x69, 0x6B, 0x71, 0x6A, 0x40,
                                               0x4F, 0x50, 0x5A), 1)},
    **{f"KP_{n}": code for n, code in enumerate((0x52, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5B, 0x5C))},
}
MEDIA = {"XF86AudioRaiseVolume": 0, "XF86AudioLowerVolume": 1, "XF86MonBrightnessUp": 2, "XF86MonBrightnessDown": 3, "XF86AudioMute": 7,
         "XF86AudioPlay": 16, "XF86AudioPause": 16, "XF86AudioNext": 17, "XF86AudioPrev": 18}
# What a real keyboard says together with these keys. Ctrl+Up opens Mission Control only with it, F11 shows the desktop only with it.
OWN = {**{NAMED[k]: FN | PAD for k in ("Up", "Down", "Left", "Right")}, **{NAMED[k]: FN for k in ("Home", "End", "Prior", "Next", "Delete")},
       **{NAMED[f"F{n}"]: FN for n in range(1, 21)}, NAMED["Help"]: FN | HELP, **{NAMED[f"KP_{n}"]: PAD for n in range(10)}, 0x4C: PAD}

_ROWS = (("`1234567890-=", (0x32, 0x12, 0x13, 0x14, 0x15, 0x17, 0x16, 0x1A, 0x1C, 0x19, 0x1D, 0x1B, 0x18)),
         ("qwertyuiop[]\\", (0x0C, 0x0D, 0x0E, 0x0F, 0x11, 0x10, 0x20, 0x22, 0x1F, 0x23, 0x21, 0x1E, 0x2A)),
         ("asdfghjkl;'", (0x00, 0x01, 0x02, 0x03, 0x05, 0x04, 0x26, 0x28, 0x25, 0x29, 0x27)),
         ("zxcvbnm,./", (0x06, 0x07, 0x08, 0x09, 0x0B, 0x2D, 0x2E, 0x2B, 0x2F, 0x2C)))
US = {ch: code for row, codes in _ROWS for ch, code in zip(row, codes, strict=True)}
US_SHIFTED = dict(zip('~!@#$%^&*()_+QWERTYUIOP{}|ASDFGHJKL:"ZXCVBNM<>?', (code for _, codes in _ROWS for code in codes), strict=True))
STATES = {"plain": 0x00, "command": 0x01, "shift": 0x02, "control": 0x10}       # as UCKeyTranslate wants them: cmdKey >> 8 and so on
TYPING = range(0x33)                                                            # the main block; the number pad is no place for shortcuts


class Stroke(NamedTuple):
    code: int
    shift: bool = False


class Layout:
    """What the keys type at the moment. `read` has to run on the main thread; the answer is kept until the person changes the keyboard."""

    def __init__(self, read: Callable[[], dict[str, dict[int, str]] | None]):
        self._read, self._lock, self._known = read, threading.Lock(), False
        self._codes: dict[str, dict[str, int]] = {}

    def forget(self) -> None:
        with self._lock:
            self._known = False

    def _state(self, name: str) -> dict[str, int]:
        with self._lock:
            if not self._known:
                try:
                    found = self._read() or {}
                except Exception as e:                  # the main thread is busy: the American places are right nearly everywhere
                    print(f"driver: cannot read the keyboard layout: {e!r}")
                    return {}
                self._codes = {state: {} for state in found}
                for state, typed in found.items():
                    for code, ch in typed.items():
                        if state != "control" or code not in (RETURN, TAB):     # they are ^M and ^I as well, but Ctrl+M is the M key
                            self._codes[state].setdefault(ch, code)
                self._known = True
            return self._codes.get(name, {})

    def find(self, ch: str, mods: tuple[str, ...] = ()) -> Stroke | None:
        """The key for this character, alone or in a shortcut. None: no key of this keyboard types it."""
        low = ch.lower()
        if "Super_L" in mods:
            tries = [("command", low), ("plain", low)]
        elif mods:                                      # with Ctrl held a letter becomes a control character: ^C is 0x03
            tries = [("control", chr(ord(low) & 0x1F)) if low.isascii() and low.isalpha() else ("plain", low), ("plain", low), ("command", low)]
        else:
            tries = [("plain", ch)]
        for state, wanted in tries:
            if (code := self._state(state).get(wanted)) is not None:
                return Stroke(code)
        if (code := self._state("shift").get(ch)) is not None:
            return Stroke(code, True)
        if not mods:
            return None
        if low in US:
            return Stroke(US[low])
        return Stroke(US_SHIFTED[ch], True) if ch in US_SHIFTED else None


def parse(text: str) -> list[keys.Combo]:
    """As on Linux, except that Cmd is a key of its own here and not another word for Ctrl."""
    return keys.parse(re.sub(r"\b(?:cmd|command|⌘)(?=\s*\+|\s*$|\s)", "super", text.strip(), flags=re.I) if len(text) > 1 else text)
