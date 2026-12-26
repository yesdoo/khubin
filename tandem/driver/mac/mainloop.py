"""The main thread belongs to macOS: keyboard layouts, shortcuts and the news about programs in front work only there, and only while a
run loop turns. So on the Mac the driver reads the pipe from the core in a thread of its own."""
from __future__ import annotations

import threading
from typing import Any, Callable

_over = threading.Event()


def run(start: Callable[[], None], app: bool = False) -> None:
    """Call this from the main thread; it returns after stop(). `start` is called first and must not block.

    `app`: with NSApplication, which the shortcut needs (hotkey.py). The ui has that anyway. The driver goes without: all our processes are
    the same program for macOS, and a second one that registers as an application makes it unsure which of them to bring forward."""
    import AppKit
    import Quartz as Q
    if app:
        application = AppKit.NSApplication.sharedApplication()
        application.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)     # no icon in the Dock
        start()
        application.run()
        return
    from Foundation import NSTimer
    NSTimer.scheduledTimerWithTimeInterval_repeats_block_(3600.0, True, lambda _: None)     # a run loop that has nothing to wait for ends at once
    start()
    while not _over.is_set():
        Q.CFRunLoopRunInMode(Q.kCFRunLoopDefaultMode, 0.5, False)


def stop() -> None:
    import AppKit
    from PyObjCTools import AppHelper

    def end() -> None:
        application = AppKit.NSApp()
        if application is not None and application.isRunning():
            application.stop_(None)                     # takes effect with the next event, so here is one (15: application defined)
            application.postEvent_atStart_(AppKit.NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
                15, (0, 0), 0, 0, 0, None, 0, 0, 0), True)

    _over.set()
    AppHelper.callAfter(end)


def on_main(work: Callable[[], Any], patience: float = 1.0) -> Any:
    """Run something on the main thread and wait for what it returns. TimeoutError when that thread is busy."""
    from Foundation import NSThread
    if NSThread.isMainThread():
        return work()
    from PyObjCTools import AppHelper
    done, box = threading.Event(), {}

    def go() -> None:
        try:
            box["value"] = work()
        except BaseException as e:                      # whoever waits must hear of it; here it would end the event loop
            box["error"] = e
        finally:
            done.set()

    AppHelper.callAfter(go)
    if not done.wait(patience):
        raise TimeoutError("the main thread does not answer")
    if "error" in box:
        raise box["error"]
    return box["value"]


def keyboard_changed(call: Callable[[], None]) -> Any:
    """Tell us when the person chooses another keyboard. Keep what this returns. Main thread only."""
    from Foundation import NSDistributedNotificationCenter, NSOperationQueue

    from . import carbon
    center = NSDistributedNotificationCenter.defaultCenter()
    return [center.addObserverForName_object_queue_usingBlock_(carbon.constant(name), None, NSOperationQueue.mainQueue(), lambda _: call())
            for name in ("kTISNotifySelectedKeyboardInputSourceChanged", "kTISNotifyEnabledKeyboardInputSourcesChanged")]
