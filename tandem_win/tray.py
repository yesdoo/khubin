"""The small icon beside the clock: a click opens the bar, a right click offers a short menu.

Windows 11 puts a new icon into the overflow behind the small arrow until the person drags it out. So it is a second way in, and
nothing may depend on it.
"""
from __future__ import annotations

import ctypes as C
from pathlib import Path
from typing import Callable

from . import front
from . import win32 as w
from .loop import Loop, log

CALL = w.WM_APP + 2                         # the message with which the taskbar tells us what happened to the icon


class Tray:
    """act(name) is called with "open", "settings" or "quit"."""

    def __init__(self, loop: Loop, icon: Path, act: Callable[[str], None]):
        self._loop, self._act = loop, act
        self._words = {"open": "Tandem", "settings": "Settings", "quit": "Quit"}
        self._came_back = w.RegisterWindowMessageW("TaskbarCreated")    # the taskbar was started again and has forgotten all icons
        size = w.GetSystemMetricsForDpi(w.SM_CXSMICON, round(96 * loop.scale))
        self._icon = w.LoadImageW(None, str(icon), w.IMAGE_ICON, size, size, w.LR_LOADFROMFILE)
        if not self._icon:
            log(f"no icon at {icon}")
        loop.listeners.append(self._hear)
        self._add()

    def words(self, tip: str, settings: str, quit_: str) -> None:
        self._words = {"open": tip, "settings": settings, "quit": quit_}
        self._tell(w.NIM_MODIFY)

    def remove(self) -> None:
        self._tell(w.NIM_DELETE)

    def _tell(self, what: int) -> bool:
        d = w.NOTIFYICONDATAW(cbSize=C.sizeof(w.NOTIFYICONDATAW), hWnd=self._loop.hwnd, uID=1, uCallbackMessage=CALL, hIcon=self._icon,
                              uFlags=w.NIF_MESSAGE | w.NIF_ICON | w.NIF_TIP | w.NIF_SHOWTIP, uVersion=w.NOTIFYICON_VERSION_4)
        units = self._words["open"].encode("utf-16-le")[:254]
        C.memmove(d.szTip, units, len(units))
        return bool(w.Shell_NotifyIconW(what, C.byref(d)))

    def _add(self) -> None:
        # No GUID for the icon: Windows ties one to the place of the program, and an update may put it elsewhere.
        if self._tell(w.NIM_ADD):
            self._tell(w.NIM_SETVERSION)
        else:
            log("the taskbar does not take our icon")       # none is there yet, or it is busy: "TaskbarCreated" will come

    def _hear(self, message: int, wide: int, long: int) -> None:
        if message == self._came_back:
            self._loop.call(self._add)
        elif message == CALL:
            what = w.low(long)
            if what in (w.NIN_SELECT, w.NIN_SELECT | w.NINF_KEY):
                self._loop.call(self._act, "open")
            elif what == w.WM_CONTEXTMENU:
                self._loop.call(self._menu, w.signed_low(wide), w.signed_high(wide))

    def _menu(self, x: int, y: int) -> None:
        names = ["open", "settings", "quit"]
        menu = w.CreatePopupMenu()
        for i, name in enumerate(names, 1):
            if name == "quit":
                w.AppendMenuW(menu, w.MF_SEPARATOR, 0, None)
            w.AppendMenuW(menu, w.MF_STRING, i, self._words[name])
        w.SetForegroundWindow(self._loop.hwnd)              # or the menu stays when somebody clicks elsewhere
        chosen = w.TrackPopupMenuEx(menu, w.TPM_RIGHTBUTTON | w.TPM_RETURNCMD | w.TPM_NONOTIFY, x, y, self._loop.hwnd, None)
        w.PostMessageW(self._loop.hwnd, w.WM_NULL, 0, 0)    # and this ends the menu's hold on us for good
        w.DestroyMenu(menu)
        if chosen:
            self._act(names[chosen - 1])
        elif front.in_front() == self._loop.hwnd:           # they pressed Esc. Our hidden window must not keep the keyboard
            front.give_back(0)
