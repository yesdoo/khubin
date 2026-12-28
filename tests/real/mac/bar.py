"""Stands for our own ui: a red bar that takes the mouse, and a sheet for drawings over the whole screen, that never does. python bar.py; wishes on stdin:
where (the numbers of both), note, no_note, aside_on, aside_off, keys, pressed (how often). Answers each with a line."""
import sys
import threading

import AppKit
from Foundation import NSMakeRect
from PyObjCTools import AppHelper

BAR = (80, 530, 260, 60)                        # points from the lower left corner: over the test window
parts = {}


class Bar(AppKit.NSView):
    def acceptsFirstMouse_(self, _event): return True
    def mouseDown_(self, _e): parts["pressed"] = parts.get("pressed", 0) + 1

    def drawRect_(self, _rect):
        AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(1, 0, 0, 1).set()
        AppKit.NSRectFill(self.bounds())


class Glass(AppKit.NSView):
    note = False

    def drawRect_(self, _rect):
        if self.note:
            AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(0, 0, 1, 1).set()
            AppKit.NSRectFill(NSMakeRect(700, 500, 120, 40))


class Panel(AppKit.NSPanel):
    takes = False

    def canBecomeKeyWindow(self): return self.takes


def panel(rect, view, through):
    style = AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel
    w = Panel.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(*rect), style, AppKit.NSBackingStoreBuffered, False)
    w.setLevel_(AppKit.NSStatusWindowLevel)
    w.setOpaque_(False)
    w.setBackgroundColor_(AppKit.NSColor.clearColor())
    w.setIgnoresMouseEvents_(through)
    w.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
    w.setContentView_(view.alloc().initWithFrame_(NSMakeRect(0, 0, *rect[2:])))
    w.orderFrontRegardless()
    return w


def build():
    screen = AppKit.NSScreen.screens()[0].frame().size
    parts["bar"], parts["glass"] = panel(BAR, Bar, False), panel((0, 0, screen.width, screen.height), Glass, True)


def obey(word):
    if word == "where":
        print("where", parts["bar"].windowNumber(), parts["glass"].windowNumber(), flush=True)
        return
    if word == "pressed":
        print("pressed", parts.pop("pressed", 0), flush=True)
        return
    if word in ("note", "no_note"):
        parts["glass"].contentView().note = word == "note"
        parts["glass"].contentView().display()
    elif word == "keys":
        parts["bar"].takes = True
        parts["bar"].makeKeyWindow()
    elif word in ("aside_on", "aside_off"):
        parts["bar"].setIgnoresMouseEvents_(word == "aside_on")
        parts["bar"].takes = False
        if parts["bar"].isKeyWindow():
            parts["bar"].orderOut_(None)
            parts["bar"].orderFrontRegardless()
    print("did", word, flush=True)


def listen():
    for line in sys.stdin:
        AppHelper.callAfter(obey, line.strip())
    AppHelper.callAfter(AppKit.NSApp().terminate_, None)


if __name__ == "__main__":
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
    AppHelper.callAfter(build)
    threading.Thread(target=listen, daemon=True).start()
    app.run()
