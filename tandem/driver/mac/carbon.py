"""The few functions of HIToolbox that PyObjC does not wrap, through ctypes.

Whatever deals with keyboard layouts or shortcuts must run on the main thread (mainloop.on_main): HIToolbox ends the process when it is
called from another one while AppKit is at work. Only `secure_input` may be asked from anywhere.
"""
from __future__ import annotations

import ctypes as C
from functools import lru_cache
from typing import Any

OSStatus = C.c_int32
NO_ERROR, INTERNAL, EXISTS = 0, -9868, -9878                    # noErr, eventInternalErr, eventHotKeyExistsErr
CMD, SHIFT, ALT, CTRL = 0x0100, 0x0200, 0x0800, 0x1000          # Carbon's own bits for the modifiers; not those of Quartz
PRESSED = 5                                                     # kEventHotKeyPressed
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
    f("EnableSecureEventInput", OSStatus)                       # only the probe uses these two
    f("DisableSecureEventInput", OSStatus)
    f("GetEventDispatcherTarget", C.c_void_p)
    f("InstallEventHandler", OSStatus, C.c_void_p, Handler, C.c_ulong, C.POINTER(EventTypeSpec), C.c_void_p, C.POINTER(C.c_void_p))
    f("RegisterEventHotKey", OSStatus, C.c_uint32, C.c_uint32, EventHotKeyID, C.c_void_p, C.c_uint32, C.POINTER(C.c_void_p))
    f("UnregisterEventHotKey", OSStatus, C.c_void_p)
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
    lib_.CFRetain.restype, lib_.CFRetain.argtypes = C.c_void_p, [C.c_void_p]
    lib_.CFArrayGetCount.restype, lib_.CFArrayGetCount.argtypes = C.c_long, [C.c_void_p]
    lib_.CFArrayGetValueAtIndex.restype, lib_.CFArrayGetValueAtIndex.argtypes = C.c_void_p, [C.c_void_p, C.c_long]
    lib_.CFDataGetBytePtr.restype, lib_.CFDataGetBytePtr.argtypes = C.c_void_p, [C.c_void_p]
    lib_.CFStringCreateWithCString.restype, lib_.CFStringCreateWithCString.argtypes = C.c_void_p, [C.c_void_p, C.c_char_p, C.c_uint32]
    return lib_


def constant(name: str) -> Any:
    """One of HIToolbox's own strings."""
    import objc
    return objc.objc_object(c_void_p=C.c_void_p.in_dll(lib(), name).value)


def secure_input() -> bool:
    """Has any program switched on secure event input? Then the person's keys are hidden from us: no tap gets them any more."""
    return bool(lib().IsSecureEventInputEnabled())


def _installed(name: str) -> int | None:
    """The layout with this identifier, to be released by the caller."""
    import objc
    hi = lib()
    all_ = hi.TISCreateInputSourceList(None, True)
    if not all_:
        return None
    try:
        for i in range(cf().CFArrayGetCount(all_)):
            source = cf().CFArrayGetValueAtIndex(all_, i)
            found = hi.TISGetInputSourceProperty(source, C.c_void_p.in_dll(hi, "kTISPropertyInputSourceID"))
            if found and str(objc.objc_object(c_void_p=found)) == name:
                return cf().CFRetain(source)
        return None
    finally:
        cf().CFRelease(all_)


def translate_layout(states: dict[str, int], codes: range, name: str = "") -> dict[str, dict[int, str]] | None:
    """What each key types on the keyboard layout in use, for each of these states of the modifiers (Carbon's bits, shifted right by 8).
    None when the layout does not tell. `name`: ask another one that is installed, such as com.apple.keylayout.Thai. Main thread only."""
    hi, core = lib(), cf()
    source = _installed(name) if name else hi.TISCopyCurrentKeyboardLayoutInputSource()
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
