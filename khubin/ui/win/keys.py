"""The keyboard while the person chooses a new shortcut, and which ones are taken.

Windows and its Start menu react to many combinations before a window hears of them. While we listen, every key goes through us and starts
nothing. That is a "low-level hook": Windows calls us for each key, on this thread, and expects a quick answer.
"""
from __future__ import annotations

import traceback
from itertools import combinations
from typing import Callable

from ..panel import ORDER, written
from . import win32 as w
from .kit import Kit
from .panel import PanelHost

HELD = {0x11: "ctrl", 0xA2: "ctrl", 0xA3: "ctrl", 0x12: "alt", 0xA4: "alt", 0xA5: "alt", 0x10: "shift", 0xA0: "shift", 0xA1: "shift", 0x5B: "super", 0x5C: "super"}
NAMED = {0x20: "space", 0x0D: "enter", 0x09: "tab", 0x1B: "escape", 0x2D: "insert", 0x13: "pause", 0x24: "home", 0x23: "end", 0xC0: "`", 0xBD: "-",
         0xBB: "=", 0xDB: "[", 0xDD: "]", 0xBA: ";", 0xDE: "'", 0xBC: ",", 0xBE: ".", 0xBF: "/", 0xDC: "\\"}
MODIFIERS = {"alt": w.MOD_ALT, "ctrl": w.MOD_CONTROL, "shift": w.MOD_SHIFT, "super": w.MOD_WIN}
# What Windows hears in another way than the others, so that asking for it would seem to work.
ALWAYS = {"super+l", "super+tab", "super+space", "super+ctrl+shift+b", "ctrl+escape", "ctrl+shift+escape", "alt+tab", "alt+escape", "alt+f4", "alt+space"}


def key_name(code: int) -> str:
    """The key in our notation. On a Thai keyboard the J is still a J, because Windows numbers the letters by their place."""
    if 0x30 <= code <= 0x39 or 0x41 <= code <= 0x5A:
        return chr(code).lower()
    if 0x70 <= code <= 0x87:
        return f"f{code - 0x6F}"
    return NAMED.get(code, "")


def free(held: tuple[str, ...], code: int) -> bool:
    """Asked by taking it for a moment."""
    good = w.RegisterHotKey(None, 0x4B42, sum(MODIFIERS[m] for m in held), code)
    if good:
        w.UnregisterHotKey(None, 0x4B42)
    return bool(good)


class Keys:
    COMMAND, FREE, HOLD = "ctrl", "super", ("super", "ctrl", "alt", "shift")
    NAMES = {"super": "Win"}

    def __init__(self, kit: Kit, panel: PanelHost, heard: Callable[[str, bool], None]):
        self._heard = heard
        self._hook = 0
        self._down: set[int] = set()        # keys that went down while we listened. Only these may be kept back when they go up
        self._procedure = w.HOOKPROC(self._on_key)          # kept, because Windows only has its address

    def start(self) -> bool:
        self._down.clear()
        self._hook = self._hook or w.SetWindowsHookExW(w.WH_KEYBOARD_LL, self._procedure, w.GetModuleHandleW(None), 0) or 0
        return bool(self._hook)

    def stop(self) -> None:
        if self._hook:
            w.UnhookWindowsHookEx(self._hook)
            self._hook = 0

    def taken(self) -> set[str]:
        """Of Windows and of every other program. Some 1,000 questions, a few hundredths of a second."""
        out = set(ALWAYS)
        for code in range(0x08, 0xDF):
            if key := key_name(code):
                for n in range(1, len(ORDER)):
                    for held in combinations(ORDER, n):
                        if not free(held, code):
                            out.add(written(set(held), key))
        return out

    def _on_key(self, code: int, wide: int, long: int) -> int:
        if code == w.HC_ACTION and self._hook:
            key, down = w.KBDLLHOOKSTRUCT.from_address(long).vkCode, wide in (w.WM_KEYDOWN, w.WM_SYSKEYDOWN)
            if down or key in self._down:
                (self._down.add if down else self._down.discard)(key)
                try:
                    self._heard(HELD.get(key) or key_name(key), down)
                except Exception:           # an error that got out into Windows would end us
                    traceback.print_exc()
                return 1                    # nobody else hears of it
        return w.CallNextHookEx(None, code, wide, long)
