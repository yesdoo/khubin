"""One of our pages in a WKWebView."""
from __future__ import annotations

import json
from typing import Any, Callable

import objc
from AppKit import NSColor, NSMenuItem, NSViewHeightSizable, NSViewWidthSizable, NSWritingToolsBehaviorNone
from Foundation import NSURL, NSData, NSError, NSHTTPURLResponse, NSLocale, NSMakeRect, NSObject, NSURLErrorDomain, NSURLErrorFileDoesNotExist, NSURLRequest
from WebKit import (WKContentWorld, WKInactiveSchedulingPolicyNone, WKNavigationActionPolicyAllow, WKNavigationActionPolicyCancel, WKPermissionDecisionDeny,
                    WKWebsiteDataStore, WKWebView, WKWebViewConfiguration)

from ..page import POLICY, SCHEME, address, served
from ..system import log
from .loop import guarded

# What a right click on a text field offers, in the language of the system, like every such menu.
EDITING = (("cut:", "ตัด", "Cut"), ("copy:", "คัดลอก", "Copy"), ("paste:", "วาง", "Paste"), ("selectAll:", "เลือกทั้งหมด", "Select All"))


class KhubinView(WKWebView):
    """A web view for windows that hardly ever have the keyboard."""

    def acceptsFirstMouse_(self, _event):
        """A click counts at once. WebKit would take the first one only as the wish to have the keyboard."""
        return True

    def willOpenMenu_withEvent_(self, menu, _event):
        """The page asks for a menu only where there is text (common.js). Instead of WebKit's own, which is for web browsers."""
        guarded(self._only_editing, menu)

    @objc.python_method
    def _only_editing(self, menu) -> None:
        thai = str((NSLocale.preferredLanguages() or ["en"])[0]).startswith("th")
        menu.removeAllItems()
        for action, th, en in EDITING:
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(th if thai else en, action, "")
            item.setTarget_(self)
            menu.addItem_(item)

    @objc.typedSelector(b"q@:")
    def windowLevel(self):
        """The list of words of an input method (Japanese, Chinese) has to open above our window and not behind it."""
        window = self.window()
        return window.level() if window is not None else 0


class KhubinFiles(NSObject):
    """Hands out our pages. Each request is answered at once, so there is never one to stop."""

    def webView_startURLSchemeTask_(self, _view, task):
        guarded(_serve, task)

    def webView_stopURLSchemeTask_(self, _view, _task):
        pass


def _serve(task: Any) -> None:
    url = task.request().URL()
    file = served(str(url.path() or ""))
    if file is None:
        task.didFailWithError_(NSError.errorWithDomain_code_userInfo_(NSURLErrorDomain, NSURLErrorFileDoesNotExist, None))
        return
    kind = file.type + "; charset=utf-8" if file.type.startswith("text/") else file.type
    head = {"Content-Type": kind, "Content-Length": str(len(file.data)), "Content-Security-Policy": POLICY, "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store"}
    task.didReceiveResponse_(NSHTTPURLResponse.alloc().initWithURL_statusCode_HTTPVersion_headerFields_(url, 200, "HTTP/1.1", head))
    task.didReceiveData_(NSData.dataWithBytes_length_(file.data, len(file.data)))
    task.didFinish()


class KhubinMail(NSObject):
    """What a page tells us. WebKit keeps this object, so it has to let go of the view when the page is thrown away."""

    heard = None

    def userContentController_didReceiveScriptMessage_(self, _controller, message):
        if self.heard is not None:
            guarded(self.heard, str(message.body()))


class KhubinKeeper(NSObject):
    """What WebKit asks about a page."""

    address = ""
    died = None

    def webView_decidePolicyForNavigationAction_decisionHandler_(self, _view, action, decide):
        """Our own page and nothing else: no links, no new windows, no file dropped onto it. WebKit ends us when nobody decides."""
        url = guarded(lambda: str(action.request().URL().absoluteString()))
        decide(WKNavigationActionPolicyAllow if url == self.address else WKNavigationActionPolicyCancel)

    def webView_requestMediaCapturePermissionForOrigin_initiatedByFrame_type_decisionHandler_(self, _view, _origin, _frame, _kind, decide):
        decide(WKPermissionDecisionDeny)

    def webView_didFailProvisionalNavigation_withError_(self, _view, _navigation, error):
        log(f"a page did not load: {error}")

    def webViewWebContentProcessDidTerminate_(self, _view):
        if self.died is not None:
            guarded(self.died, "WebKit has ended it")


_files: KhubinFiles | None = None
_store: Any = None


def _configuration() -> Any:
    global _files, _store
    _files, _store = _files or KhubinFiles.alloc().init(), _store or WKWebsiteDataStore.nonPersistentDataStore()
    c = WKWebViewConfiguration.alloc().init()
    c.setURLSchemeHandler_forURLScheme_(_files, SCHEME)
    c.setWebsiteDataStore_(_store)                                  # no cookies, no cache, no history
    c.setAllowsAirPlayForMediaPlayback_(False)
    c.setAllowsInlinePredictions_(False)
    c.setWritingToolsBehavior_(NSWritingToolsBehaviorNone)
    p = c.preferences()
    p.setJavaScriptCanOpenWindowsAutomatically_(False)
    p.setFraudulentWebsiteWarningEnabled_(False)                    # asks a service of Apple, and we go nowhere
    p.setTabFocusesLinks_(True)                                     # also buttons: else Tab stops at text fields only
    p.setInactiveSchedulingPolicy_(WKInactiveSchedulingPolicyNone)  # a hidden page still has to hear what we tell it
    try:                                                            # no public name; Tauri does the same
        c.setValue_forKey_(False, "drawsBackground")
    except Exception as e:
        log(f"this WebKit cannot be see-through any more: {e}")
    return c


class View:
    def __init__(self, name: str, heard: Callable[[str], None], died: Callable[[str], None], *, exact: bool = False, ink: bool = False):
        """exact: nothing enlarges a page here in any case. ink: the window of the settings has that colour itself, see panel.py."""
        self._address = address(name)
        self._keeper, self._mail = KhubinKeeper.alloc().init(), KhubinMail.alloc().init()
        self._keeper.address, self._keeper.died, self._mail.heard = self._address, died, heard
        c = _configuration()
        c.userContentController().addScriptMessageHandler_name_(self._mail, "khubin")
        w = self.widget = KhubinView.alloc().initWithFrame_configuration_(NSMakeRect(0, 0, 100, 100), c)
        w.setAutoresizingMask_(NSViewWidthSizable | NSViewHeightSizable)
        w.setNavigationDelegate_(self._keeper)
        w.setUIDelegate_(self._keeper)
        w.setAllowsLinkPreview_(False)                              # no dictionary window after a firm press
        w.setAllowsMagnification_(False)
        w.setAllowsBackForwardNavigationGestures_(False)
        w.setUnderPageBackgroundColor_(NSColor.clearColor())

    def load(self) -> None:
        self.widget.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(self._address)))

    def tell(self, message: str) -> None:
        self.widget.callAsyncJavaScript_arguments_inFrame_inContentWorld_completionHandler_(
            "T.receive(message)", {"message": message}, None, WKContentWorld.pageWorld(), None)

    def mouse(self, *place: float) -> None:
        """Where the mouse is in the page; no place when it has left."""
        self.tell(json.dumps({"e": "mouse", "p": dict(zip("xy", place))}))

    def close(self) -> None:
        """Without this WebKit and our two objects would hold each other for ever."""
        self._keeper.died = self._mail.heard = None
        self.widget.configuration().userContentController().removeAllScriptMessageHandlers()
        self.widget.setNavigationDelegate_(None)
        self.widget.setUIDelegate_(None)
        self.widget.stopLoading()
        self.widget.removeFromSuperview()
