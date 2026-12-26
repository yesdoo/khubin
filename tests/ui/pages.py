"""One of our pages alone, with a test as its Python. In WebKitGTK it is in a window of a virtual desktop, as on GNOME. In
Chrome nothing is seen, so that works on every computer, and it is the engine that Windows brings along.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any, AsyncIterator
from urllib.parse import urlsplit

from khubin.ui import page as pages
from khubin.wire import Child, Conn

PROJECT = Path(__file__).resolve().parents[2]
SITE = "http://ui.test"                     # where Chrome believes that the pages come from: it knows no scheme of ours
CALM = bool(os.environ.get("KHUBIN_TEST_CALM"))
HELP = """
globalThis.it ??= {
  see: (e) => !!e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden",
  button: (name) => [...document.querySelectorAll("button")].find((b) => it.see(b) && (b.innerText.trim() === name || b.getAttribute("aria-label") === name)),
  press(name) {
    const b = typeof name === "string" ? it.button(name) : name;
    if (!b) throw new Error("no button " + name);
    b.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 0 }));
    b.dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1 }));
  },
  write(e, text) { e.focus(); e.value = text; e.dispatchEvent(new Event("input", { bubbles: true })); },
  key: (e, key, more = {}) => e.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...more })),
  row: (label) => [...document.querySelectorAll(".row")].find((r) => r.querySelector(".label")?.textContent === label),
};
"""


def _ask(code: str) -> str:
    """The value of an expression as JSON; true for an element."""
    return f"{HELP} (() => {{ const value = ({code}); return JSON.stringify(value instanceof Node ? true : value ?? null); }})()"


class Page:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []
        self.log: list[str] = []

    async def start(self, name: str) -> Page:
        raise NotImplementedError

    async def stop(self) -> None:
        raise NotImplementedError

    def send(self, event: str, /, **p: Any) -> None:
        raise NotImplementedError

    async def js(self, code: str) -> Any:
        """The value of an expression; true for an element."""
        raise NotImplementedError

    def got(self, event: str) -> list:
        return [p for e, p in self.events if e == event]

    async def heard(self, event: str, seconds: float = 3, count: int = 1) -> dict:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if len(self.got(event)) >= count:
                return self.got(event)[count - 1]
            await asyncio.sleep(0.01)
        raise AssertionError(f"no {event}; the last were {self.events[-6:]}, log {self.log[-3:]}")

    async def until(self, code: str, seconds: float = 3) -> Any:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if got := await self.js(code):
                return got
            await asyncio.sleep(0.02)
        raise AssertionError(f"never became true: {code}")


# ---------------------------------------------------------------- Chrome


@contextlib.asynccontextmanager
async def chrome() -> AsyncIterator[Any]:
    """A Chrome that nobody sees, with its scrollbars: the ones in a view of Windows take their room too."""
    import pytest
    playwright = pytest.importorskip("playwright.async_api", reason="Playwright for Python is not installed")
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    ways = [{"executable_path": found}] if (found := shutil.which("google-chrome")) else [{"channel": "chrome"}, {}]        # {}: the one of Playwright
    async with playwright.async_playwright() as p:
        for way in ways:
            with contextlib.suppress(playwright.Error):
                browser = await p.chromium.launch(**way, env=env, ignore_default_args=["--hide-scrollbars"])
                break
        else:
            pytest.skip("Chrome does not start here")
        try:
            yield browser
        finally:
            await browser.close()


async def serve(route: Any) -> None:
    """What a View does with a request of its page."""
    file = pages.served(urlsplit(route.request.url).path)
    if file is None:
        await route.fulfill(status=404)
    else:
        await route.fulfill(body=file.data, headers={"Content-Type": file.type, "Content-Security-Policy": pages.policy(SITE)})


class InChrome(Page):
    FIRST = ""                                              # runs before the page
    TELL = "(message) => T.receive(message)"

    def __init__(self, browser: Any):
        super().__init__()
        self._browser = browser
        self._last: asyncio.Future | None = None            # what the page is being told: one after the other

    async def start(self, name: str) -> Page:
        self._context = await self._browser.new_context(viewport={"width": 900, "height": 700}, device_scale_factor=2,
                                                        reduced_motion="reduce" if CALM else "no-preference")
        self.page = await self._context.new_page()
        self.page.on("console", lambda m: self.log.append(m.text))
        self.page.on("pageerror", lambda e: self.log.append(str(e)))
        await self.page.route("**/*", serve)
        await self.page.expose_function("python", self._said)
        if self.FIRST:
            await self.page.add_init_script(self.FIRST)
        await self.page.goto(f"{SITE}/{name}.html")
        await self.heard("ready", 15)
        return self

    async def stop(self) -> None:
        if self._last:
            await self._last
        await self._context.close()

    def _said(self, text: str) -> None:
        m = json.loads(text)
        self.events.append((m["e"], m["p"]))

    def send(self, event: str, /, **p: Any) -> None:
        async def after(last: asyncio.Future | None) -> None:
            if last:
                await last
            await self.page.evaluate(self.TELL, json.dumps({"e": event, "p": p}))
        self._last = asyncio.ensure_future(after(self._last))

    async def js(self, code: str) -> Any:
        if self._last:
            await self._last
        return json.loads(await self.page.evaluate(_ask(code)))


class AsInWebView2(InChrome):
    """The same Chrome, but the messages go the way they go in a view of Windows: texts, that arrive as events."""

    FIRST = """
      const ears = [];
      (globalThis.chrome ??= {}).webview = {
        postMessage(text) { if (typeof text !== "string") throw new Error("only texts"); globalThis.python(text); },
        addEventListener(name, f) { if (name === "message") ears.push(f); },
        says(text) { for (const f of ears) f({ data: text }); },
      };
    """
    TELL = "(message) => chrome.webview.says(message)"


# ---------------------------------------------------------------- WebKitGTK


class InWebKit(Page):
    def __init__(self, desk: Any):
        super().__init__()
        self.desk = desk

    async def start(self, name: str) -> Page:
        argv = self.desk.command([sys.executable, str(Path(__file__).resolve()), name], env={"PYTHONPATH": str(PROJECT), "PYTHONDONTWRITEBYTECODE": "1"})
        self.child = Child(name, argv, on_event=lambda e, p, _d: self.events.append((e, p)), on_log=self.log.append)
        await self.child.start()
        await self.heard("ready", 15)
        return self

    async def stop(self) -> None:
        await self.child.stop()

    def send(self, event: str, /, **p: Any) -> None:
        self.child.cast(event, **p)

    async def js(self, code: str) -> Any:
        return (await self.child.call("js", code=code))["value"]


def host(name: str) -> None:
    """Runs on the desk: one page in a window. Events go to the page, and its messages come back; `js` evaluates code."""
    conn = Conn()
    from khubin.ui import linux
    kit = linux.Kit()
    from gi.repository import GLib, Gtk
    window = Gtk.Window()
    window.set_default_size(900, 700)
    page = pages.Page(kit, linux.View, name, lambda e, p: conn.event(e, **p), lambda: conn.event("lost"))
    window.add(page.view.widget)
    window.show_all()

    def ran(view, result, id_) -> None:
        try:
            conn.answer(id_, {"value": json.loads(view.evaluate_javascript_finish(result).to_string())})
        except GLib.Error as e:
            conn.fail(id_, "js", e.message)

    def take(m) -> None:
        if "id" in m:
            page.view.widget.evaluate_javascript(_ask(m["p"]["code"]), -1, None, None, None, ran, m["id"])
        else:
            page.send(m["e"], **m["p"])

    def listen() -> None:
        for m, _ in conn.messages():
            kit.soon(lambda m=m: take(m))
        kit.quit()

    kit.run(threading.Thread(target=listen, daemon=True).start)


if __name__ == "__main__":
    host(sys.argv[1])
