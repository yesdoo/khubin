"""Another program for mac_ui.py: one window with a text in it. It says on stdout, one JSON object per line, what happens to it.

    {"text": ...} its whole text, {"click": [x, y]} a click into it, {"state": {active, key, main}}, {"screen": bool} full screen or not

It takes orders on stdin: "clear", "fullscreen", "menu" (opens a menu in the middle of the window for two seconds), "front", "state"."""
from __future__ import annotations

import json
import sys
import threading

import objc
from AppKit import (NSApp, NSApplication, NSApplicationActivationPolicyRegular, NSBackingStoreBuffered, NSEvent, NSEventMaskLeftMouseDown,
                    NSMenu, NSMenuItem, NSScreen, NSScrollView, NSTextView, NSWindow, NSWindowCollectionBehaviorFullScreenPrimary,
                    NSWindowStyleMaskClosable, NSWindowStyleMaskResizable, NSWindowStyleMaskTitled)
from Foundation import NSMakePoint, NSMakeRect, NSObject, NSRunLoop, NSRunLoopCommonModes, NSTimer
from PyObjCTools import AppHelper


def say(**what):
    print(json.dumps(what), flush=True)


class OtherDelegate(NSObject):
    window = text = None

    def applicationDidFinishLaunching_(self, _note):
        f = NSScreen.screens()[0].visibleFrame()
        style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
        w = self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(f, style, NSBackingStoreBuffered, False)
        w.setTitle_("Other program")
        w.setCollectionBehavior_(NSWindowCollectionBehaviorFullScreenPrimary)
        scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(0, 0, f.size.width, f.size.height))
        self.text = NSTextView.alloc().initWithFrame_(scroll.bounds())
        self.text.setDelegate_(self)
        scroll.setDocumentView_(self.text)
        w.setContentView_(scroll)
        w.setDelegate_(self)
        w.setFrame_display_(f, True)
        w.makeFirstResponder_(self.text)
        self.front()
        NSEvent.addLocalMonitorForEventsMatchingMask_handler_(NSEventMaskLeftMouseDown, self.clicked_)
        threading.Thread(target=self.orders, daemon=True).start()

    @objc.python_method
    def clicked_(self, event):
        p, high = NSEvent.mouseLocation(), NSScreen.screens()[0].frame().size.height
        say(click=[round(p.x), round(high - p.y)])
        return event

    @objc.python_method
    def front(self):
        NSApp.activateIgnoringOtherApps_(True)
        self.window.makeKeyAndOrderFront_(None)
        AppHelper.callLater(0.5, self.state)

    @objc.python_method
    def state(self):
        say(state={"active": bool(NSApp.isActive()), "key": bool(self.window.isKeyWindow()), "main": bool(self.window.isMainWindow())})

    @objc.python_method
    def orders(self):
        for line in sys.stdin:
            AppHelper.callAfter(self.order, line.strip())
        AppHelper.callAfter(NSApp.terminate_, None)

    @objc.python_method
    def order(self, what):
        if what == "clear":
            self.text.setString_("")
        elif what == "fullscreen":
            self.window.toggleFullScreen_(None)
        elif what == "front":
            self.front()
        elif what == "state":
            self.state()
        elif what == "menu":
            m = NSMenu.alloc().initWithTitle_("")
            for i in range(12):
                m.addItem_(NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(f"Entry {i}", None, ""))
            # Not AppHelper.callLater: its timer does not run while a menu is open, and the menu would stay for good.
            close = NSTimer.timerWithTimeInterval_repeats_block_(2, False, lambda _timer: m.cancelTracking())
            NSRunLoop.mainRunLoop().addTimer_forMode_(close, NSRunLoopCommonModes)
            f = self.window.contentView().bounds()
            m.popUpMenuPositioningItem_atLocation_inView_(None, NSMakePoint(f.size.width / 2 - 60, f.size.height / 2), self.window.contentView())
            say(menu="closed")

    def textDidChange_(self, _note):
        say(text=str(self.text.string()))

    def windowDidBecomeKey_(self, _note):
        self.state()

    def windowDidResignKey_(self, _note):
        self.state()

    def windowDidEnterFullScreen_(self, _note):
        say(screen=True)

    def windowDidExitFullScreen_(self, _note):
        say(screen=False)

    def applicationDidResignActive_(self, _note):
        self.state()

    def applicationDidBecomeActive_(self, _note):
        self.state()


app = NSApplication.sharedApplication()
app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
delegate = OtherDelegate.alloc().init()
app.setDelegate_(delegate)
AppHelper.runEventLoop()
