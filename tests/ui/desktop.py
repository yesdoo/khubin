"""A desktop in an ordinary Chrome: the whole ui with its real pages, on every computer and without a screen.

Every window of ours is a tab that nobody sees. What a desktop does with windows happens here: which one lies above the other,
which one a click reaches, who has the keyboard. To the ui it is a system like any other, see khubin/ui/system.py, in real time.

    async with chrome() as b, Desktop(b) as d:
        d.cast("show", focus=True)          # as the core
        await d.type("open my mail")        # as the person
"""
from __future__ import annotations

import asyncio
import io
import json
from types import SimpleNamespace
from typing import Any, Callable

from PIL import Image, ImageDraw

from khubin.ui.app import App
from khubin.ui.system import Pointer

from . import pretend
from .pages import SITE, serve

LIGHT, DARK = "#E8EAEE", "#333947"          # the programs below: our windows have to look good on both
OUTSIDE = (-100, -100)
NAMES = {"Return": "Enter", "BackSpace": "Backspace", "ctrl": "Control", "shift": "Shift", "alt": "Alt", "super": "Meta", "Up": "ArrowUp", "Down": "ArrowDown"}


class Timer:
    def __init__(self, ms: int, f: Callable[[], Any], again: bool):
        self._s, self._f, self._again = ms / 1000, f, again
        self._handle = asyncio.get_running_loop().call_later(self._s, self._ring)

    def _ring(self) -> None:
        if self._f() and self._again:
            if self._handle:                # it may have been ended in there
                self._handle = asyncio.get_running_loop().call_later(self._s, self._ring)
        else:
            self._handle = None

    def cancel(self) -> None:
        if self._handle:
            self._handle.cancel()
        self._handle = None


class Kit(pretend.Kit):
    def __init__(self, desktop: Desktop):
        super().__init__()
        self.desktop, self._loop = desktop, asyncio.get_running_loop()

    def soon(self, f: Callable[[], None]) -> None:
        self._loop.call_soon_threadsafe(f)

    def after(self, ms: int, f: Callable[[], None]) -> Timer:
        return Timer(ms, f, False)

    def every(self, ms: int, f: Callable[[], bool]) -> Timer:
        return Timer(ms, f, True)


class View:
    """A tab. Whatever is asked of it happens later, one after the other, as with a real page in a process of its own."""

    def __init__(self, desktop: Desktop, name: str, heard: Callable[[str], None], died: Callable[[str], None], *, exact: bool = False, ink: bool = False):
        self.name, self._heard, self.died, self._desktop = name, heard, died, desktop
        self._size = {"width": 900, "height": 700}
        self._todo: asyncio.Queue = asyncio.Queue()
        self.page: Any = None
        self.work = asyncio.create_task(self._run())
        desktop.views.append(self)

    async def _run(self) -> None:
        self.page = await self._desktop.new_page()
        self.page.on("pageerror", lambda e: self._desktop.problems.append(f"{self.name}: {e}"))
        await self.page.route("**/*", serve)
        await self.page.expose_function("python", self._said)
        while True:
            act, *a = await self._todo.get()
            try:
                await act(*a)
            except Exception as e:                          # a page that was closed in the middle of something
                if not self.page.is_closed():
                    self._desktop.problems.append(f"{self.name}: {e!r}")
            finally:
                self._todo.task_done()

    def do(self, act: Callable, *a: Any) -> None:
        self._todo.put_nowait((act, *a))

    async def rest(self) -> None:
        """Wait until everything asked of it has been done."""
        await self._todo.join()

    def _said(self, text: str) -> None:
        self._desktop.kit.soon(lambda: self._heard(text))

    # ---- what the ui asks of it

    def load(self) -> None:
        self.do(lambda: self.page.goto(f"{SITE}/{self.name}.html"))

    def tell(self, message: str) -> None:
        self.do(lambda: self.page.evaluate("(message) => T.receive(message)", message))

    def close(self) -> None:
        async def end() -> None:
            await self.page.close()
            self.work.cancel()
        self.do(end)

    def fit(self, w: int, h: int) -> None:
        if self._size != (size := {"width": w, "height": h}):
            self._size = size
            self.do(lambda: self.page.set_viewport_size(size))


class BarHost(pretend.BarHost):
    def __init__(self, kit: Kit, view: View, size: tuple[int, int], on_focus: Callable[[bool, bool], None]):
        super().__init__(kit, view, size, on_focus)
        self._desktop = kit.desktop
        kit.desktop.windows.append(self)
        view.fit(*size)

    def _grant(self) -> None:
        if self._wanted and self.shown and not self.focused:
            self._desktop.keyboard = self
            super()._grant()

    def drop_focus(self) -> None:
        if self._desktop.keyboard is self:
            self._desktop.keyboard = None
        super().drop_focus()

    def box(self) -> tuple[int, int, int, int]:
        return *self.at, *self.size


class GlassHost(pretend.GlassHost):
    def __init__(self, kit: Kit, view: View):
        super().__init__(kit, view)
        kit.desktop.windows.append(self)

    def fit(self) -> tuple[int, int]:
        w, h = super().fit()
        self.view.fit(w, h)
        return w, h

    def takes(self, x: float, y: float) -> bool:
        return self.shown and any(r["x"] <= x < r["x"] + r["w"] and r["y"] <= y < r["y"] + r["h"] for r in self.rects)

    def box(self) -> tuple[int, int, int, int]:
        return 0, 0, *self.size


class PanelHost(pretend.PanelHost):
    def __init__(self, kit: Kit, size: tuple[int, int], smallest: tuple[int, int], closed: Callable[[], None]):
        super().__init__(kit, size, smallest, closed)
        self._desktop = kit.desktop
        kit.desktop.windows.insert(0, self)

    def fill(self, view: View | None) -> None:
        super().fill(view)
        if view:
            view.fit(*self.size)

    def show(self) -> None:
        super().show()
        self._desktop.give_keyboard(self)

    def hide(self) -> None:
        super().hide()
        if self._desktop.keyboard is self:
            self._desktop.keyboard = None

    def takes(self, x: float, y: float) -> bool:
        left, top, w, h = self.box()
        return self.shown and left <= x < left + w and top <= y < top + h

    def box(self) -> tuple[int, int, int, int]:
        whole, (w, h) = self._desktop.kit.area().whole, self.size
        return (whole.w - w) // 2, (whole.h - h) // 2, w, h


class Desktop:
    def __init__(self, browser: Any, *, calm: bool = False, scale: float = 2, **more: Any):
        """more: for the browser's new_context(), for instance forced_colors="active"."""
        self._browser, self._calm, self._scale, self._more = browser, calm, scale, more
        self.windows: list[Any] = []        # ours, from the lowest to the topmost
        self.views: list[View] = []
        self.keyboard: Any = None           # the one of them that has it; None: the program below
        self.caught: list[tuple] = []       # what reached the program below
        self.problems: list[str] = []
        self.core = pretend.Core()
        self._over: Any = None              # the window with the mouse in it
        self._held: Any = None              # the one that was pressed, until the button is let go
        self._cast: list[str] = []

    async def __aenter__(self) -> Desktop:
        asyncio.get_running_loop().set_exception_handler(lambda _loop, c: self.problems.append(f"{c['message']}: {c.get('exception')!r}"))
        self.kit = Kit(self)
        self.kit.moves = not self._calm
        self.kit.monitor = {"id": 1, "x": 0, "y": 0, "w": round(1920 * self._scale), "h": round(1080 * self._scale), "scale": self._scale}
        parts = dict(BarHost=BarHost, GlassHost=GlassHost, PanelHost=PanelHost, Keys=pretend.Keys, View=lambda *a, **k: View(self, *a, **k))
        self.app = App(self.core, self.kit, SimpleNamespace(**parts))
        await self.until(lambda: self.core.got("ready") and self.app.glass.page._waiting is None)
        return self

    async def new_page(self) -> Any:
        """In a window of its own: of several tabs in one window Chrome draws only the one in front, and a mouse move in another takes a second."""
        return await self._browser.new_page(viewport={"width": 900, "height": 700}, device_scale_factor=self._scale,
                                            reduced_motion="reduce" if self._calm else "no-preference", **self._more)

    async def __aexit__(self, *_: object) -> None:
        for view in self.views:
            view.work.cancel()
            if view.page:
                await view.page.close()
        asyncio.get_running_loop().set_exception_handler(None)

    # ---- as the core

    def cast(self, event: str, /, **p: Any) -> None:
        self.kit.soon(lambda: self.app.from_core(json.loads(json.dumps({"e": event, "p": p}))))

    def got(self, event: str) -> list[dict]:
        return self.core.got(event)

    async def until(self, true: Callable[[], Any], seconds: float = 8) -> Any:
        end = asyncio.get_running_loop().time() + seconds
        while not (is_so := true()):
            assert asyncio.get_running_loop().time() < end, (self.core.events[-5:], self.problems)
            await asyncio.sleep(0.01)
        return is_so

    async def rest(self, quiet: float = 0.4) -> None:
        """Wait until every page has done what it was told and nothing of ours changes its place any more. A page says 0.26 s after a
        change which parts take the mouse in the end; on a busy computer everything takes longer."""
        now, same_since, clock = None, 0.0, asyncio.get_running_loop().time
        end = clock() + 10
        while clock() < end:
            for view in self.views:
                if not view.work.done():
                    await view.rest()
            if now != (new := [(w.shown, w.box(), w.rects) for w in self.windows]):
                now, same_since = new, clock()
            elif clock() - same_since > quiet:
                return
            await asyncio.sleep(0.02)
        raise AssertionError(f"nothing comes to rest: {now}")

    # ---- as the person: css px of the screen

    def give_keyboard(self, window: Any) -> None:
        if self.keyboard is not window and isinstance(self.keyboard, BarHost):
            self.keyboard.loses_keyboard()
        self.keyboard = window

    def _at(self, x: float, y: float) -> Any:
        return next((w for w in reversed(self.windows) if w.takes(x, y)), None)

    async def move(self, x: float, y: float) -> None:
        self.kit.mouse = Pointer(x, y, self.kit.mouse.pressed)
        window = self._held or self._at(x, y)
        if self._over is not window and self._over and self._over.view:
            await self._over.view.page.mouse.move(*OUTSIDE)
        self._over = window
        if window:
            left, top, *_ = window.box()
            await window.view.page.mouse.move(x - left, y - top)

    async def press(self, button: str = "left") -> None:
        self._held = self._at(self.kit.mouse.x, self.kit.mouse.y)
        self.kit.mouse = self.kit.mouse._replace(pressed=button == "left")
        if isinstance(self._held, PanelHost) or not self._held:
            self.give_keyboard(self._held)
        if self._held:
            await self._held.view.page.mouse.down(button=button)
        else:
            self.caught.append(("click", round(self.kit.mouse.x), round(self.kit.mouse.y)))

    async def release(self, button: str = "left") -> None:
        self.kit.mouse = self.kit.mouse._replace(pressed=False)
        if held := self._held:
            await held.view.page.mouse.up(button=button)
        self._held = None

    async def click(self, x: float, y: float, button: str = "left") -> None:
        await self.move(x - 4, y)
        await self.move(x, y)
        await self.press(button)
        await self.release(button)

    async def key(self, name: str) -> None:
        """"Return", "ctrl+a", "Escape": to whoever has the keyboard."""
        name = "+".join(NAMES.get(k, k) for k in name.split("+"))
        if self.keyboard:
            await self.keyboard.view.page.keyboard.press(name)
        else:
            self.caught.append(("key", name))

    async def type(self, text: str) -> None:
        for letter in text:                 # one by one: the keyboard may go somewhere else in the middle
            if self.keyboard:
                await self.keyboard.view.page.keyboard.type(letter)
            else:
                self.caught.append(("key", letter))

    async def paste(self, text: str) -> None:
        if self.keyboard:
            await self.keyboard.view.page.keyboard.insert_text(text)

    # ---- what is seen

    def shape(self, window: str = "bar") -> list[tuple[float, float, float, float]]:
        """The parts of our window that take the mouse, joined where they touch, from top to bottom."""
        host = {"bar": self.app.bar, "overlay": self.app.glass}[window].host
        left, top, *_ = host.box()
        parts: list[list[float]] = []
        for x, y, w, h in sorted(((r["x"] + left, r["y"] + top, r["w"], r["h"]) for r in host.rects if host.shown), key=lambda q: q[1]):
            last = parts[-1] if parts else None
            if last and y <= last[3] + 1:
                last[:] = min(last[0], x), last[1], max(last[2], x + w), max(last[3], y + h)
            else:
                parts.append([x, y, x + w, y + h])
        return [tuple(p) for p in parts]

    async def picture(self, box: tuple[float, float, float, float] | None = None) -> Image.Image:
        whole, k = self.kit.area().whole, self._scale
        w, h = round(whole.w * k), round(whole.h * k)
        out = Image.new("RGBA", (w, h), LIGHT)
        ImageDraw.Draw(out).rectangle((w // 2, 0, w, h), fill=DARK)
        for window in self.windows:
            if window.shown and window.view:
                await window.view.rest()
                shot = Image.open(io.BytesIO(await window.view.page.screenshot(omit_background=True, caret="initial", animations="allow"))).convert("RGBA")
                left, top, *_ = window.box()
                out.alpha_composite(shot, (round(left * k), round(top * k)))
        return out.convert("RGB").crop(tuple(round(v * k) for v in box) if box else None)
