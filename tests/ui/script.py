"""The scripts of our pages without a page, for those parts that only calculate: in the JavaScript engine of WebKit where GTK is
there, else in Chrome (KHUBIN_TEST_CHROME=1: in any case)."""
from __future__ import annotations

import atexit
import functools
import json
import os
import shutil
from typing import Any, Callable

import pytest

from khubin.ui.page import WEB

# Just enough of a browser for JavaScriptCore, which has none around it.
STUBS = """
const window = globalThis, body = {};
globalThis.webkit = { messageHandlers: { khubin: { postMessage() {} } } };
globalThis.addEventListener = () => {};
globalThis.matchMedia = () => ({ matches: false });
class TextEncoder { encode(s) { const u = unescape(encodeURIComponent(s)); return Uint8Array.from(u, (c) => c.charCodeAt(0)); } }
const document = { querySelectorAll: () => [], querySelector: () => null, fonts: { load: async () => [] }, documentElement: { lang: "th", style: { setProperty() {} } } };
"""


def js(*files: str) -> Callable[[str], Any]:
    """Run these scripts; returns a function that evaluates an expression and gives back its value."""
    scripts = {f: (WEB / f).read_text("utf-8").replace('"use strict";', "", 1) for f in files}
    try:
        if os.environ.get("KHUBIN_TEST_CHROME"):
            raise ImportError
        import gi
        gi.require_version("JavaScriptCore", "4.1")
        from gi.repository import JavaScriptCore
    except (ImportError, ValueError):
        return _in_chrome(scripts)
    return _in_webkit(JavaScriptCore.Context(), scripts)


def _in_webkit(ctx: Any, scripts: dict[str, str]) -> Callable[[str], Any]:
    ctx.evaluate(STUBS, -1)
    for f, text in scripts.items():
        ctx.evaluate(text, -1)
        assert ctx.get_exception() is None, f"{f}: {ctx.get_exception().report()}"

    def ask(code: str) -> Any:
        out = ctx.evaluate(f"JSON.stringify({code})", -1)
        assert ctx.get_exception() is None, ctx.get_exception().report()
        return json.loads(out.to_string())

    return ask


@functools.cache
def _chrome() -> Any:
    playwright = pytest.importorskip("playwright.sync_api", reason="neither WebKitGTK nor Playwright for Python is installed")
    p = playwright.sync_playwright().start()
    atexit.register(p.stop)
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    return p.chromium.launch(executable_path=shutil.which("google-chrome"), env=env)


def _in_chrome(scripts: dict[str, str]) -> Callable[[str], Any]:
    page = _chrome().new_page()
    for text in scripts.values():
        page.add_script_tag(content=text)
    return lambda code: json.loads(page.evaluate(f"JSON.stringify({code})"))
