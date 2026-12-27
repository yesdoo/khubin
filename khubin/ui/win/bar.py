"""The window of the bar: which parts of it can be seen and take the mouse, and when it has the keyboard.

It has one fixed size and is cut into shape. Windows itself decides that for every single click, so nothing can come too late, as it would if we
switched something on and off while the mouse moves. The price: a shadow ends where the window ends, so there is only a thin one, see .shaped in
bar.css.
"""
from __future__ import annotations

import math
from typing import Callable

from ..bar import rounded
from ..system import Rect, Timer
from . import front
from . import win32 as w
from .kit import Kit
from .view import View
from .window import Window, cut

RING = 3                                    # css px around each shape that still belong to the window: its soft edge and the thin shadow
PATIENCE = 1500                             # ms for which a wish to write waits for the window


class BarHost(Window):
    def __init__(self, kit: Kit, view: View, size: tuple[int, int], on_focus: Callable[[bool, bool], None]):
        # Stays on top, is missing in the taskbar and in Alt+Tab, does not take the keyboard when it is clicked. The last one: what is
        # see-through in the page is see-through on the screen. It can only be said when the window is made.
        super().__init__("Khubin", w.WS_POPUP, w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE | w.WS_EX_NOREDIRECTIONBITMAP)
        self._kit, self._view, self._css, self._on_focus = kit, view, size, on_focus
        self.focused = False
        kit.bar = self.id
        self._wish: Timer | None = None     # they want to write as soon as the window is there. Runs out
        self.look(w.DWMWA_TRANSITIONS_FORCEDISABLED, 1)
        self.look(w.DWMWA_WINDOW_CORNER_PREFERENCE, w.DWMWCP_DONOTROUND)
        cut(self.id, [])
        self.move(0, 0)
        view.into(self.id)
        kit.front.on_change(lambda: kit.soon(self._look))           # Windows is still in the middle of it

    # ---- showing

    def show(self) -> None:
        self._view.show(True)
        w.ShowWindow(self.id, w.SW_SHOWNOACTIVATE)
        self.raise_()
        if self._wish:
            self._take()

    def hide(self) -> None:
        w.ShowWindow(self.id, w.SW_HIDE)
        self._view.show(False)
        self._look()

    def visible(self) -> bool:
        return self.on_screen()

    def move(self, x: int, y: int) -> None:
        m = self._kit.monitor()
        size = tuple(math.ceil(v * m.scale) for v in self._css)
        self.put(Rect(m.whole.x + round(x * m.scale), m.whole.y + round(y * m.scale), *size))
        self._view.resize(*size, m.scale)

    def take_input(self, rects: list[dict]) -> None:
        k, shapes = self._kit.scale(), []
        for r in rects:
            left, top = math.floor((r["x"] - RING) * k), math.floor((r["y"] - RING) * k)
            right, bottom = math.ceil((r["x"] + r["w"] + RING) * k), math.ceil((r["y"] + r["h"] + RING) * k)
            shapes.append(rounded(left, top, right - left, bottom - top, round((r.get("r", 0) + RING) * k)))
        cut(self.id, shapes)

    def asks(self, on: bool) -> None:
        """A click on us closes a menu of another program and counts here too."""

    def let_through(self, on: bool) -> None:
        """The picture does not change, and neither does the shape."""
        both = w.WS_EX_TRANSPARENT | w.WS_EX_LAYERED
        self.style(on=both) if on else self.style(off=both)
        if on:
            w.SetLayeredWindowAttributes(self.id, 0, 255, w.LWA_ALPHA)

    # ---- the keyboard

    def take_focus(self, age: float) -> None:
        self._forget_wish()
        if age and front.used_since(age):
            return self._on_focus(False, False)
        self._wish = self._kit.after(PATIENCE, self._no_window)
        if self.visible():
            self._take()

    def _forget_wish(self) -> bool:
        there, self._wish = self._wish, None
        if there:
            there.cancel()
        return bool(there)

    def _no_window(self) -> None:
        self._wish = None
        self._on_focus(False, False)

    def _take(self) -> None:
        self._forget_wish()
        self._kit.front.note(front.in_front())
        if front.to_front(self.id) and self.focused:
            self._view.focus()
            self._on_focus(True, False)     # they had it already, and still every wish wants an answer
        self._look()
        if not self.focused:
            self._on_focus(False, False)

    def drop_focus(self) -> None:
        if self._forget_wish() and not self.focused:
            return self._on_focus(False, False)
        self._kit.front.give_back(self.id)
        self._look()

    def _look(self) -> None:
        """Only this counts: a click on our page makes our window the active one of our own input, although the program below keeps the
        keyboard. So a message that says "you are active" proves nothing."""
        on = front.in_front() == self.id
        if on != self.focused:
            self.focused = on
            if on:
                self._view.focus()
            self._on_focus(on, False)

    # ---- messages

    def on_message(self, message: int, _wide: int, _long: int) -> int | None:
        if message == w.WM_MOUSEACTIVATE:
            return w.MA_NOACTIVATE
        if message == w.WM_MOVE:
            self._view.moved()
        elif message == w.WM_ACTIVATE:
            self._kit.soon(self._look)
        elif message == w.WM_SETFOCUS:      # Windows gives the keyboard to our window itself. Where it is needed is in the page
            self._kit.soon(lambda: self._view.focus() if self.focused else None)
        elif message == w.WM_DPICHANGED:
            self._kit.soon(self._kit.changed)
            return 0
        elif message == w.WM_ERASEBKGND:
            return 1
        elif message == w.WM_CLOSE:         # Alt+F4 while somebody writes into the bar
            return 0
        return None
