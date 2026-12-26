"""The small icon beside the clock: a click opens the bar, a right click offers a short menu.

Windows 11 puts a new icon behind the small arrow until the person drags it out. So it is a second way in, and nothing may depend on it.
"""
from __future__ import annotations

import ctypes as C
from typing import TYPE_CHECKING, Callable

from ..system import log
from . import front
from . import win32 as w

if TYPE_CHECKING:
    from .kit import Kit

CALL = w.WM_APP + 2                         # the message with which the taskbar tells us what happened to the icon


class Tray:
    def __init__(self, kit: Kit, icon: int):
        self._kit, self._icon, self._there = kit, icon, False
        self.words: dict[str, str] = {}
        self.act: Callable[[str], None] = lambda name: None
        self._came_back = w.RegisterWindowMessageW("TaskbarCreated")    # the taskbar was started again and has forgotten all icons
        kit.listeners.append(self._hear)

    def show(self) -> None:
        # No GUID for the icon: Windows ties one to the place of the program, and an update may put it elsewhere.
        if self._there and self._tell(w.NIM_MODIFY):
            return
        self._there = self._tell(w.NIM_ADD) and self._tell(w.NIM_SETVERSION)
        if not self._there:
            log("the taskbar does not take our icon")       # none is there yet, or it is busy: "TaskbarCreated" will come

    def remove(self) -> None:
        if self._there:
            self._tell(w.NIM_DELETE)

    def _tell(self, what: int) -> bool:
        d = w.NOTIFYICONDATAW(cbSize=C.sizeof(w.NOTIFYICONDATAW), hWnd=self._kit.id, uID=1, uCallbackMessage=CALL, hIcon=self._icon,
                              uFlags=w.NIF_MESSAGE | w.NIF_ICON | w.NIF_TIP | w.NIF_SHOWTIP, uVersion=w.NOTIFYICON_VERSION_4)
        tip = "Khubin".encode("utf-16-le")
        C.memmove(d.szTip, tip, len(tip))
        return bool(w.Shell_NotifyIconW(what, C.byref(d)))

    def _hear(self, message: int, wide: int, long: int) -> None:
        if message == self._came_back:
            self._there = False
            self._kit.soon(self.show)
        elif message == CALL:
            what, x, y = w.low(long), w.signed_low(wide), w.signed_high(wide)
            if what in (w.NIN_SELECT, w.NIN_SELECT | w.NINF_KEY):
                self._kit.soon(lambda: self.act("open"))
            elif what == w.WM_CONTEXTMENU:
                self._kit.soon(lambda: self._menu(x, y))

    def _menu(self, x: int, y: int) -> None:
        names, menu = list(self.words), w.CreatePopupMenu()
        for i, name in enumerate(names, 1):
            if name == "quit":
                w.AppendMenuW(menu, w.MF_SEPARATOR, 0, None)
            w.AppendMenuW(menu, w.MF_STRING, i, self.words[name])
        w.SetForegroundWindow(self._kit.id)                 # or the menu stays when somebody clicks elsewhere
        chosen = w.TrackPopupMenuEx(menu, w.TPM_RIGHTBUTTON | w.TPM_RETURNCMD | w.TPM_NONOTIFY, x, y, self._kit.id, None)
        w.PostMessageW(self._kit.id, w.WM_NULL, 0, 0)       # and this ends the menu's hold on us for good
        w.DestroyMenu(menu)
        self._kit.front.give_back(self._kit.id)             # our hidden window must not keep the keyboard
        if chosen:
            self.act(names[chosen - 1])
