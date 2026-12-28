"""Shortcuts of our own, through RegisterEventHotKey: macOS itself takes the keys away from the program in front, and no permission is needed.

Main thread only, and that has to fetch its events as a program does, see mainloop.become_an_app.
"""
from __future__ import annotations

import ctypes as C
import traceback
from typing import Callable

from ..keys import Combo
from . import carbon
from .keymap import MODIFIERS, NAMED, Layout
from .mainloop import become_an_app

CARBON = {"Super_L": carbon.CMD, "Shift_L": carbon.SHIFT, "Shift_R": carbon.SHIFT, "Alt_L": carbon.ALT, "ISO_Level3_Shift": carbon.ALT,
          "Control_L": carbon.CTRL, "Control_R": carbon.CTRL}


class HotKeys:
    """Several at a time. `came(True)` is called when one goes down, `came(False)` when it is let go."""

    def __init__(self) -> None:
        become_an_app()
        self._mine: dict[int, tuple[C.c_void_p, Callable[[bool], None]]] = {}
        self._last = 0
        self._handler = carbon.Handler(self._came)      # must live as long as it is installed
        hi = carbon.lib()
        spec = (carbon.EventTypeSpec * 2)(*(carbon.EventTypeSpec(carbon.four("keyb"), kind) for kind in (carbon.PRESSED, carbon.RELEASED)))
        if wrong := hi.InstallEventHandler(hi.GetEventDispatcherTarget(), self._handler, 2, spec, None, None):
            raise OSError(f"InstallEventHandler: {wrong}")

    def _came(self, _call: int, event: int, _data: int) -> int:
        try:
            which = carbon.EventHotKeyID()
            carbon.lib().GetEventParameter(event, carbon.four("----"), carbon.four("hkid"), None, C.sizeof(which), None, C.byref(which))
            if which.id in self._mine:
                self._mine[which.id][1](carbon.lib().GetEventKind(event) == carbon.PRESSED)
        except Exception as e:                          # one that left this function would end the process
            traceback.print_exception(e)
        return carbon.NO_ERROR

    def add(self, code: int, mods: int, came: Callable[[bool], None]) -> int:
        """Its number, 0 when another program has these keys already."""
        ref, number = C.c_void_p(), self._last + 1
        hi = carbon.lib()
        if hi.RegisterEventHotKey(code, mods, carbon.EventHotKeyID(carbon.four("Khub"), number), hi.GetEventDispatcherTarget(), carbon.EXCLUSIVE, C.byref(ref)):
            return 0
        self._last = number
        self._mine[number] = ref, came
        return number

    def remove(self, number: int) -> None:
        if number in self._mine:
            carbon.lib().UnregisterEventHotKey(self._mine.pop(number)[0])


def keys_of(combo: Combo, layout: Layout) -> tuple[int, int, int] | None:
    """The code of its key, the modifiers as Carbon has them and as Quartz has them. None when it cannot be a shortcut of ours."""
    mods = 0
    for m in combo.mods:
        mods |= CARBON[m]
    code = NAMED.get(combo.key)
    if code is None and len(combo.key) == 1 and (stroke := layout.find(combo.key, combo.mods)):
        code = stroke.code
    if code is None or not mods & (carbon.CMD | carbon.CTRL):           # with Option alone people write characters
        return None
    flags = 0
    for m in combo.mods:
        flags |= MODIFIERS[m][1]
    return code, mods, flags


def of_the_system() -> set[tuple[int, int]]:
    """What the keyboard settings of macOS have given away: (key code, Carbon's modifiers). Main thread only."""
    import objc
    found = C.c_void_p()
    if carbon.lib().CopySymbolicHotKeys(C.byref(found)) or not found.value:
        return set()
    try:
        return {(int(k.objectForKey_("kHISymbolicHotKeyCode")), int(k.objectForKey_("kHISymbolicHotKeyModifiers")))
                for k in objc.objc_object(c_void_p=found.value) if k.objectForKey_("kHISymbolicHotKeyEnabled")}
    finally:
        carbon.cf().CFRelease(found)
