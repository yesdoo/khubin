"""Real browsers for the tests of the page: Chrome, and WebKit, the engine of Safari.

Needs `pip install playwright` and Google Chrome or `playwright install chromium`. WebKit is optional: `playwright install
webkit`, or say with PLAYWRIGHT_BROWSERS_PATH where it is and with KHUBIN_TEST_LIBS where the libraries are that the
system does not have. What is missing is skipped, with the reason.
"""
from __future__ import annotations

import contextlib
import os
from typing import Any, AsyncIterator

import pytest

from khubin.remote.server import Remote

from ..chrome import ways
from .kit import until

try:
    from playwright.async_api import Browser, Error, Page, async_playwright
except ImportError:
    pytest.skip("Playwright for Python is not installed", allow_module_level=True)

PHONE = {"viewport": {"width": 390, "height": 664}, "device_scale_factor": 3, "has_touch": True, "is_mobile": True}
PHONE_APP = PHONE | {"viewport": {"width": 390, "height": 797}}         # opened from the Home Screen
SMALL_PHONE = PHONE | {"viewport": {"width": 320, "height": 480}}
PHONE_FLAT = PHONE | {"viewport": {"width": 844, "height": 340}}
IPAD = {"viewport": {"width": 1180, "height": 750}, "device_scale_factor": 2, "has_touch": True, "is_mobile": True}
IPAD_TALL = IPAD | {"viewport": {"width": 820, "height": 1110}}
MAC = {"viewport": {"width": 1440, "height": 820}, "device_scale_factor": 2}
SIZES = {"phone": PHONE, "phone-app": PHONE_APP, "small-phone": SMALL_PHONE, "phone-flat": PHONE_FLAT, "ipad": IPAD, "ipad-tall": IPAD_TALL, "mac": MAC}

# For add_init_script. hide(yes): the person looks at something else, or at the page again. later(s): so much time has passed.
LIFE = """
let hidden = false;
let ahead = 0;
Object.defineProperty(document, "hidden", { get: () => hidden });
window.hide = (yes) => { hidden = yes; document.dispatchEvent(new Event("visibilitychange")); };
const now = Date.now;
Date.now = () => now() + ahead;
window.later = (seconds) => { ahead += 1000 * seconds; };
"""

os.environ.setdefault("PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS", "1")


def _environment() -> dict[str, str]:
    """Without a screen: nothing may ever open on the desktop of whoever runs the tests."""
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    if libs := env.get("KHUBIN_TEST_LIBS"):
        env["LD_LIBRARY_PATH"] = libs
    return env


@contextlib.asynccontextmanager
async def browser(name: str, *arguments: str) -> AsyncIterator[Browser]:
    async with async_playwright() as p:
        try:
            if name == "chrome":
                for way in (all_ways := ways()):
                    try:
                        b = await p.chromium.launch(**way, args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", *arguments])
                        break
                    except Error:
                        if way is all_ways[-1]:
                            raise
            else:
                b = await p.webkit.launch(env=_environment())
        except Error as e:
            pytest.skip(f"{name} does not start here: {str(e).splitlines()[0][:200]}")
        try:
            yield b
        finally:
            await b.close()


class Tab:
    """The page in a browser, and what went wrong in it."""

    def __init__(self, page: Page, remote: Remote):
        self.page, self.remote, self.problems = page, remote, []
        page.on("pageerror", lambda e: self.problems.append(f"{e} {getattr(e, 'stack', '')}"))
        page.on("console", lambda m: m.type == "error" and not _expected(m.text) and self.problems.append(m.text))

    async def open(self, code: str = "") -> None:
        await self.page.goto(self.remote.origin + ("/#pair=" + code if code else "/"))

    async def pair(self) -> None:
        await self.open(self.remote.new_code()["code"])
        await until(lambda: self.remote.connected, 8)
        await self.shows("#app:not(.off)")

    async def ask(self, text: str) -> None:
        await self.page.fill("#text", text)
        await self.page.click("#send")

    async def shows(self, selector: str, text: str = "", seconds: float = 10) -> None:
        """Wait until this can be seen."""
        await self.page.locator(selector).filter(has_text=text).first.wait_for(state="visible", timeout=seconds * 1000)

    async def gone(self, selector: str, seconds: float = 10) -> None:
        await self.page.locator(selector).first.wait_for(state="hidden", timeout=seconds * 1000)

    async def words(self, selector: str) -> str:
        return " ".join((await self.page.inner_text(selector)).split())


def _expected(text: str) -> bool:
    """What a browser prints for a line that is broken on purpose, and for the pictures that Playwright takes."""
    return any(x in text for x in ("ERR_CONNECTION", "WebSocket connection to", "Failed to load resource", "Refused to apply a stylesheet", "Could not connect",
                                   "due to access control checks", "Applying inline style violates"))


@contextlib.asynccontextmanager
async def tab(b: Browser, remote: Remote, size: dict[str, Any] = PHONE, **more: Any) -> AsyncIterator[Tab]:
    """A new window with nothing remembered. Fails at its end when the page reported an error."""
    context = await b.new_context(**size, **more)
    t = Tab(await context.new_page(), remote)
    try:
        yield t
        assert not t.problems, t.problems
    except Exception as e:
        e.add_note(f"problems in the page: {t.problems}")
        with contextlib.suppress(Error):
            e.add_note("the page at that moment: " + await t.page.evaluate("document.getElementById('app').className + ' | ' + document.getElementById('app').innerText.replace(/\\s+/g, ' ')"))
        raise
    finally:
        await context.close()
