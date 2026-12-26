"""The settings window: an ordinary one that can be moved, resized and closed."""
from __future__ import annotations

import ctypes as C
from typing import Callable

from ..system import Rect
from . import front
from . import win32 as w
from .com import RECT
from .kit import Kit
from .view import View
from .window import Window, paint

CAPTION, LETTERS = paint("#12151C"), paint("#F4F5F7")


class PanelHost(Window):
    def __init__(self, kit: Kit, size: tuple[int, int], smallest: tuple[int, int], closed: Callable[[], None]):
        super().__init__("Khubin", w.WS_OVERLAPPEDWINDOW | w.WS_CLIPCHILDREN, w.WS_EX_APPWINDOW, "KhubinPanel")
        self._kit, self._css, self._smallest, self._closed = kit, size, smallest, closed
        self._view: View | None = None
        self._placed: Rect | None = None                    # on which monitor it was opened last
        self.look(w.DWMWA_USE_IMMERSIVE_DARK_MODE, 1)       # the frame like the page. The colours need Windows 11
        self.look(w.DWMWA_CAPTION_COLOR, CAPTION)
        self.look(w.DWMWA_TEXT_COLOR, LETTERS)
        for which, metric in ((w.ICON_SMALL, w.SM_CXSMICON), (w.ICON_BIG, w.SM_CXICON)):        # in the title, in the taskbar and Alt+Tab
            w.SendMessageW(self.id, w.WM_SETICON, which, kit.picture(metric))

    def fill(self, view: View | None) -> None:
        self._view = view
        if view:
            view.into(self.id)
            self._fit()

    def title(self, text: str) -> None:
        w.SetWindowTextW(self.id, text)

    def show(self) -> None:
        m = self._kit.monitor()
        if self._placed != m.whole:         # in the middle of the screen; after that it opens where it was left
            self._placed = m.whole
            wide, high = (min(round(v * m.scale), most) for v, most in zip(self._css, (m.free.w, m.free.h)))
            self.put(Rect(m.free.x + (m.free.w - wide) // 2, m.free.y + (m.free.h - high) // 2, wide, high))
        w.ShowWindow(self.id, w.SW_RESTORE if w.IsIconic(self.id) else w.SW_SHOW)
        self._fit()
        self._kit.front.note(front.in_front())
        front.to_front(self.id)

    def hide(self) -> None:
        self._kit.front.give_back(self.id)
        w.ShowWindow(self.id, w.SW_HIDE)
        if self._view:
            self._view.show(False)

    def visible(self) -> bool:
        return self.on_screen()

    def active(self) -> bool:
        return front.in_front() == self.id

    def _fit(self) -> None:
        if self._view:
            r = RECT()
            w.GetClientRect(self.id, C.byref(r))
            self._view.resize(r.right, r.bottom, self._scale())
            self._view.show(self.on_screen() and not w.IsIconic(self.id))

    def _scale(self) -> float:
        """That of the monitor on which the person has put it, which need not be the one in use."""
        return (w.GetDpiForWindow(self.id) or 96) / 96

    def on_message(self, message: int, _wide: int, long: int) -> int | None:
        if message == w.WM_CLOSE:
            self._closed()
            return 0
        if message == w.WM_SIZE:
            self._fit()
        elif message == w.WM_MOVE and self._view:
            self._view.moved()
        elif message == w.WM_DPICHANGED:    # Windows says where the window should be in the new scale
            r = RECT.from_address(long)
            self.put(Rect(r.left, r.top, r.right - r.left, r.bottom - r.top))
            return 0
        elif message == w.WM_GETMINMAXINFO:
            smallest = w.MINMAXINFO.from_address(long).ptMinTrackSize
            smallest.x, smallest.y = (round(v * self._scale()) for v in self._smallest)
            return 0
        elif message == w.WM_SETFOCUS and self._view:
            self._kit.soon(self._view.focus)
        return None
