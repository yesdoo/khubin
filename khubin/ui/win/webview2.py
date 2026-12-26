"""The browser engine that Windows brings along, WebView2: its functions, and the one environment that all our pages share.

Taken from WebView2.h of the SDK 1.0.4443.33. Interfaces with a number are newer: ask for them with as_(). tests/ui/win/test_webview2.py
compares this file with what the header says.
"""
from __future__ import annotations

import ctypes as C
import os
import uuid
from pathlib import Path
from typing import Any, Callable

from ..system import log
from . import com
from . import win32 as w
from .com import Com, Handler

LOADER = Path(__file__).with_name("WebView2Loader.dll")     # Microsoft's, for the processor of this Python: tools/fetch_webview2.py
FOREIGN = ("WEBVIEW2_", "COREWEBVIEW2_")    # settings for every WebView2, which somebody may have left in the environment for another program
OLDEST = "120.0.2210.55"                    # see OLDEST_WEBVIEW2 in host/win.py

# Place in the table of functions, name, what it takes and (>) what it gives, see com.KINDS.
com.INTERFACES |= com.read_table("""
ICoreWebView2Environment b96d755e-0319-4e92-a296-23436f46a1fc
     4 CreateWebResourceResponse piss >p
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
    55 add_WebResourceRequested p >q
    57 AddWebResourceRequestedFilter si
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
ICoreWebView2WebResourceRequestedEventArgs 453e667f-12c7-49d4-be6d-ddbe7956f57a
     3 get_Request >p
     5 put_Response p
ICoreWebView2WebResourceRequest 97055cd4-512c-4264-8b5f-e3f446cea6a5
     3 get_Uri >s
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
    "WebResourceRequested": ("ab00b74c-15f1-4646-80e8-e76341d25d71", "pp", "ICoreWebView2WebResourceRequestedEventArgs"),
    "DownloadStarting": ("efedc989-c396-41ca-83f7-07f845a55724", "pp", "ICoreWebView2DownloadStartingEventArgs"),
}


def handler(name: str, act: Callable[..., None]) -> Handler:
    iid, shape, args = HANDLERS[name]
    return Handler(iid, shape, act, args)


def give_up(why: object) -> None:
    """There will be no page, and without this nobody would ever hear of it. The core starts a fresh ui, and after some tries it tells the person."""
    log(str(why))
    os._exit(1)


OPTIONS = {"ICoreWebView2EnvironmentOptions": "2fde08a8-1e9a-4766-8c05-95a9ceb9d1c5", "ICoreWebView2EnvironmentOptions3": "4a5c436e-a9e3-4a2e-89c3-910d3513f5cc"}


class Options:
    """What we want of the browser as a whole, and that is one thing: when one of its processes crashes, the picture of its memory must not
    go to Microsoft. What somebody has just typed into the bar may be in it.

    An object of ours that shows two interfaces, so there are two tables of functions. The browser only reads what is in it."""

    kept: list[Options] = []                                # the browser has their addresses

    def __init__(self) -> None:
        def text(value: str) -> Any:
            def get(_this: int, out: int) -> int:           # whoever asks frees it with CoTaskMemFree
                data = value.encode("utf-16-le") + b"\0\0"
                memory = w.CoTaskMemAlloc(len(data)) if value else None
                if memory:
                    C.memmove(memory, data, len(data))
                C.c_void_p.from_address(out).value = memory
                return com.S_OK
            return pointers(get)

        def yes(value: bool) -> Any:
            def get(_this: int, out: int) -> int:
                C.c_int32.from_address(out).value = value
                return com.S_OK
            return pointers(get)

        def query(_this: int, wanted: int, out: int) -> int:
            which = C.string_at(wanted, 16)
            place = 1 if which == ids[1] else 0 if which in (ids[0], com.IUNKNOWN) else None
            C.c_void_p.from_address(out).value = None if place is None else self.pointers[place]
            return com.E_NOINTERFACE if place is None else com.S_OK

        ids, pointers = [uuid.UUID(iid).bytes_le for iid in OPTIONS.values()], com.FUNCTION(C.c_int32, C.c_void_p, C.c_void_p)
        put_text, put_yes = pointers(lambda _this, _value: com.S_OK), com.FUNCTION(C.c_int32, C.c_void_p, C.c_int32)(lambda _this, _value: com.S_OK)
        unknown = (com._QUERY(query), com._COUNT(lambda _this: 2), com._COUNT(lambda _this: 1))
        # in the order of the header: more arguments for the browser, language, oldest runtime, sign-in with the account of Windows
        self._functions = ((*unknown, text(""), put_text, text(""), put_text, text(OLDEST), put_text, yes(False), put_yes), (*unknown, yes(True), put_yes))
        self._tables = [(C.c_void_p * len(f))(*(C.cast(x, C.c_void_p).value for x in f)) for f in self._functions]
        self._objects = [C.c_void_p(C.addressof(t)) for t in self._tables]
        self.pointers = [C.addressof(o) for o in self._objects]
        Options.kept.append(self)


class Runtime:
    """Together our pages need one browser process instead of three. folder: where it keeps its caches; it must be ours alone."""

    def __init__(self, folder: Path, soon: Callable[[Callable[[], None]], None], after: Callable[[int, Callable[[], None]], Any]):
        self.soon, self.after = soon, after
        self.environment: Com | None = None
        self._waiting: list[Callable[[Com], None]] = []
        for name in [n for n in os.environ if n.upper().startswith(FOREIGN)]:
            del os.environ[name]
        try:
            self._loader = C.WinDLL(str(LOADER))
        except OSError as e:
            raise RuntimeError(f"Microsoft's {LOADER.name} cannot be loaded: {e}") from e
        for name, count in (("CreateCoreWebView2EnvironmentWithOptions", 4), ("GetAvailableCoreWebView2BrowserVersionString", 2)):
            f = getattr(self._loader, name)
            f.argtypes, f.restype = [C.c_void_p] * count, C.c_int32
        if not self.version():
            raise RuntimeError("this computer has no WebView2, which shows our pages: https://developer.microsoft.com/microsoft-edge/webview2")
        folder.mkdir(parents=True, exist_ok=True)
        path = com.wide(str(folder))
        hr = self._loader.CreateCoreWebView2EnvironmentWithOptions(None, path, Options().pointers[0], handler("EnvironmentCompleted", self._made).pointer)
        if hr < 0:
            raise RuntimeError(f"WebView2 does not start: 0x{hr & 0xFFFFFFFF:08X}")

    def version(self) -> str:
        """Of the runtime on this computer, "" when there is none."""
        out = C.c_void_p()
        if self._loader.GetAvailableCoreWebView2BrowserVersionString(None, C.byref(out)) < 0 or not out.value:
            return ""
        try:
            return com.read_wide(out.value)
        finally:
            com.free(out.value)

    def when_ready(self, act: Callable[[Com], None]) -> None:
        if self.environment:
            act(self.environment)
        else:
            self._waiting.append(act)

    def _made(self, hr: int, pointer: int | None) -> None:
        if hr < 0 or not pointer:
            return give_up(f"WebView2 does not start: 0x{hr & 0xFFFFFFFF:08X}")
        self.environment = env = Com(pointer, "ICoreWebView2Environment").keep()
        log(f"WebView2 {env.get_BrowserVersionString()}")
        waiting, self._waiting = self._waiting, []
        for act in waiting:
            act(env)
