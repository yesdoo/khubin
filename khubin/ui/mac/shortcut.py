"""The shortcut that opens the bar, through RegisterEventHotKey of HIToolbox; what the keys are called; and which shortcuts are taken.

macOS itself takes the keys away from the program in front, and no permission is needed for that, so it works on the first day. Only a program with an
event loop of AppKit hears of it, on its main thread: hence here, and not in the driver. PyObjC does not wrap these functions, so they are called
through ctypes.
"""
from __future__ import annotations

import ctypes as C
from functools import lru_cache
from typing import Any, Callable, Iterable

from ..panel import written
from ..system import log

NO_ERROR, EXISTS, PRESSED, EXCLUSIVE = 0, -9878, 5, 1               # noErr, eventHotKeyExistsErr, kEventHotKeyPressed, kEventHotKeyExclusive
MODIFIERS = {"super": 0x0100, "shift": 0x0200, "alt": 0x0800, "ctrl": 0x1000}       # Carbon's own bits; not those of AppKit
# Keys by their place on the keyboard (kVK_ in HIToolbox/Events.h), as they are on an American one. What stands on them may be another letter.
PLACES = {0x00: "a", 0x01: "s", 0x02: "d", 0x03: "f", 0x04: "h", 0x05: "g", 0x06: "z", 0x07: "x", 0x08: "c", 0x09: "v", 0x0B: "b", 0x0C: "q", 0x0D: "w",
          0x0E: "e", 0x0F: "r", 0x10: "y", 0x11: "t", 0x12: "1", 0x13: "2", 0x14: "3", 0x15: "4", 0x16: "6", 0x17: "5", 0x18: "=", 0x19: "9", 0x1A: "7",
          0x1B: "-", 0x1C: "8", 0x1D: "0", 0x1E: "]", 0x1F: "o", 0x20: "u", 0x21: "[", 0x22: "i", 0x23: "p", 0x25: "l", 0x26: "j",
          0x27: "'", 0x28: "k", 0x29: ";", 0x2A: "\\", 0x2B: ",", 0x2C: "/", 0x2D: "n", 0x2E: "m", 0x2F: ".", 0x32: "`"}
NAMED = {0x24: "enter", 0x4C: "enter", 0x30: "tab", 0x31: "space", 0x35: "escape", 0x73: "home", 0x77: "end",
         0x7A: "f1", 0x78: "f2", 0x63: "f3", 0x76: "f4", 0x60: "f5", 0x61: "f6", 0x62: "f7", 0x64: "f8", 0x65: "f9", 0x6D: "f10", 0x67: "f11", 0x6F: "f12",
         0x69: "f13", 0x6B: "f14", 0x71: "f15", 0x6A: "f16", 0x40: "f17", 0x4F: "f18", 0x50: "f19"}
# What macOS keeps for itself without listing it: programs, force quit, lock the screen.
ALWAYS = {"super+tab", "super+shift+tab", "super+alt+escape", "super+ctrl+q"}


class EventTypeSpec(C.Structure):
    _fields_ = [("eventClass", C.c_uint32), ("eventKind", C.c_uint32)]


class HotKeyID(C.Structure):
    _fields_ = [("signature", C.c_uint32), ("id", C.c_uint32)]


Handler = C.CFUNCTYPE(C.c_int32, C.c_void_p, C.c_void_p, C.c_void_p)                # (call, event, data)


def four(text: str) -> int:
    """'keyb' the way C writes it."""
    return int.from_bytes(text.encode("ascii"), "big")


@lru_cache(maxsize=1)
def _toolbox() -> Any:
    lib, P = C.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon"), C.POINTER
    for name, result, *args in (
            ("GetEventDispatcherTarget", C.c_void_p),
            ("InstallEventHandler", C.c_int32, C.c_void_p, Handler, C.c_ulong, P(EventTypeSpec), C.c_void_p, P(C.c_void_p)),
            ("RegisterEventHotKey", C.c_int32, C.c_uint32, C.c_uint32, HotKeyID, C.c_void_p, C.c_uint32, P(C.c_void_p)),
            ("UnregisterEventHotKey", C.c_int32, C.c_void_p),
            ("GetEventParameter", C.c_int32, C.c_void_p, C.c_uint32, C.c_uint32, C.c_void_p, C.c_ulong, C.c_void_p, C.c_void_p),
            ("CopySymbolicHotKeys", C.c_int32, P(C.c_void_p)),
            ("TISCopyCurrentASCIICapableKeyboardLayoutInputSource", C.c_void_p),
            ("TISGetInputSourceProperty", C.c_void_p, C.c_void_p, C.c_void_p),
            ("LMGetKbdType", C.c_uint8),
            ("UCKeyTranslate", C.c_int32, C.c_void_p, C.c_uint16, C.c_uint16, C.c_uint32, C.c_uint32, C.c_uint32, P(C.c_uint32), C.c_ulong, P(C.c_ulong),
             P(C.c_uint16)),
            ("CFDataGetBytePtr", C.c_void_p, C.c_void_p),
            ("CFRelease", None, C.c_void_p)):
        f = getattr(lib, name)
        f.restype, f.argtypes = result, args
    return lib


# ---------------------------------------------------------------- what stands on the keys


def names(typed: dict[int, str]) -> dict[int, str]:
    """{number of a key: its name in the settings}. typed: what each key writes on the person's own Latin layout. On a French keyboard the first
    letter is an A and not a Q; on a Thai one the Latin letters that stand there too count, so the J is a J. A key that writes nothing the settings
    know keeps the name it has on an American keyboard, unless another key has that name."""
    known = set(PLACES.values())
    own = {code: letter for code in PLACES if (letter := typed.get(code, "").lower()) in known}
    return {**{code: name for code, name in PLACES.items() if code not in own and name not in own.values()}, **own, **NAMED}


def keys() -> dict[int, str]:
    """The same for the layout in use now."""
    lib = _toolbox()
    source = lib.TISCopyCurrentASCIICapableKeyboardLayoutInputSource()
    if not source:
        return names({})
    try:
        data = lib.TISGetInputSourceProperty(source, C.c_void_p.in_dll(lib, "kTISPropertyUnicodeKeyLayoutData"))
        if not data:
            return names({})
        layout, typed = lib.CFDataGetBytePtr(data), {}
        for code in PLACES:
            dead, length, text = C.c_uint32(0), C.c_ulong(0), (C.c_uint16 * 4)()
            if not lib.UCKeyTranslate(layout, code, 3, 0, lib.LMGetKbdType(), 1, C.byref(dead), 4, C.byref(length), text) and length.value == 1:
                typed[code] = chr(text[0])
        return names(typed)
    finally:
        lib.CFRelease(source)


def news() -> list[Any]:
    """What macOS tells everybody when the person changes the keyboard layout."""
    import objc
    return [objc.objc_object(c_void_p=C.c_void_p.in_dll(_toolbox(), name).value)
            for name in ("kTISNotifySelectedKeyboardInputSourceChanged", "kTISNotifyEnabledKeyboardInputSourcesChanged")]


def numbers(text: str, keys_: dict[int, str]) -> tuple[int, int] | None:
    """"ctrl+super+j" as (key, modifiers) of Carbon. None for what cannot be registered: Option alone writes characters."""
    *held, key = text.split("+")
    code = next((c for c, name in keys_.items() if name == key), None)
    if code is None or not {"super", "ctrl"} & set(held) or not set(held) <= set(MODIFIERS):
        return None
    return code, sum(MODIFIERS[m] for m in set(held))


# ---------------------------------------------------------------- what is taken


def _symbolic() -> set[tuple[int, int]]:
    """What the keyboard settings of macOS have given away: (key, modifiers)."""
    import objc
    found = C.c_void_p()
    if _toolbox().CopySymbolicHotKeys(C.byref(found)) or not found.value:
        return set()
    try:
        return {(int(k["kHISymbolicHotKeyCode"]), int(k["kHISymbolicHotKeyModifiers"]))
                for k in objc.objc_object(c_void_p=found.value) if k["kHISymbolicHotKeyEnabled"]}
    finally:
        _toolbox().CFRelease(found)


def spelled(pairs: Iterable[tuple[int, int]], keys_: dict[int, str]) -> set[str]:
    """The way the settings write them; without those that they have no name for."""
    out = set()
    for code, mods in pairs:
        held = {name for name, bit in MODIFIERS.items() if mods & bit}
        if code in keys_ and held:
            out.add(written(held, keys_[code]))
    return out


def taken() -> set[str]:
    return ALWAYS | spelled(_symbolic(), keys())


# ---------------------------------------------------------------- our own


class HotKey:
    def __init__(self) -> None:
        self._text = ""                     # what stands in the settings for the one that is ours
        self._pressed: Callable[[], None] = lambda: None
        self._ref: C.c_void_p | None = None
        self._id = 0
        self._now: tuple[int, int] | None = None                    # the one that is ours
        self._handler = Handler(self._came)                         # must live as long as it is installed
        lib, spec = _toolbox(), (EventTypeSpec * 1)(EventTypeSpec(four("keyb"), PRESSED))
        if wrong := lib.InstallEventHandler(lib.GetEventDispatcherTarget(), self._handler, 1, spec, None, None):
            log(f"no shortcut can be heard: {wrong}")

    def _came(self, _call: int, event: int, _data: int) -> int:
        try:
            which = HotKeyID()
            _toolbox().GetEventParameter(event, four("----"), four("hkid"), None, C.sizeof(which), None, C.byref(which))
            if which.id == self._id and self._ref:
                self._pressed()
        except Exception as e:
            log(f"the shortcut was pressed, and that went wrong: {e!r}")
        return NO_ERROR

    def set(self, text: str, pressed: Callable[[], None]) -> str:
        """"" when it is ours; else "bad" or "taken", and the one before stays."""
        self._pressed = pressed
        wish = numbers(text, keys())
        if wish is None:
            return "bad"
        if wish == self._now and self._ref:     # a second registration would be refused as "taken", by ourselves
            return ""
        if wish in _symbolic():
            return "taken"
        before = self._ref
        if wrong := self._register(wish):
            return "taken" if wrong == EXISTS else "bad"
        self._now, self._text = wish, text
        if before:
            _toolbox().UnregisterEventHotKey(before)
        return ""

    def other_layout(self) -> None:
        """Its letter may be on another key now. While it rests this comes too early: see `rest`."""
        if self._ref and (why := self.set(self._text, self._pressed)):
            log(f"shortcut {self._text} stays on the key of the layout before: {why}")

    def rest(self, on: bool) -> None:
        """While a new shortcut is chosen, the old one is a combination of keys like any other."""
        if on and self._ref:
            _toolbox().UnregisterEventHotKey(self._ref)
            self._ref = None
        elif not on and not self._ref and self._now:
            if wrong := self._register(self._now):
                log(f"the shortcut did not come back: {wrong}")
            self.other_layout()

    def _register(self, wish: tuple[int, int]) -> int:
        """Exclusive: if some program has this combination already, macOS says so instead of telling us both."""
        lib, ref = _toolbox(), C.c_void_p()
        wrong = lib.RegisterEventHotKey(*wish, HotKeyID(four("Khbn"), self._id + 1), lib.GetEventDispatcherTarget(), EXCLUSIVE, C.byref(ref))
        if not wrong:
            self._id, self._ref = self._id + 1, ref
        return wrong
