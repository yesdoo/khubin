"""One of our web pages in a WebKit view, and the messages between it and Python.

The pages come from the folder web/ through a scheme of our own, so there is no port and no network. They may load
nothing else, go nowhere else and store nothing. Text always travels as data (JSON in an argument), never as part of a
script.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2  # noqa: E402

WEB = Path(__file__).resolve().parent / "web"
HOME = "tandem://ui/"
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".woff2": "font/woff2"}
POLICY = "default-src 'none'; script-src tandem:; style-src tandem:; font-src tandem:; base-uri 'none'; form-action 'none'"
# What a right click on a text field may offer; the rest of WebKit's menu is for web browsers.
EDITING = {WebKit2.ContextMenuAction.CUT, WebKit2.ContextMenuAction.COPY, WebKit2.ContextMenuAction.PASTE,
           WebKit2.ContextMenuAction.SELECT_ALL, WebKit2.ContextMenuAction.INPUT_METHODS}


def _log(text: str) -> None:
    print(f"ui: {text}", file=sys.stderr, flush=True)


def _serve(request: WebKit2.URISchemeRequest) -> None:
    name = request.get_path().lstrip("/")
    # Compared with what is there instead of joined to a path, so that nothing outside web/ can be asked for.
    file = next((f for f in WEB.rglob("*") if f.is_file() and f.relative_to(WEB).as_posix() == name), None)
    if file is None or file.suffix not in TYPES:
        _log(f"a page asked for {name!r}, which is not there")
        request.finish_error(GLib.Error.new_literal(Gio.io_error_quark(), "not found", Gio.IOErrorEnum.NOT_FOUND))
        return
    data = file.read_bytes()
    request.finish(Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data)), len(data), TYPES[file.suffix])


_context: WebKit2.WebContext | None = None


def _shared_context() -> WebKit2.WebContext:
    global _context
    if _context is None:
        _context = WebKit2.WebContext.new_ephemeral()       # no cookies, no cache, no history
        _context.set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)
        _context.set_spell_checking_enabled(False)
        _context.register_uri_scheme("tandem", _serve)
    return _context


def _settings() -> WebKit2.Settings:
    s = WebKit2.Settings()
    # Painted by the processor: our pages change little at a time, and it works the same on every graphics driver.
    s.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
    for name in ("enable_html5_local_storage", "enable_html5_database", "enable_page_cache", "enable_webgl", "enable_webaudio",
                 "enable_media", "enable_media_stream", "enable_developer_extras", "enable_back_forward_navigation_gestures",
                 "javascript_can_open_windows_automatically", "javascript_can_access_clipboard",
                 "allow_file_access_from_file_urls", "allow_universal_access_from_file_urls"):
        s.set_property(name.replace("_", "-"), False)
    return s


class Page:
    """`receive(name, data)` is called for every message of the page; `lost()` when it had to be loaded again. `exact`: places
    in this page are places on the screen, so nothing may enlarge it."""

    def __init__(self, name: str, receive: Callable[[str, dict], None], lost: Callable[[], None],
                 colour: Gdk.RGBA = Gdk.RGBA(0, 0, 0, 0), exact: bool = False):
        self.name, self._receive, self._lost = name, receive, lost
        self._waiting: list[str] | None = []                # messages for a page that is still loading
        self._crashes = 0
        content = WebKit2.UserContentManager()
        content.connect("script-message-received::tandem", self._on_message)
        content.register_script_message_handler("tandem")
        self.view = WebKit2.WebView(web_context=_shared_context(), user_content_manager=content, settings=_settings(),
                                    default_content_security_policy=POLICY)
        self.view.set_background_color(colour)
        self.view.connect("decide-policy", self._on_policy)
        self.view.connect("context-menu", self._on_menu)
        self.view.connect("web-process-terminated", self._on_crash)
        self.view.connect("permission-request", lambda _v, r: r.deny() or True)
        if exact:
            text = Gtk.Settings.get_default()
            text.connect("notify::gtk-xft-dpi", self._keep_size)
            self._keep_size(text)
        self.view.load_uri(HOME + name + ".html")

    def _keep_size(self, text: Gtk.Settings, *_: object) -> None:
        """When the person wants larger text in GNOME, WebKit enlarges the whole page. This takes it back."""
        if (dpi := text.get_property("gtk-xft-dpi")) > 0:
            self.view.set_zoom_level(96 * 1024 / dpi)

    def send(self, event: str, /, **p: Any) -> None:
        text = json.dumps({"e": event, "p": p}, ensure_ascii=False)
        if self._waiting is not None:
            self._waiting.append(text)
        else:
            self._pass(text)

    def _pass(self, text: str) -> None:
        self.view.call_async_javascript_function(
            "T.receive(message)", -1, GLib.Variant("a{sv}", {"message": GLib.Variant("s", text)}), None, None, None, None)

    def _on_message(self, _manager: WebKit2.UserContentManager, result: WebKit2.JavascriptResult) -> None:
        try:
            m = json.loads(result.get_js_value().to_string())
            event, p = m["e"], m.get("p") or {}
        except (ValueError, KeyError, TypeError) as e:
            _log(f"{self.name}: a message nobody understands: {e}")
            return
        if event == "ready":
            waiting, self._waiting = self._waiting or [], None
            for text in waiting:
                self._pass(text)
        elif event == "problem":
            _log(f"{self.name}: {p.get('text')}")
            return
        self._receive(event, p)

    def _on_policy(self, _view: WebKit2.WebView, decision: WebKit2.PolicyDecision, kind: WebKit2.PolicyDecisionType) -> bool:
        """Our own page and nothing else: no links, no new windows, no file dropped onto it."""
        if kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            action = decision.get_navigation_action()
            if action.get_request().get_uri() == HOME + self.name + ".html":
                return False
        elif kind == WebKit2.PolicyDecisionType.RESPONSE:
            return False
        decision.ignore()
        return True

    @staticmethod
    def _on_menu(_view: WebKit2.WebView, menu: WebKit2.ContextMenu, _event: Gdk.Event, hit: WebKit2.HitTestResult) -> bool:
        if not hit.context_is_editable() and not hit.context_is_selection():
            return True                                     # no menu
        for item in menu.get_items():
            if item.get_stock_action() not in EDITING:
                menu.remove(item)
        return menu.get_n_items() == 0

    def _on_crash(self, _view: WebKit2.WebView, reason: WebKit2.WebProcessTerminationReason) -> None:
        """WebKit runs the page in a process of its own. If that dies, load the page again and tell it everything."""
        self._crashes += 1
        _log(f"{self.name}: the page's process ended ({reason.value_nick}), attempt {self._crashes}")
        self._waiting = []
        if self._crashes > 3:                               # the core starts a fresh ui
            _log("the page does not stay alive")
            os._exit(1)                                     # see __main__.py
        GLib.timeout_add_seconds(60, self._forgive)
        self.view.load_uri(HOME + self.name + ".html")
        self._lost()

    def _forgive(self) -> bool:
        self._crashes = max(0, self._crashes - 1)
        return False
