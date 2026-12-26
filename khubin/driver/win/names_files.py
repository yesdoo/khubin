"""What a file in the Explorer or on the desktop is really called. Windows hides the end of a name that it knows, so "invoice.pdf" may be
invoice.pdf.exe: the guard has to hear of that before the AI opens it.

The Explorer is only asked which folder a window shows; the files in it are looked up on the disk. Where there is no folder on a disk (a search, an
archive, "Home") there is no answer.
"""
from __future__ import annotations

import ctypes as C
import os
import time
from typing import Iterable
from urllib.parse import urlsplit
from urllib.request import url2pathname

from . import names_windows as windows
from .names_api import user32
from .names_com import INT, LOCAL, PTR, Bstr, ComError, IUnknown, create, method, variant
from .programs import runs_code
from .programs_list import folder_of

FOLDERS, DESKTOP = {"CabinetWClass", "ExploreWClass"}, {"Progman", "WorkerW"}
RUN_BOX, ITS_FIELD = "#32770", 12298                # the window "Run" is an ordinary dialog of the Explorer; its field has had this number since Windows 95
CLSID_ShellWindows = "9ba05972-f6a8-11cf-a442-00a0c90a8f39"
MOST = 20_000                                       # files in one folder that are looked through; that takes about 20 ms


class _Browser(IUnknown):
    """IWebBrowserApp"""
    IID = "0002df05-0000-0000-c000-000000000046"
    __slots__ = ()
    get_LocationURL = method(30, gives=Bstr)
    get_HWND = method(37, gives=PTR)


class IShellWindows(IUnknown):
    IID = "85cb6900-4d95-11cf-960c-0080c7f4ee85"
    __slots__ = ()
    get_Count = method(7, gives=INT)
    Item = method(8, PTR, gives=lambda: IUnknown)   # it takes a VARIANT, see names_com.VARIANT


_known: dict[int, tuple[str, list[str]]] = {}       # window -> its title when it was asked, and its folders


def folders_of(window: int) -> list[str]:
    """One for each tab of the window: which of them is in front nobody tells. The first question to the Explorer may take longer than anybody waits, so
    the reader asks it as soon as such a window comes to the front. With another folder a window has another title."""
    title = windows.title_of(window)
    if (known := _known.get(window)) and known[0] == title:
        return known[1]
    found = _ask(window)
    while len(_known) > 30:
        _known.pop(next(iter(_known)), None)
    _known[window] = title, found
    return found


def _ask(window: int) -> list[str]:
    cls = windows.class_of(window)
    if cls in DESKTOP:
        return [f for name in ("FOLDERID_Desktop", "FOLDERID_PublicDesktop") if (f := folder_of(name))]
    if cls not in FOLDERS:
        return []
    out, open_ = [], create(CLSID_ShellWindows, IShellWindows, LOCAL)
    for i in range(open_.get_Count()):
        if (one := open_.Item(C.byref(variant(i)))) is None:
            continue
        try:
            browser = one.query(_Browser)
            if (browser.get_HWND() or 0) == window and (path := path_in(browser.get_LocationURL())):
                out.append(path)
        except ComError:                            # it has just been closed
            pass
    return out


def path_in(address: str) -> str:
    u = urlsplit(address)
    return (f"\\\\{u.netloc}" if u.netloc else "") + url2pathname(u.path) if u.scheme == "file" else ""


def real_name(window: int, shown: str, until: float) -> str:
    """"" when it is called as it is shown, or when nobody can tell. Of two that look the same, "a.pdf" and "a.pdf.exe", the one that is not
    what it seems to be. Shortcuts on the desktop count as what they are called there: the person has put them there, or an installer."""
    shown = shown.strip().lower()
    if not shown:
        return ""
    names: Iterable[str] = (n for f in folders_of(window) for n in _files(f, until))
    hidden = [n for n in names if os.path.splitext(n)[0].lower() == shown]
    if windows.class_of(window) in DESKTOP:
        hidden = [n for n in hidden if not n.lower().endswith((".lnk", ".url"))]
    return min(hidden, key=lambda n: not runs_code(n), default="")


def _files(folder: str, until: float) -> Iterable[str]:
    try:
        with os.scandir(folder) as there:
            for i, f in enumerate(there):
                if i > MOST or time.monotonic() > until:
                    return
                yield f.name
    except OSError:                                 # a drive that has gone, or no right to look
        return


def runs_commands(window: int) -> bool:
    """Is this the window "Run", whatever it is called in the language of this Windows?"""
    return windows.class_of(window) == RUN_BOX and bool(user32.GetDlgItem(window, ITS_FIELD))
