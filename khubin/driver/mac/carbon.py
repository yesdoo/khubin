"""The few functions of HIToolbox that PyObjC does not wrap, through ctypes.

Whatever deals with keyboard layouts or shortcuts must run on the main thread (mainloop.on_main): HIToolbox ends the process when it is
called from another one while AppKit is at work. Only `secure_input` may be asked from anywhere: it asks the window server. Apple's header
calls it "not thread safe" all the same, so our threads ask one after the other.
"""
from __future__ import annotations

import ctypes as C
import threading
from functools import lru_cache
from typing import Any

OSStatus = C.c_int32
NO_ERROR, INTERNAL, EXISTS = 0, -9868, -9878                    # noErr, eventInternalErr, eventHotKeyExistsErr
CMD, SHIFT, ALT, CTRL = 0x0100, 0x0200, 0x0800, 0x1000          # Carbon's own bits for the modifiers; not those of Quartz
PRESSED, RELEASED = 5, 6                                        # kEventHotKeyPressed, kEventHotKeyReleased
EXCLUSIVE = 1                                                   # kEventHotKeyExclusive


def four(text: str) -> int:
    """'keyb' the way C writes it."""
    return int.from_bytes(text.encode("ascii"), "big")


class EventTypeSpec(C.Structure):
    _fields_ = [("eventClass", C.c_uint32), ("eventKind", C.c_uint32)]


class EventHotKeyID(C.Structure):
    _fields_ = [("signature", C.c_uint32), ("id", C.c_uint32)]


Handler = C.CFUNCTYPE(OSStatus, C.c_void_p, C.c_void_p, C.c_void_p)      # (call ref, event, user data)


@lru_cache(maxsize=1)
def lib() -> Any:
    hi = C.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")

    def f(name: str, result: Any, *args: Any) -> None:
        function = getattr(hi, name)
        function.restype, function.argtypes = result, list(args)

    f("IsSecureEventInputEnabled", C.c_ubyte)
    f("GetEventDispatcherTarget", C.c_void_p)
    f("InstallEventHandler", OSStatus, C.c_void_p, Handler, C.c_ulong, C.POINTER(EventTypeSpec), C.c_void_p, C.POINTER(C.c_void_p))
    f("RegisterEventHotKey", OSStatus, C.c_uint32, C.c_uint32, EventHotKeyID, C.c_void_p, C.c_uint32, C.POINTER(C.c_void_p))
    f("UnregisterEventHotKey", OSStatus, C.c_void_p)
    f("GetEventKind", C.c_uint32, C.c_void_p)
    f("GetEventParameter", OSStatus, C.c_void_p, C.c_uint32, C.c_uint32, C.c_void_p, C.c_ulong, C.c_void_p, C.c_void_p)
    f("CopySymbolicHotKeys", OSStatus, C.POINTER(C.c_void_p))
    f("TISCopyCurrentKeyboardLayoutInputSource", C.c_void_p)
    f("TISCreateInputSourceList", C.c_void_p, C.c_void_p, C.c_ubyte)
    f("TISGetInputSourceProperty", C.c_void_p, C.c_void_p, C.c_void_p)
    f("LMGetKbdType", C.c_uint8)
    f("UCKeyTranslate", OSStatus, C.c_void_p, C.c_uint16, C.c_uint16, C.c_uint32, C.c_uint32, C.c_uint32, C.POINTER(C.c_uint32),
      C.c_ulong, C.POINTER(C.c_ulong), C.POINTER(C.c_uint16))
    return hi


@lru_cache(maxsize=1)
def cf() -> Any:
    lib_ = C.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    lib_.CFRelease.restype, lib_.CFRelease.argtypes = None, [C.c_void_p]
    lib_.CFArrayGetCount.restype, lib_.CFArrayGetCount.argtypes = C.c_long, [C.c_void_p]
    lib_.CFArrayGetValueAtIndex.restype, lib_.CFArrayGetValueAtIndex.argtypes = C.c_void_p, [C.c_void_p, C.c_long]
    lib_.CFDataGetBytePtr.restype, lib_.CFDataGetBytePtr.argtypes = C.c_void_p, [C.c_void_p]
    return lib_


def constant(name: str) -> Any:
    """One of HIToolbox's own strings."""
    import objc
    return objc.objc_object(c_void_p=C.c_void_p.in_dll(lib(), name).value)


_one_at_a_time = threading.Lock()


def secure_input() -> bool:
    """Has any program switched on secure event input? Then the person's keys are hidden from us: no tap gets them any more."""
    with _one_at_a_time:
        return bool(lib().IsSecureEventInputEnabled())


def layouts() -> list[str]:
    """The keyboards that the person can choose between, such as "Thai". Main thread only."""
    import objc
    hi, core = lib(), cf()
    if not (all_ := hi.TISCreateInputSourceList(None, False)):
        return []
    try:
        id_ = C.c_void_p.in_dll(hi, "kTISPropertyInputSourceID")
        ids = [hi.TISGetInputSourceProperty(core.CFArrayGetValueAtIndex(all_, i), id_) for i in range(core.CFArrayGetCount(all_))]
        names = [str(objc.objc_object(c_void_p=i)) for i in ids if i]
        return [n.rsplit(".", 1)[-1] for n in names if ".keylayout." in n or ".inputmethod." in n]
    finally:
        core.CFRelease(all_)


def translate_layout(states: dict[str, int], codes: range) -> dict[str, dict[int, str]] | None:
    """What each key types on the keyboard layout in use, for each of these states of the modifiers (Carbon's bits, shifted right by 8).
    None when the layout does not tell. Main thread only."""
    hi, core = lib(), cf()
    source = hi.TISCopyCurrentKeyboardLayoutInputSource()
    if not source:
        return None
    try:
        data = hi.TISGetInputSourceProperty(source, C.c_void_p.in_dll(hi, "kTISPropertyUnicodeKeyLayoutData"))
        if not data:
            return None
        layout, keyboard = core.CFDataGetBytePtr(data), hi.LMGetKbdType()
        out: dict[str, dict[int, str]] = {}
        for held, state in states.items():
            found = out[held] = {}
            for code in codes:
                dead, length, typed = C.c_uint32(0), C.c_ulong(0), (C.c_uint16 * 8)()
                wrong = hi.UCKeyTranslate(layout, code, 3, state, keyboard, 1, C.byref(dead), 8, C.byref(length), typed)     # 3: display, 1: no dead keys
                if not wrong and length.value:
                    found[code] = bytes(typed)[:length.value * 2].decode("utf-16-le", "ignore")
        return out
    finally:
        core.CFRelease(source)
