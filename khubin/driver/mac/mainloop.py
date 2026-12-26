"""The main thread belongs to macOS: keyboard layouts, shortcuts and the news about programs work only there, and only while an event loop turns."""
from __future__ import annotations

import ctypes as C
import threading
from typing import Any, Callable, TypeVar

import AppKit
import objc
import Quartz as Q
from PyObjCTools import AppHelper

T = TypeVar("T")
APP_DEFINED = 15                # NSEventTypeApplicationDefined
BACKGROUND = 2                  # kProcessTransformToBackgroundApplication
_apps: list[Any] = []           # NSApplication, in the one process that needs it


def run(work: Callable[[], None]) -> None:
    """`work` on another thread, and the event loop here until it is done. What goes wrong in it goes wrong here."""
    over, wrong = threading.Event(), []

    def all_of_it() -> None:
        try:
            work()
        except BaseException as e:
            wrong.append(e)
        finally:
            over.set()
            AppHelper.callAfter(_turn_once_more)

    AppKit.NSTimer.scheduledTimerWithTimeInterval_repeats_block_(3600.0, True, lambda _: None)      # a loop that has nothing to wait for ends at once
    threading.Thread(target=all_of_it, name="work").start()
    while not over.is_set():
        with objc.autorelease_pool():
            if _apps:                   # a shortcut arrives as an event of the program and has to be fetched like one
                event = _apps[0].nextEventMatchingMask_untilDate_inMode_dequeue_(
                    AppKit.NSEventMaskAny, AppKit.NSDate.dateWithTimeIntervalSinceNow_(10.0), AppKit.NSDefaultRunLoopMode, True)
                if event is not None:
                    _apps[0].sendEvent_(event)
            else:
                Q.CFRunLoopRunInMode(Q.kCFRunLoopDefaultMode, 10.0, True)
    if wrong:
        raise wrong[0]


def _turn_once_more() -> None:
    if _apps:
        _apps[0].postEvent_atStart_(AppKit.NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            APP_DEFINED, (0, 0), 0, 0, 0, None, 0, 0, 0), True)


def stay_out_of_the_dock() -> None:
    """Whoever talks to the window server is a program with a place in the Dock, unless the app that it comes from says otherwise. Python's does not."""
    us = (C.c_uint32 * 2)(0, 2)         # kCurrentProcess
    C.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices").TransformProcessType(us, BACKGROUND)


def become_an_app() -> None:
    """Only for the shortcut, on the main thread. One without a place in the Dock, a menu or windows: for macOS all our processes are the same
    program, and a second one that can be brought forward would be taken for the bar."""
    if not _apps:
        app = AppKit.NSApplication.sharedApplication()
        app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)
        _apps.append(app)


def on_main(work: Callable[[], T], patience: float = 1.0) -> T:
    """Run something on the main thread and wait for what it returns. TimeoutError when that thread is busy, or has no loop."""
    if threading.current_thread() is threading.main_thread():
        return work()
    done, got, wrong = threading.Event(), [], []

    def go() -> None:
        try:
            got.append(work())
        except BaseException as e:      # whoever waits must hear of it; here it would end the event loop
            wrong.append(e)
        finally:
            done.set()

    AppHelper.callAfter(go)
    if not done.wait(patience):
        raise TimeoutError("the main thread does not answer")
    if wrong:
        raise wrong[0]
    return got[0]
