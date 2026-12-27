"""What macOS expects of the process that it has started itself.

When somebody opens Khubin, macOS starts the program named in Info.plist and then talks to exactly this process: it says "you are open", and
when Khubin is opened once more it starts nothing but says "open again". A process that never answers is reported to the person as "not responding" or
"not open anymore". So the core, which is that process, is an application as far as these messages go. It shows nothing; the bar is the business
of khubin.ui, a child of the core. asyncio keeps the main thread: we only look for messages a few times in a second, the way games do.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable

import objc
from AppKit import (NSApplication, NSApplicationActivationPolicyAccessory, NSEvent, NSEventMaskAny, NSEventTypeApplicationDefined, NSRunningApplication)
from Foundation import (NSActivityUserInitiatedAllowingIdleSystemSleep, NSAppleEventManager, NSDate, NSDefaultRunLoopMode, NSMakePoint, NSObject,
                        NSProcessInfo)

log = logging.getLogger("khubin")
LOOK = 0.25                                 # seconds between two looks


def _safely(act: Callable[[], Any] | None) -> None:
    """A Python exception that leaves a method which Cocoa has called would end the process."""
    try:
        if act is not None:
            act()
    except Exception:
        log.exception("macOS asked for something, and it went wrong")


class KhubinApplication(NSApplication):
    """Quit from outside comes here: at the end of the session, or from the Activity Monitor. AppKit's own way is exit() in the middle of
    whatever we do, and a delegate that says "cancel" instead stops the person's whole logout. So we only take note, as Chromium and
    Electron do, and leave by ourselves a moment later. Every process of ours that is an application uses this class."""

    leave = None

    def terminate_(self, _sender):
        _safely(self.leave)


def stop(app: Any) -> None:
    """Let `run` come back. It looks whether it has been stopped after the next event, so there has to be one."""
    app.stop_(None)
    app.postEvent_atStart_(NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
        NSEventTypeApplicationDefined, NSMakePoint(0, 0), 0, 0, 0, None, 0, 0, 0), True)


def _four(text: str) -> int:
    return int.from_bytes(text.encode("ascii"), "big")


def _login_did_it() -> bool:
    """Only while macOS tells us that we are open: that message says why (keyAELaunchedAsLogInItem in AERegistry.h)."""
    event = NSAppleEventManager.sharedAppleEventManager().currentAppleEvent()
    if event is None or event.eventID() != _four("oapp"):
        return False
    why = event.paramDescriptorForKeyword_(_four("prdt"))
    return why is not None and why.enumCodeValue() == _four("lgit")


class KhubinHost(NSObject):
    again = None
    by_login = False

    def applicationDidFinishLaunching_(self, _note):
        _safely(self.look_why)
        stop(NSApplication.sharedApplication())

    @objc.python_method
    def look_why(self) -> None:
        self.by_login = _login_did_it()

    def applicationShouldHandleReopen_hasVisibleWindows_(self, _application, _visible):
        """macOS has brought us to the front for this, although we have no window. The program before gets its place back at once, or the
        person's next keys would go nowhere."""
        if NSRunningApplication.currentApplication().isActive():
            NSApplication.sharedApplication().hide_(None)
        _safely(self.again)
        return False


_kept: list[Any] = []                       # the application does not keep its delegate


def check_in(loop: asyncio.AbstractEventLoop, again: Callable[[], None], leave: Callable[[], None]) -> bool:
    """See host/__init__.py. Takes some 50 ms, on the main thread."""
    app, host = KhubinApplication.sharedApplication(), KhubinHost.alloc().init()
    host.again, app.leave = again, leave
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    app.setDelegate_(host)
    # From here on we are an app without a window, and macOS slows such apps down (App Nap): the core would answer the shortcut late.
    awake = NSProcessInfo.processInfo().beginActivityWithOptions_reason_(NSActivityUserInitiatedAllowingIdleSystemSleep, "waits for the person")
    _kept[:] = [host, awake]
    if not NSRunningApplication.currentApplication().isFinishedLaunching():
        app.run()

    def look() -> None:
        with objc.autorelease_pool():
            while (event := app.nextEventMatchingMask_untilDate_inMode_dequeue_(NSEventMaskAny, NSDate.distantPast(), NSDefaultRunLoopMode, True)) is not None:
                app.sendEvent_(event)
        loop.call_later(LOOK, look)
    look()
    return host.by_login
