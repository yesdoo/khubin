"""The shortcut that calls the bar, through RegisterEventHotKey.

macOS itself takes the keys away from the program in front, no permission is needed, and with Cmd or Ctrl in it the shortcut works even
while a password field hides the keyboard from everybody else. Main thread only, and the thread has to run NSApplication's event loop: so
on the Mac this belongs to the ui and not to the driver. The driver has to know the shortcut all the same (watch.py, keyboard.py).
"""
from __future__ import annotations

import ctypes as C
from typing import Callable

from . import carbon
from .keymap import MODIFIERS, NAMED, Layout, parse

DEFAULT = "ctrl+cmd+j"          # neither macOS 26 nor 27 has it, and hardly a program (Xcode: jump to definition)
SECOND = "ctrl+alt+cmd+j"       # to offer when that is taken
_CARBON = {"Super_L": carbon.CMD, "Shift_L": carbon.SHIFT, "Shift_R": carbon.SHIFT, "Alt_L": carbon.ALT, "ISO_Level3_Shift": carbon.ALT,
           "Control_L": carbon.CTRL, "Control_R": carbon.CTRL}


class HotKey:
    def __init__(self, pressed: Callable[[], None], layout: Layout):
        self._pressed, self._layout = pressed, layout
        self._ref: C.c_void_p | None = None
        self._id = 0
        self._handler = carbon.Handler(self._came)      # must live as long as it is installed
        hi = carbon.lib()
        spec = (carbon.EventTypeSpec * 1)(carbon.EventTypeSpec(carbon.four("keyb"), carbon.PRESSED))
        if wrong := hi.InstallEventHandler(hi.GetEventDispatcherTarget(), self._handler, 1, spec, None, None):
            raise OSError(f"InstallEventHandler: {wrong}")

    def _came(self, _call: int, event: int, _data: int) -> int:
        try:
            which = carbon.EventHotKeyID()
            carbon.lib().GetEventParameter(event, carbon.four("----"), carbon.four("hkid"), None, C.sizeof(which), None, C.byref(which))
            if which.id == self._id:
                self._pressed()
        except Exception as e:
            print(f"driver: shortcut: {e!r}")
        return carbon.NO_ERROR

    def set(self, text: str) -> tuple[str, tuple[int, int] | None]:
        """("", (key code, flags for the watcher)), or ("bad" | "taken", None): then the old shortcut stays."""
        try:
            combo, = parse(text)
        except ValueError:
            return "bad", None
        mods = 0
        for m in combo.mods:
            mods |= _CARBON.get(m, 0)
        code = NAMED.get(combo.key)
        if code is None and len(combo.key) == 1 and (stroke := self._layout.find(combo.key, combo.mods)):
            code = stroke.code
        if code is None or not mods & (carbon.CMD | carbon.CTRL):       # Option alone writes characters, and is refused during secure input
            return "bad", None
        if (code, mods) in system_shortcuts():
            return "taken", None
        hi, ref = carbon.lib(), C.c_void_p()
        old, self._id = self._ref, self._id + 1
        # Exclusive: if some program has this combination already, macOS says so instead of telling us both.
        wrong = hi.RegisterEventHotKey(code, mods, carbon.EventHotKeyID(carbon.four("Tndm"), self._id), hi.GetEventDispatcherTarget(), carbon.EXCLUSIVE, C.byref(ref))
        if wrong:
            self._id -= 1
            return "taken" if wrong == carbon.EXISTS else "bad", None
        if old:
            hi.UnregisterEventHotKey(old)
        self._ref = ref
        return "", (code, sum(MODIFIERS[m][1] for m in combo.mods))


def system_shortcuts() -> set[tuple[int, int]]:
    """What the keyboard settings of macOS have given away: (key code, Carbon's modifiers)."""
    import objc
    found = C.c_void_p()
    if carbon.lib().CopySymbolicHotKeys(C.byref(found)) or not found.value:
        return set()
    try:
        keys = objc.objc_object(c_void_p=found.value)
        return {(int(k.objectForKey_("kHISymbolicHotKeyCode")), int(k.objectForKey_("kHISymbolicHotKeyModifiers")))
                for k in keys if k.objectForKey_("kHISymbolicHotKeyEnabled")}
    finally:
        carbon.cf().CFRelease(found)
