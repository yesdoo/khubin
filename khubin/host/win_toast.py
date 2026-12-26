"""A notification of Windows, for when there is no bar to say it with.

Windows only shows those of programs that it knows by an id. The shortcut of the installer has it; one entry in the person's own part of the
registry does as well, and Firefox does the same for copies that nobody has installed.
"""
from __future__ import annotations

import ctypes as C
import uuid
from contextlib import contextmanager
from typing import Any, Iterator
from xml.sax.saxutils import escape

from .win_api import FUNCTION, Api

E_CHANGED_MODE = 0x80010106                         # this thread has begun with COM in another way already, and that does as well
MB_ICONINFORMATION = 0x40

k = Api("""
combase   RoInitialize u i
combase   RoActivateInstance u hp
combase   RoGetActivationFactory u hpp
combase   WindowsCreateString u sup
combase   WindowsDeleteString u h
wtsapi32  WTSSendMessageW b hususuuupb
""")


def _good(hr: int, what: str) -> None:
    if hr & 0x80000000 and hr != E_CHANGED_MODE:
        raise OSError(f"{what}: 0x{hr:08X}")


def _iid(text: str) -> C.Array:
    return C.create_string_buffer(uuid.UUID(text).bytes_le, 16)


@contextmanager
def _text(s: str) -> Iterator[Any]:
    """An HSTRING."""
    h = C.c_void_p()
    _good(k.WindowsCreateString(s, len(s.encode("utf-16-le")) // 2, C.byref(h)), "a text")
    try:
        yield h
    finally:
        k.WindowsDeleteString(h)


def _call(thing: Any, place: int, *args: Any, gives: Any = None) -> Any:
    """The function at this place in the table of an object. gives: what it writes through its last argument."""
    out = [gives()] if gives else []
    table = C.cast(thing, C.POINTER(C.POINTER(C.c_void_p)))[0]
    f = FUNCTION(C.c_uint32, C.c_void_p, *[C.c_void_p] * (len(args) + len(out)))(table[place])
    _good(f(thing, *args, *(C.byref(o) for o in out)), f"function {place}")
    return out[0] if out else None


def _as(thing: Any, iid: str) -> Any:
    return _call(thing, 0, _iid(iid), gives=C.c_void_p)


def _factory(name: str, iid: str) -> Any:
    out = C.c_void_p()
    with _text(name) as n:
        _good(k.RoGetActivationFactory(n, _iid(iid), C.byref(out)), name)
    return out


def _known(id_: str, name: str, icon: str) -> None:
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{id_}") as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, name)
        winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, icon)


def toast(id_: str, name: str, text: str, icon: str) -> bool:
    """False when the person has switched notifications off. Raises OSError when it cannot be shown."""
    _known(id_, name, icon)
    _good(k.RoInitialize(1), "COM")
    document = C.c_void_p()
    with _text("Windows.Data.Xml.Dom.XmlDocument") as n:
        _good(k.RoActivateInstance(n, C.byref(document)), "XmlDocument")
    lines = "".join(f"<text>{escape(t)}</text>" for t in (name, text))
    with _text(f'<toast><visual><binding template="ToastGeneric">{lines}</binding></visual></toast>') as xml:
        _call(_as(document, "6cd0e74e-ee65-4489-9ebf-ca43e87ba637"), 6, xml)                            # IXmlDocumentIO.LoadXml
    make = _factory("Windows.UI.Notifications.ToastNotification", "04124b20-82c6-4229-b109-fd9ed4662b53")
    note = _call(make, 6, _as(document, "f7f3a506-1e87-42d6-bcfb-b8c809fa5494"), gives=C.c_void_p)      # CreateToastNotification(IXmlDocument)
    manager = _factory("Windows.UI.Notifications.ToastNotificationManager", "50ac103f-d235-4598-bbef-98fe4d1a3ad4")
    with _text(id_) as i:
        notifier = _call(manager, 7, i, gives=C.c_void_p)                                               # CreateToastNotifierWithId
    if _call(notifier, 8, gives=C.c_int32).value:                                                       # get_Setting: 0 is on
        return False
    _call(notifier, 6, note)                                                                            # Show
    return True


def box(name: str, text: str) -> bool:
    """An ordinary message on the screen. Windows itself shows it, so it stays when we have ended, and nobody waits for it."""
    answer, title, words = C.c_uint32(), name.encode("utf-16-le"), text.encode("utf-16-le")
    return bool(k.WTSSendMessageW(None, 0xFFFFFFFF, name, len(title), text, len(words), MB_ICONINFORMATION, 0, C.byref(answer), False))
