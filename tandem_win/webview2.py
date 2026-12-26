"""One of our web pages in a WebView2, and the messages between it and Python. The Windows twin of tandem/ui/bridge.py.

WebView2 is the browser engine that Windows brings along. Our pages come from the folder web/ under a made-up address, so there is
no port and no network. They may load nothing else, go nowhere else and store nothing. Text always travels as data, never as part
of a script.

"Windowed hosting": WebView2 puts windows of its own (of the process msedgewebview2.exe) into ours, and they take the mouse and the
keyboard by themselves. The other way, "visual hosting", would have us pass on every movement of the mouse, and it leaves an
invisible window on the screen that swallows clicks on the desktop.
"""
from __future__ import annotations

import ctypes as C
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable

from . import com
from .com import COLOR, RECT, Com, ComError, Handler

HOST = "tandem.example"                     # .example belongs to nobody (RFC 6761). With .local every start would wait for the network
HOME = f"https://{HOST}/"
CLEAR, INK = COLOR(0, 0, 0, 0), COLOR(255, 0x12, 0x15, 0x1C)       # nothing between fully clear and opaque is allowed
DARK = 2                                    # COREWEBVIEW2_PREFERRED_COLOR_SCHEME_DARK
DENY = 0                                    # COREWEBVIEW2_HOST_RESOURCE_ACCESS_KIND_DENY: no other page may load anything of ours
PERMISSION_DENIED = 2                       # COREWEBVIEW2_PERMISSION_STATE_DENY
BROWSER_GONE, PAGE_GONE, PAGE_HANGS = 0, 1, 2       # COREWEBVIEW2_PROCESS_FAILED_KIND_...
# What a right click on a text field may offer; the rest of the menu is for web browsers. The names are the same in every language.
EDITING = {"undo", "redo", "cut", "copy", "paste", "pasteAndMatchStyle", "pasteAsPlainText", "selectAll"}
# What our pages do not need. Settings3 is F5, Ctrl+P, Ctrl+F, F12 and the like; copy, paste and undo stay. Settings8 is
# SmartScreen, which would look up every address, and ours are nobody's business.
OFF = {
    "ICoreWebView2Settings": "AreDefaultScriptDialogsEnabled IsStatusBarEnabled AreDevToolsEnabled AreHostObjectsAllowed IsZoomControlEnabled "
                             "IsBuiltInErrorPageEnabled",
    "ICoreWebView2Settings3": "AreBrowserAcceleratorKeysEnabled",
    "ICoreWebView2Settings4": "IsPasswordAutosaveEnabled IsGeneralAutofillEnabled",
    "ICoreWebView2Settings5": "IsPinchZoomEnabled",
    "ICoreWebView2Settings6": "IsSwipeNavigationEnabled",
    "ICoreWebView2Settings8": "IsReputationCheckingRequired",
}

# Place in the table of functions, name, what it takes and (>) what it gives, see com.KINDS. Taken from WebView2.h of the SDK
# 1.0.4443.33 and compared with it by tests/test_webview2.py. Interfaces with a number are newer: ask for them with as_().
com.INTERFACES |= com.read_table("""
ICoreWebView2Environment b96d755e-0319-4e92-a296-23436f46a1fc
     5 get_BrowserVersionString >s
ICoreWebView2Environment10 ee0eb9df-6f12-46ce-b53f-3f47b9c928e0
    20 CreateCoreWebView2ControllerOptions >p
    21 CreateCoreWebView2ControllerWithOptions ppp
ICoreWebView2ControllerOptions 12aae616-8ccb-44ec-bcb3-eb1831881635
     6 put_IsInPrivateModeEnabled b
ICoreWebView2ControllerOptions3 b32b191a-8998-57ca-b7cb-e04617e4ce4a
    10 put_DefaultBackgroundColor C
ICoreWebView2Controller 4d00c0d1-9434-4eb6-8078-8697a560334f
     4 put_IsVisible b
     6 put_Bounds R
    12 MoveFocus i
    23 NotifyParentWindowPositionChanged
    24 Close
    25 get_CoreWebView2 >p
ICoreWebView2Controller2 c979903e-d4ca-4228-92eb-47ee3fa96eab
    27 put_DefaultBackgroundColor C
ICoreWebView2Controller3 f9614724-5d2b-41dc-aef7-73d62b51543b
    29 put_RasterizationScale d
    31 put_ShouldDetectMonitorScaleChanges b
ICoreWebView2Controller4 97d418d5-a426-4e49-a151-e1a10f327d9e
    37 put_AllowExternalDrop b
ICoreWebView2 76eceacb-0462-4d94-ac83-423a6793775e
     3 get_Settings >p
     5 Navigate s
     7 add_NavigationStarting p >q
    17 add_FrameNavigationStarting p >q
    23 add_PermissionRequested p >q
    25 add_ProcessFailed p >q
    33 PostWebMessageAsString s
    34 add_WebMessageReceived p >q
    44 add_NewWindowRequested p >q
ICoreWebView2_3 a0d6df20-3b92-416d-aa0c-437a9c727857
    71 SetVirtualHostNameToFolderMapping ssi
ICoreWebView2_4 20d02d59-6df2-42dc-bd06-f98a694b1302
    75 add_DownloadStarting p >q
ICoreWebView2_11 0be78e56-c193-4051-b943-23b460c08bdb
   100 add_ContextMenuRequested p >q
ICoreWebView2_13 f75f09a8-667e-4983-88d6-c8773f315e84
   105 get_Profile >p
ICoreWebView2Profile 79110ad3-cd5d-4373-8bc3-c60658f17a5f
     9 put_PreferredColorScheme i
ICoreWebView2Settings e562e4f0-d7fa-43ac-8d71-c05150499f00
     8 put_AreDefaultScriptDialogsEnabled b
    10 put_IsStatusBarEnabled b
    12 put_AreDevToolsEnabled b
    16 put_AreHostObjectsAllowed b
    18 put_IsZoomControlEnabled b
    20 put_IsBuiltInErrorPageEnabled b
ICoreWebView2Settings3 fdb5ab74-af33-4854-84f0-0a631deb5eba
    24 put_AreBrowserAcceleratorKeysEnabled b
ICoreWebView2Settings4 cb56846c-4168-4d53-b04f-03b6d6796ff2
    26 put_IsPasswordAutosaveEnabled b
    28 put_IsGeneralAutofillEnabled b
ICoreWebView2Settings5 183e7052-1d03-43a0-ab99-98e043b66b39
    30 put_IsPinchZoomEnabled b
ICoreWebView2Settings6 11cb3acd-9bc8-43b8-83bf-f40753714f87
    32 put_IsSwipeNavigationEnabled b
ICoreWebView2Settings8 9e6b0e8f-86ad-4e81-8147-a9b5edb68650
    36 put_IsReputationCheckingRequired b
ICoreWebView2WebMessageReceivedEventArgs 0f99a40c-e962-4207-9e92-e3d542eff849
     3 get_Source >s
     5 TryGetWebMessageAsString >s
ICoreWebView2NavigationStartingEventArgs 5b495469-e119-438a-9b18-7604f25f2e49
     3 get_Uri >s
     8 put_Cancel b
ICoreWebView2NewWindowRequestedEventArgs 34acb11c-fc37-4418-9132-f9c21d1eafb9
     6 put_Handled b
ICoreWebView2PermissionRequestedEventArgs 973ae2ef-ff18-4894-8fb2-3c758f046810
     7 put_State i
ICoreWebView2ProcessFailedEventArgs 8155a9a4-1474-4a86-8cae-151b0fa6b8ca
     3 get_ProcessFailedKind >i
ICoreWebView2ProcessFailedEventArgs2 4dab9422-46fa-4c3e-a5d2-41d2071d3680
     4 get_Reason >i
     5 get_ExitCode >i
ICoreWebView2ContextMenuRequestedEventArgs a1d309ee-c03f-11eb-8529-0242ac130003
     3 get_MenuItems >p
     4 get_ContextMenuTarget >p
     8 put_Handled b
ICoreWebView2ContextMenuTarget b8611d99-eed6-4f3f-902c-a198502ad472
     4 get_IsEditable >b
    14 get_HasSelection >b
ICoreWebView2ContextMenuItemCollection f562a2f5-c415-45cf-b909-d4b7c1e276d3
     3 get_Count >u
     4 GetValueAtIndex u >p
     5 RemoveValueAtIndex u
ICoreWebView2ContextMenuItem 7aed49e3-a93f-497a-811c-749c6b6b6c65
     3 get_Name >s
ICoreWebView2DownloadStartingEventArgs e99bbe21-43e9-4544-a732-282764eafa60
     5 put_Cancel b
""")

# What we give to WebView2 so that it can call us: the id, what Invoke is given (see com.Handler), and what the args are.
HANDLERS = {
    "EnvironmentCompleted": ("4e8a3389-c9d8-4bd2-b6b5-124fee6cc14d", "ip", ""),
    "ControllerCompleted": ("6c4819f3-c9b7-4260-8127-c9f5bde7f68c", "ip", ""),
    "WebMessageReceived": ("57213f19-00e6-49fa-8e07-898ea01ecbd2", "pp", "ICoreWebView2WebMessageReceivedEventArgs"),
    "NavigationStarting": ("9adbe429-f36d-432b-9ddc-f8881fbd76e3", "pp", "ICoreWebView2NavigationStartingEventArgs"),
    "NewWindowRequested": ("d4c185fe-c81c-4989-97af-2d3fa7ab5651", "pp", "ICoreWebView2NewWindowRequestedEventArgs"),
    "PermissionRequested": ("15e1c6a3-c72a-4df3-91d7-d097fbec6bfd", "pp", "ICoreWebView2PermissionRequestedEventArgs"),
    "ProcessFailed": ("79e0aea4-990b-42d9-aa1d-0fcc2e5bc7f1", "pp", "ICoreWebView2ProcessFailedEventArgs"),
    "ContextMenuRequested": ("04d3fe1d-ab87-42fb-a898-da241d35b63c", "pp", "ICoreWebView2ContextMenuRequestedEventArgs"),
    "DownloadStarting": ("efedc989-c396-41ca-83f7-07f845a55724", "pp", "ICoreWebView2DownloadStartingEventArgs"),
}


def handler(name: str, act: Callable[..., None]) -> Handler:
    iid, shape, args = HANDLERS[name]
    return Handler(iid, shape, act, args)


def _log(text: str) -> None:
    print(f"ui: {text}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- the runtime


class Runtime:
    """The one environment that all our pages share: together they need one browser process instead of three.

    loader: Microsoft's small WebView2Loader.dll, which may be shipped along (BSD licence, one for each processor). It finds the
    runtime that Windows keeps up to date. folder: where the runtime keeps its caches; it must be ours alone and on this disk."""

    def __init__(self, loader: Any, folder: Path, web: Path):
        self.loader, self.folder, self.web = loader, folder, web
        self.environment: Com | None = None
        self._waiting: list[Callable[[Com], None]] | None = None

    def version(self) -> str:
        """Of the runtime on this computer, "" when there is none."""
        out = C.c_void_p()
        if self.loader.GetAvailableCoreWebView2BrowserVersionString(None, C.byref(out)) < 0 or not out.value:
            return ""
        try:
            return com.read_wide(out.value)
        finally:
            com.free(out.value)

    def when_ready(self, act: Callable[[Com], None]) -> None:
        if self.environment:
            return act(self.environment)
        if self._waiting is not None:
            return self._waiting.append(act)
        self._waiting = [act]
        self.folder.mkdir(parents=True, exist_ok=True)
        folder = com.wide(str(self.folder))
        hr = self.loader.CreateCoreWebView2EnvironmentWithOptions(None, folder, None, handler("EnvironmentCompleted", self._made).pointer)
        if hr < 0:
            raise ComError(hr, "CreateCoreWebView2EnvironmentWithOptions")

    def _made(self, hr: int, pointer: int | None) -> None:
        if hr < 0 or not pointer:
            _log(f"WebView2 does not start: 0x{hr & 0xFFFFFFFF:08X}")
            os._exit(1)                                     # the core tries again and then tells the person
        with Com(pointer, "ICoreWebView2Environment") as plain:
            plain.keep()
            _log(f"WebView2 {plain.get_BrowserVersionString()}")
            env = plain.as_("ICoreWebView2Environment10")   # since runtime 101, spring 2022
        if env is None:
            _log("this WebView2 runtime is too old")
            os._exit(1)
        self.environment = env
        waiting, self._waiting = self._waiting or [], None
        for act in waiting:
            act(env)


# ---------------------------------------------------------------- a page


class Page:
    """`receive(name, data)` is called for every message of the page; `lost()` when it had to be loaded again. `exact`: places
    in this page are places on the screen, so nothing may enlarge it, not even the text size that is set in Windows.

    parent: our window. It has to say how large the page is (resize) and whether it can be seen (show)."""

    def __init__(self, name: str, runtime: Runtime, parent: int, receive: Callable[[str, dict], None], lost: Callable[[], None],
                 later: Callable[[Callable[[], None]], None], colour: COLOR = CLEAR, exact: bool = False):
        self.name, self._runtime, self._parent, self._receive, self._lost, self._later = name, runtime, parent, receive, lost, later
        self._colour, self._exact = colour, exact
        self._waiting: list[str] | None = []                # messages for a page that is still loading
        self._crashes: list[float] = []                     # when
        self._hung = 0.0
        self._size, self._scale, self._shown, self._closed = (0, 0), 1.0, False, False
        self.controller: Com | None = None
        self.view: Com | None = None
        runtime.when_ready(self._create)

    # ---- for the window

    def resize(self, width: int, height: int, scale: float) -> None:
        """In real pixels. One of our css px is `scale` of them."""
        self._size, self._scale = (width, height), scale
        if self.controller:
            if self._exact and (third := self.controller.as_("ICoreWebView2Controller3")):
                with third:
                    # Only one side may set the scale, or the picture ends up with a wrong one.
                    third.put_ShouldDetectMonitorScaleChanges(False)
                    third.put_RasterizationScale(float(scale))
            self.controller.put_Bounds(RECT(0, 0, width, height))

    def moved(self) -> None:
        """Our window is in another place now. The menus of the page, the list of an input method and screen readers go by that."""
        if self.controller:
            self.controller.NotifyParentWindowPositionChanged()

    def show(self, on: bool) -> None:
        """A page that nobody sees costs next to nothing: its timers slow down and nothing is painted."""
        self._shown = on
        if self.controller:
            self.controller.put_IsVisible(on)

    def focus(self) -> None:
        """The keyboard is ours already (our window is in front). This gives it to the page."""
        if self.controller:
            try:
                self.controller.MoveFocus(0)
            except ComError as e:                           # the window went away or is hidden
                _log(f"{self.name}: {e}")

    def close(self) -> None:
        self._closed = True
        if self.controller:
            self.controller.Close()
            for thing in filter(None, (self.view, self.controller)):
                thing.release()
        self.view = self.controller = None

    # ---- messages

    def send(self, event: str, /, **p: Any) -> None:
        text = json.dumps({"e": event, "p": p}, ensure_ascii=False)
        if self._waiting is not None:
            self._waiting.append(text)
        else:
            self._pass(text)

    def _pass(self, text: str) -> None:
        if self.view:
            self.view.PostWebMessageAsString(text)

    def _on_message(self, args: Com) -> None:
        if args.get_Source() != self._address():
            return _log(f"{self.name}: a message of somebody else")
        try:
            m = json.loads(args.TryGetWebMessageAsString())
            event, p = m["e"], m.get("p") or {}
        except (ValueError, KeyError, TypeError, ComError) as e:
            return _log(f"{self.name}: a message nobody understands: {e}")
        if event == "ready":
            waiting, self._waiting = self._waiting or [], None
            for text in waiting:
                self._pass(text)
        elif event == "problem":
            return _log(f"{self.name}: {p.get('text')}")
        self._receive(event, p)

    # ---- making it

    def _address(self) -> str:
        return HOME + self.name + ".html"

    def _create(self, env: Com) -> None:
        if self._closed:
            return
        with Com(env.CreateCoreWebView2ControllerOptions(), "ICoreWebView2ControllerOptions") as options:
            options.put_IsInPrivateModeEnabled(True)        # nothing of our pages is stored
            if third := options.as_("ICoreWebView2ControllerOptions3"):
                with third:                                 # from the first moment on, or it would flash white
                    third.put_DefaultBackgroundColor(self._colour)
            env.CreateCoreWebView2ControllerWithOptions(self._parent, options, handler("ControllerCompleted", self._created))

    def _created(self, hr: int, pointer: int | None) -> None:
        if hr < 0 or not pointer:
            _log(f"{self.name}: no web view: 0x{hr & 0xFFFFFFFF:08X}")
            os._exit(1)
        self.controller = c = Com(pointer, "ICoreWebView2Controller").keep()
        if self._closed:
            return self.close()
        self.view = v = Com(c.get_CoreWebView2(), "ICoreWebView2")
        for newer, set_ in (("ICoreWebView2Controller2", lambda x: x.put_DefaultBackgroundColor(self._colour)),
                            ("ICoreWebView2Controller4", lambda x: x.put_AllowExternalDrop(False))):
            self._if_there(c, newer, set_)
        self._settings(v)
        v.add_WebMessageReceived(handler("WebMessageReceived", self._on_message))
        v.add_NavigationStarting(handler("NavigationStarting", self._on_navigation))
        v.add_FrameNavigationStarting(handler("NavigationStarting", lambda args: args.put_Cancel(True)))
        v.add_NewWindowRequested(handler("NewWindowRequested", lambda args: args.put_Handled(True)))
        v.add_PermissionRequested(handler("PermissionRequested", lambda args: args.put_State(PERMISSION_DENIED)))
        v.add_ProcessFailed(handler("ProcessFailed", self._on_failure))
        self._if_there(v, "ICoreWebView2_4", lambda x: x.add_DownloadStarting(handler("DownloadStarting", lambda args: args.put_Cancel(True))))
        self._if_there(v, "ICoreWebView2_11", lambda x: x.add_ContextMenuRequested(handler("ContextMenuRequested", self._on_menu)))
        self._if_there(v, "ICoreWebView2_3", lambda x: x.SetVirtualHostNameToFolderMapping(HOST, str(self._runtime.web), DENY))
        self.resize(*self._size, self._scale)
        c.put_IsVisible(self._shown)
        v.Navigate(self._address())

    @staticmethod
    def _if_there(thing: Com, interface: str, act: Callable[[Com], None]) -> None:
        if newer := thing.as_(interface):
            with newer:
                act(newer)
        else:
            _log(f"this WebView2 runtime does not know {interface}")

    def _settings(self, view: Com) -> None:
        with Com(view.get_Settings(), "ICoreWebView2Settings") as settings:
            for interface, names in OFF.items():
                if newer := settings.as_(interface):
                    with newer:
                        for name in names.split():
                            getattr(newer, "put_" + name)(False)

        def dark(newer: Com) -> None:
            with Com(newer.get_Profile(), "ICoreWebView2Profile") as profile:
                profile.put_PreferredColorScheme(DARK)      # menus and scroll bars like our own colours
        self._if_there(view, "ICoreWebView2_13", dark)

    # ---- what the browser asks

    def _on_navigation(self, args: Com) -> None:
        """Our own page and nothing else: no links, no file dropped onto it."""
        if args.get_Uri() != self._address():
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
        kind, now = args.get_ProcessFailedKind(), time.monotonic()
        _log(f"{self.name}: a process of the browser failed, kind {kind}{self._why(args)}")
        if kind == BROWSER_GONE:
            os._exit(1)                                     # every page is gone with it. The core starts a fresh ui
        if kind == PAGE_HANGS:                              # said again every few seconds as long as it hangs
            if now - self._hung < 15:
                os._exit(1)
            self._hung = now
        if kind != PAGE_GONE:
            return
        self._crashes = [t for t in self._crashes if now - t < 60] + [now]
        if len(self._crashes) > 3:
            _log("the page does not stay alive")
            os._exit(1)
        self._waiting = []
        self._later(self._load_again)                       # not from within the browser's own call

    @staticmethod
    def _why(args: Com) -> str:
        """For the log only, so nothing may go wrong here."""
        more = args.as_("ICoreWebView2ProcessFailedEventArgs2")
        try:
            return f", reason {more.get_Reason()}, exit code 0x{more.get_ExitCode() & 0xFFFFFFFF:X}" if more else ""
        except ComError:
            return ""

    def _load_again(self) -> None:
        if self.view:
            self.view.Navigate(self._address())
            self._lost()
