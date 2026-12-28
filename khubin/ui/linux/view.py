"""One of our pages in a WebKitGTK view."""
from __future__ import annotations

from typing import Callable

from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2

from ..page import POLICY, SCHEME, address, served
from ..system import INK

# What a right click on a text field may offer; the rest of WebKit's menu is for web browsers.
EDITING = {WebKit2.ContextMenuAction.CUT, WebKit2.ContextMenuAction.COPY, WebKit2.ContextMenuAction.PASTE,
           WebKit2.ContextMenuAction.SELECT_ALL, WebKit2.ContextMenuAction.INPUT_METHODS}


def _serve(request: WebKit2.URISchemeRequest) -> None:
    file = served(request.get_path())
    if file is None:
        request.finish_error(GLib.Error.new_literal(Gio.io_error_quark(), "not found", Gio.IOErrorEnum.NOT_FOUND))
        return
    request.finish(Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(file.data)), len(file.data), file.type)


_context: WebKit2.WebContext | None = None


def _shared_context() -> WebKit2.WebContext:
    global _context
    if _context is None:
        _context = WebKit2.WebContext.new_ephemeral()       # no cookies, no cache, no history
        _context.set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)
        _context.set_spell_checking_enabled(False)
        _context.register_uri_scheme(SCHEME, _serve)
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


class View:
    def __init__(self, name: str, heard: Callable[[str], None], died: Callable[[str], None], *, exact: bool = False, ink: bool = False):
        self._address, self._heard, self._died = address(name), heard, died
        content = WebKit2.UserContentManager()
        content.connect("script-message-received::khubin", self._on_message)
        content.register_script_message_handler("khubin")
        w = self.widget = WebKit2.WebView(web_context=_shared_context(), user_content_manager=content, settings=_settings(),
                                          default_content_security_policy=POLICY)
        colour = Gdk.RGBA(0, 0, 0, 0)
        if ink:
            colour.parse(INK)
        w.set_background_color(colour)
        w.connect("decide-policy", self._on_policy)
        w.connect("context-menu", self._on_menu)
        w.connect("web-process-terminated", self._on_crash)
        w.connect("permission-request", lambda _v, r: r.deny() or True)
        if exact:
            text = Gtk.Settings.get_default()
            text.connect("notify::gtk-xft-dpi", self._keep_size)
            self._keep_size(text)

    def load(self) -> None:
        self.widget.load_uri(self._address)

    def tell(self, message: str) -> None:
        self.widget.call_async_javascript_function(
            "T.receive(message)", -1, GLib.Variant("a{sv}", {"message": GLib.Variant("s", message)}), None, None, None, None)

    def close(self) -> None:
        self.widget.destroy()

    def _keep_size(self, text: Gtk.Settings, *_: object) -> None:
        """When the person wants larger text in GNOME, WebKit enlarges the whole page. This takes it back."""
        if (dpi := text.get_property("gtk-xft-dpi")) > 0:
            self.widget.set_zoom_level(96 * 1024 / dpi)

    def _on_message(self, _manager: WebKit2.UserContentManager, result: WebKit2.JavascriptResult) -> None:
        self._heard(result.get_js_value().to_string())

    def _on_policy(self, _view: WebKit2.WebView, decision: WebKit2.PolicyDecision, kind: WebKit2.PolicyDecisionType) -> bool:
        if kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            action = decision.get_navigation_action()
            if action.get_request().get_uri() == self._address:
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
        self._died(reason.value_nick)
