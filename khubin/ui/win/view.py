"""One of our pages in a WebView2.

"Windowed hosting": it puts windows of its own, of the process msedgewebview2.exe, into ours, and they take the mouse and the keyboard by
themselves. The other way, "visual hosting", would have us pass on every movement of the mouse, and leaves an invisible window on the screen that
swallows clicks. Its answers come through the message loop, so a view may be asked for things that have to wait until it is there.
"""
from __future__ import annotations

import time
from typing import Any, Callable
from urllib.parse import unquote, urlsplit

from ..page import policy, served
from ..system import INK, log
from . import win32 as w
from .com import COLOR, RECT, Com, ComError
from .webview2 import Runtime, give_up, handler

HOST = "https://khubin.example"             # .example belongs to nobody (RFC 6761), and nothing asks the network for it: we answer
# Sandboxed: a page without an origin has no cookies and no storage, and can open and go nowhere. Fonts then count as those of a stranger.
HEADERS = f"Content-Security-Policy: {policy(HOST)}; sandbox allow-scripts\r\nAccess-Control-Allow-Origin: *\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff"
CLEAR = COLOR(0, 0, 0, 0)                   # nothing between this and opaque is allowed
DARK, PERMISSION_DENIED, EVERY_KIND = 2, 2, 0       # COREWEBVIEW2_PREFERRED_COLOR_SCHEME_, _PERMISSION_STATE_, _WEB_RESOURCE_CONTEXT_
BROWSER_GONE, PAGE_GONE, PAGE_HANGS = 0, 1, 2       # COREWEBVIEW2_PROCESS_FAILED_KIND_
NEVER = 90_000                              # ms after which a page will not come any more. The first start of all takes 10 s on a fresh computer
# What a right click on a text field may offer; the rest of the menu is for web browsers. The names are the same in every language.
EDITING = {"undo", "redo", "cut", "copy", "paste", "pasteAndMatchStyle", "pasteAsPlainText", "selectAll"}
# What our pages do not need. Settings3 is F5, Ctrl+P, Ctrl+F, F12 and the like; copy, paste and undo stay. Settings8 is SmartScreen, which
# would ask Microsoft about every address.
OFF = {
    "ICoreWebView2Settings": "AreDefaultScriptDialogsEnabled IsStatusBarEnabled AreDevToolsEnabled AreHostObjectsAllowed IsZoomControlEnabled "
                             "IsBuiltInErrorPageEnabled",
    "ICoreWebView2Settings3": "AreBrowserAcceleratorKeysEnabled",
    "ICoreWebView2Settings4": "IsPasswordAutosaveEnabled IsGeneralAutofillEnabled",
    "ICoreWebView2Settings5": "IsPinchZoomEnabled",
    "ICoreWebView2Settings6": "IsSwipeNavigationEnabled",
    "ICoreWebView2Settings8": "IsReputationCheckingRequired",
}


unknown: set[str] = set()                   # what the log has said already


def colour(hex_: str) -> COLOR:
    return COLOR(255, *(int(hex_[i:i + 2], 16) for i in (1, 3, 5)))


def if_there(thing: Com, interface: str, act: Callable[[Com], Any]) -> None:
    """A wish that a runtime does not know or refuses is no reason to show nothing at all."""
    if newer := thing.as_(interface):
        with newer:
            try:
                act(newer)
            except ComError as e:
                log(str(e))
    elif interface not in unknown:
        unknown.add(interface)
        log(f"this WebView2 does not know {interface}")


class View:
    runtime: Runtime                        # the Kit brings it along
    all: set[View] = set()                  # those that are still open

    def __init__(self, name: str, heard: Callable[[str], None], died: Callable[[str], None], *, exact: bool = False, ink: bool = False):
        self.name, self._heard, self._died, self._exact = name, heard, died, exact
        self._address = f"{HOST}/{name}.html"
        self._colour = colour(INK) if ink else CLEAR
        self._window, self._size, self._scale, self._shown = 0, (0, 0), 1.0, False
        self._wanted = self._closed = self._speaks = False      # speaks: the page has said something since it was loaded
        self._hung = 0.0
        self._controller: Com | None = None
        self._view: Com | None = None
        View.all.add(self)

    def load(self) -> None:
        self._wanted, self._speaks = True, False
        self.runtime.after(NEVER, self._did_it_come)
        if self._view:
            self._view.Navigate(self._address)

    def tell(self, message: str) -> None:
        if self._view:
            self._view.PostWebMessageAsString(message)

    def close(self) -> None:
        self._closed = True
        View.all.discard(self)
        if self._controller:
            self._controller.Close()
            for thing in filter(None, (self._view, self._controller)):
                thing.release()
        self._view = self._controller = None

    # ---- for the window around it

    def into(self, window: int) -> None:
        """Only now it can be made."""
        self._window = window
        self.runtime.when_ready(self._create)

    def resize(self, width: int, height: int, scale: float) -> None:
        """In px. scale: how many of them are a css px, for a page in which nothing may enlarge that."""
        self._size, self._scale = (width, height), scale
        if self._controller:
            if self._exact and (third := self._controller.as_("ICoreWebView2Controller3")):
                with third:
                    # Only one side may set the scale. By itself WebView2 would also add the text size that is set in Windows.
                    third.put_ShouldDetectMonitorScaleChanges(False)
                    third.put_RasterizationScale(float(scale))
            self._controller.put_Bounds(RECT(0, 0, width, height))

    def show(self, on: bool) -> None:
        """A page that nobody sees paints nothing, and its timers become slower. It goes on hearing and answering."""
        if on != self._shown:
            self._shown = on
            if self._controller:
                self._controller.put_IsVisible(on)

    def moved(self) -> None:
        """The menus of the page, the list of an input method and screen readers go by where our window is."""
        if self._controller:
            self._controller.NotifyParentWindowPositionChanged()

    def focus(self) -> None:
        """Our window has the keyboard. This gives it to the page."""
        if self._controller:
            try:
                self._controller.MoveFocus(0)
            except ComError as e:                           # the window went away meanwhile
                log(f"{self.name}: {e}")

    def paint(self, colour_: COLOR) -> bool:
        """What lies behind the page. False when there is nothing yet that could be painted."""
        if self._controller:
            if_there(self._controller, "ICoreWebView2Controller2", lambda x: x.put_DefaultBackgroundColor(colour_))
        return bool(self._controller)

    # ---- making it

    def _create(self, env: Com) -> None:
        if self._closed:
            return
        try:
            with env.as_("ICoreWebView2Environment10") as newer, Com(newer.CreateCoreWebView2ControllerOptions(), "ICoreWebView2ControllerOptions") as options:
                options.put_IsInPrivateModeEnabled(True)
                if_there(options, "ICoreWebView2ControllerOptions3", lambda x: x.put_DefaultBackgroundColor(self._colour))      # else it would flash white
                newer.CreateCoreWebView2ControllerWithOptions(self._window, options, handler("ControllerCompleted", self._created))
        except ComError as e:
            give_up(f"{self.name}: {e}")

    def _created(self, hr: int, pointer: int | None) -> None:
        if hr < 0 or not pointer:
            return give_up(f"{self.name}: no web view: 0x{hr & 0xFFFFFFFF:08X}")
        self._controller = Com(pointer, "ICoreWebView2Controller").keep()
        if self._closed:
            return self.close()
        try:
            self._set_up(self._controller)
        except ComError as e:
            give_up(f"{self.name}: {e}")

    def _set_up(self, c: Com) -> None:
        self._view = v = Com(c.get_CoreWebView2(), "ICoreWebView2")
        if_there(c, "ICoreWebView2Controller2", lambda x: x.put_DefaultBackgroundColor(self._colour))
        if_there(c, "ICoreWebView2Controller4", lambda x: x.put_AllowExternalDrop(False))
        with Com(v.get_Settings(), "ICoreWebView2Settings") as settings:
            for interface, names in OFF.items():
                for name in names.split():
                    if_there(settings, interface, lambda newer, put="put_" + name: getattr(newer, put)(False))
        if_there(v, "ICoreWebView2_13", self._dark)
        v.AddWebResourceRequestedFilter(HOST + "/*", EVERY_KIND)
        v.add_WebResourceRequested(handler("WebResourceRequested", self._on_request))
        v.add_WebMessageReceived(handler("WebMessageReceived", self._on_message))
        v.add_NavigationStarting(handler("NavigationStarting", self._on_navigation))
        v.add_FrameNavigationStarting(handler("NavigationStarting", lambda args: args.put_Cancel(True)))
        v.add_NewWindowRequested(handler("NewWindowRequested", lambda args: args.put_Handled(True)))
        v.add_PermissionRequested(handler("PermissionRequested", lambda args: args.put_State(PERMISSION_DENIED)))
        v.add_ProcessFailed(handler("ProcessFailed", self._on_failure))
        if_there(v, "ICoreWebView2_4", lambda x: x.add_DownloadStarting(handler("DownloadStarting", lambda args: args.put_Cancel(True))))
        if_there(v, "ICoreWebView2_11", lambda x: x.add_ContextMenuRequested(handler("ContextMenuRequested", self._on_menu)))
        self.resize(*self._size, self._scale)
        c.put_IsVisible(self._shown)
        if self._wanted:
            v.Navigate(self._address)

    @staticmethod
    def _dark(view: Com) -> None:
        """Menus and scroll bars like our own colours."""
        with Com(view.get_Profile(), "ICoreWebView2Profile") as profile:
            profile.put_PreferredColorScheme(DARK)

    # ---- what the browser asks and tells

    def _on_request(self, args: Com) -> None:
        with Com(args.get_Request(), "ICoreWebView2WebResourceRequest") as request:
            file = served(unquote(urlsplit(request.get_Uri()).path))
        data, status, kind = (file.data, 200, file.type) if file else (b"", 404, "text/plain")
        stream = w.SHCreateMemStream(data, len(data))
        try:
            answer = self.runtime.environment.CreateWebResourceResponse(stream, status, "OK" if file else "Not Found", f"Content-Type: {kind}; charset=utf-8\r\n{HEADERS}")
        finally:
            if stream:
                Com(stream, "IStream").release()
        with Com(answer, "ICoreWebView2WebResourceResponse") as response:
            args.put_Response(response)

    def _on_message(self, args: Com) -> None:
        if args.get_Source() != self._address:
            return log(f"{self.name}: a message of somebody else")
        if not self._speaks and w.GetForegroundWindow() == self._window:
            self.runtime.soon(self.focus)       # our window has got the keyboard before there was a page to pass it on to
        self._speaks = True
        try:
            text = args.TryGetWebMessageAsString()
        except ComError as e:
            return log(f"{self.name}: a message that is no text: {e}")
        if not self._closed:
            self._heard(text)

    def _on_navigation(self, args: Com) -> None:
        if args.get_Uri() != self._address:
            args.put_Cancel(True)

    @staticmethod
    def _on_menu(args: Com) -> None:
        with Com(args.get_ContextMenuTarget(), "ICoreWebView2ContextMenuTarget") as at:
            if not at.get_IsEditable() and not at.get_HasSelection():
                return args.put_Handled(True)               # no menu
        with Com(args.get_MenuItems(), "ICoreWebView2ContextMenuItemCollection") as items:
            left = 0
            for i in reversed(range(items.get_Count())):
                with Com(items.GetValueAtIndex(i), "ICoreWebView2ContextMenuItem") as item:
                    wanted = item.get_Name() in EDITING
                if wanted:
                    left += 1
                else:                                       # separators go too: without the rest they would stand side by side
                    items.RemoveValueAtIndex(i)
            if not left:
                args.put_Handled(True)

    def _on_failure(self, args: Com) -> None:
        """The browser runs in several processes. Most of them come back by themselves."""
        kind = args.get_ProcessFailedKind()
        if kind == BROWSER_GONE:                            # and every page with it
            give_up(f"{self.name}: the browser has ended")
        elif kind == PAGE_GONE:
            self.runtime.soon(self._gone)                   # not from within the browser's own call
        elif kind == PAGE_HANGS:                            # said again every few seconds as long as it hangs
            if time.monotonic() - self._hung < 15:
                give_up(f"{self.name}: the page hangs")
            self._hung = time.monotonic()
        else:
            log(f"{self.name}: a process of the browser has ended, kind {kind}")

    def _gone(self) -> None:
        if not self._closed:
            self._died("it crashed")

    def _did_it_come(self) -> None:
        """A file that is missing, a virus scanner that holds one back: the browser runs, and nothing comes."""
        if not self._closed and self._window and not self._speaks:
            give_up(f"{self.name}: the page does not come")
