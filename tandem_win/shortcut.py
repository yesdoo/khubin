"""Records a new shortcut: the next combination of keys that the person presses, in the notation of the settings.

Windows and its Start menu react to many combinations before a window hears of them. While we record, every key goes through us and
starts nothing. That is a "low-level hook": Windows calls us for each key, on this thread, and expects a quick answer.
"""
from __future__ import annotations

from typing import Callable

from . import win32 as w

HELD = {0x11: "ctrl", 0xA2: "ctrl", 0xA3: "ctrl", 0x12: "alt", 0xA4: "alt", 0xA5: "alt", 0x10: "shift", 0xA0: "shift", 0xA1: "shift",
        0x5B: "super", 0x5C: "super"}
ORDER = ("super", "ctrl", "alt", "shift")
NAMED = {0x20: "space", 0x0D: "enter", 0x09: "tab", 0x1B: "escape", 0x2D: "insert", 0x13: "pause", 0x24: "home", 0x23: "end", 0xC0: "`", 0xBD: "-",
         0xBB: "=", 0xDB: "[", 0xDD: "]", 0xBA: ";", 0xDE: "'", 0xBC: ",", 0xBE: ".", 0xBF: "/", 0xDC: "\\"}
MODIFIERS = {"alt": w.MOD_ALT, "ctrl": w.MOD_CONTROL, "shift": w.MOD_SHIFT, "super": w.MOD_WIN}
ESCAPE = 0x1B


def key_name(code: int) -> str:
    """The key in our notation. On a Thai keyboard the J is still a J, because Windows numbers the letters by their place."""
    if 0x30 <= code <= 0x39 or 0x41 <= code <= 0x5A:
        return chr(code).lower()
    if 0x70 <= code <= 0x87:
        return f"f{code - 0x6F}"
    return NAMED.get(code, "")


def problem_with(held: set[str], key: str) -> str:
    """Why this combination would be a bad idea (a key of the texts), or "" when it is fine. As in tandem/ui/shortcut.py."""
    function = len(key) > 1 and key[0] == "f" and key[1:].isdigit()
    if not key:
        return "hotkey_bad_key"
    if not held or (held == {"shift"} and not function):
        return "hotkey_alone"                       # it would swallow normal typing
    if held in ({"ctrl"}, {"ctrl", "shift"}) and len(key) == 1 and key.isalpha():
        return "hotkey_common"                      # copy, paste, save, new window: programs need these
    if held == {"alt"} and key in ("tab", "f4", "escape", "space"):
        return "hotkey_common"
    return ""


def taken(held: set[str], code: int) -> bool:
    """Does another program or Windows itself hold this combination? Asked by taking it for a moment."""
    if w.RegisterHotKey(None, 0x7A4D, sum(MODIFIERS[m] for m in held), code):
        w.UnregisterHotKey(None, 0x7A4D)
        return False
    return True


class Recorder:
    """tell(held, done, problem): what is pressed so far; `done` is the finished shortcut, `problem` why there is none.
    Everything empty means that the recording ended without a result."""

    def __init__(self, tell: Callable[[list[str], str, str], None], later: Callable[..., None], own: str = ""):
        self._tell, self._later = tell, later
        self.own = own                              # the shortcut that is ours already: the driver holds it
        self._held: set[str] = set()
        self._down: set[int] = set()                # keys that went down while we listened. Only these may be kept back when they go up
        self._hook = 0
        self._procedure = w.HOOKPROC(self._on_key)

    @property
    def on(self) -> bool:
        return bool(self._hook)

    def start(self) -> bool:
        self._held, self._down = set(), set()
        self._hook = self._hook or w.SetWindowsHookExW(w.WH_KEYBOARD_LL, self._procedure, w.GetModuleHandleW(None), 0) or 0
        return self.on

    def stop(self) -> None:
        if self._hook:
            w.UnhookWindowsHookEx(self._hook)
            self._hook = 0

    def _on_key(self, code: int, wide: int, long: int) -> int:
        if code == w.HC_ACTION and self._hook:
            key, down = w.KBDLLHOOKSTRUCT.from_address(long).vkCode, wide in (w.WM_KEYDOWN, w.WM_SYSKEYDOWN)
            if down or key in self._down:
                (self._down.add if down else self._down.discard)(key)
                self._later(self._take, key, down)      # Windows waits for our answer, so the work comes after it
                return 1                                # nobody else hears of it
        return w.CallNextHookEx(None, code, wide, long)

    def _take(self, code: int, down: bool) -> None:
        if not self.on:
            return
        if code in HELD:
            (self._held.add if down else self._held.discard)(HELD[code])
            if down:
                self._tell(self._sorted(), "", "")
            return
        if not down:
            return
        if code == ESCAPE and not self._held:
            self.stop()
            return self._tell([], "", "")
        key = key_name(code)
        combination = "+".join([*self._sorted(), key])
        if why := problem_with(self._held, key) or ("hotkey_in_use" if combination != self.own and taken(self._held, code) else ""):
            return self._tell(self._sorted() + ([key] if key else []), "", why)
        self.stop()
        self._tell([], combination, "")

    def _sorted(self) -> list[str]:
        return [m for m in ORDER if m in self._held]
