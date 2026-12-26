"""A program with a window that writes down what arrives in it: python window.py LOG WISHES. One JSON line for each event into LOG; WISHES is a pipe with
one word per line: home, pad, text, secret (who gets the keyboard), clear, read, paint, menu, quit. With a third word it is a second window, elsewhere."""
import json
import sys
import threading
import time

import AppKit
import objc
from Foundation import NSMakeRect
from PyObjCTools import AppHelper
from Quartz import CATransaction

LOG = open(sys.argv[1], "a", buffering=1)
SECOND = len(sys.argv) > 3
HOME, SIZE = ((380, 160), (420, 300)) if SECOND else ((60, 230), (640, 380))      # points from the lower left corner; GitHub's screens have only 1024 x 768
parts = {}


def say(name, **more):
    print(json.dumps({"event": name, "at": time.monotonic(), **more}, ensure_ascii=False), file=LOG)


def place(view):
    """In points from the upper left corner of the main screen."""
    r = view.window().convertRectToScreen_(view.convertRect_toView_(view.bounds(), None))
    return [r.origin.x, AppKit.NSScreen.screens()[0].frame().size.height - r.origin.y - r.size.height, r.size.width, r.size.height]


class Pad(AppKit.NSView):
    colour = AppKit.NSColor.lightGrayColor()

    def acceptsFirstResponder(self): return True

    def drawRect_(self, rect):
        self.colour.set()
        AppKit.NSRectFill(self.bounds())
        AppKit.NSColor.blackColor().set()
        for i in range(12):                     # something to recognise a place by
            AppKit.NSRectFill(NSMakeRect(12 + 24 * i, 20 + 23 * i, 14, 6 + i))

    @objc.python_method
    def mouse(self, name, e):
        p = self.convertPoint_fromView_(e.locationInWindow(), None)
        say(name, x=p.x, y=self.bounds().size.height - p.y, clicks=e.clickCount(), number=e.eventNumber(), flags=e.modifierFlags(), dx=e.deltaX(), dy=e.deltaY())

    def mouseDown_(self, e): self.mouse("down", e)
    def mouseUp_(self, e): self.mouse("up", e)
    def mouseDragged_(self, e): self.mouse("dragged", e)
    def rightMouseDown_(self, e): self.mouse("right_down", e)
    def rightMouseUp_(self, e): self.mouse("right_up", e)
    def otherMouseDown_(self, e): self.mouse("middle_down", e)
    def otherMouseUp_(self, e): self.mouse("middle_up", e)
    def scrollWheel_(self, e): say("wheel", dx=e.scrollingDeltaX(), dy=e.scrollingDeltaY())

    @objc.python_method
    def key(self, name, e):
        say(name, code=e.keyCode(), text=e.characters(), flags=e.modifierFlags(), repeat=bool(e.isARepeat()))

    def keyDown_(self, e): self.key("key_down", e)
    def keyUp_(self, e): self.key("key_up", e)
    def flagsChanged_(self, e): say("flags", code=e.keyCode(), flags=e.modifierFlags())

    def performKeyEquivalent_(self, e):
        if self.window().firstResponder() != self or not self.window().isKeyWindow():
            return False
        self.key("key_down", e)
        return True


class Button(AppKit.NSObject):
    def pressed_(self, _sender): say("button")


def build():
    style = AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable
    w = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(*HOME, *SIZE), style, AppKit.NSBackingStoreBuffered, False)
    w.setTitle_("Second window" if SECOND else "Test window")
    w.setReleasedWhenClosed_(False)
    wide, high = SIZE[0] // 2 - 20, SIZE[1] - 70
    pad = Pad.alloc().initWithFrame_(NSMakeRect(10, 60, wide, high))
    scroll = AppKit.NSScrollView.alloc().initWithFrame_(NSMakeRect(wide + 25, 60, wide, high))
    text = AppKit.NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, wide, high))
    text.setRichText_(False)
    scroll.setDocumentView_(text)
    secret = AppKit.NSSecureTextField.alloc().initWithFrame_(NSMakeRect(10, 15, wide, 28))
    target = Button.alloc().init()
    button = AppKit.NSButton.buttonWithTitle_target_action_("Press me", target, b"pressed:")
    button.setFrame_(NSMakeRect(wide + 25, 12, 120, 32))
    for view in (pad, scroll, secret, button):
        w.contentView().addSubview_(view)
    parts.update(window=w, pad=pad, text=text, secret=secret, button=button, target=target)
    menu, item, edit = AppKit.NSMenu.alloc().init(), AppKit.NSMenuItem.alloc().init(), AppKit.NSMenu.alloc().initWithTitle_("Edit")
    for title, action, key in (("Copy", "copy:", "c"), ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a")):         # Cmd+C works only where a menu has it
        edit.addItemWithTitle_action_keyEquivalent_(title, action, key)
    item.setSubmenu_(edit)
    menu.addItem_(item)
    AppKit.NSApp().setMainMenu_(menu)
    w.makeKeyAndOrderFront_(None)
    AppKit.NSApp().activateIgnoringOtherApps_(True)
    w.makeFirstResponder_(pad)
    AppHelper.callLater(0.7, read)


def read():
    w = parts["window"]
    say("read", id=w.windowNumber(), key=bool(w.isKeyWindow()), active=bool(AppKit.NSApp().isActive()), text=parts["text"].string(),
        secret=len(parts["secret"].stringValue()), **{k + "_at": place(parts[k]) for k in ("pad", "text", "secret", "button")}, frame=[w.frame().origin.x, w.frame().origin.y])


def obey(word):
    if word == "home":
        parts["window"].setFrameOrigin_(HOME)
    elif word in ("pad", "text", "secret"):
        parts["window"].makeFirstResponder_(parts[word])
    elif word == "clear":
        parts["text"].setString_("")
        parts["secret"].setStringValue_("")
    elif word == "front":
        AppKit.NSApp().activateIgnoringOtherApps_(True)
        parts["window"].makeKeyAndOrderFront_(None)
    elif word.startswith("paint"):
        parts["pad"].colour = AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*(int(n) / 255 for n in word.split(":")[1].split(",")), 1)
        parts["pad"].display()
        CATransaction.flush()
        say("painted")
    elif word == "quit":
        AppKit.NSApp().terminate_(None)
    if not word.startswith("paint"):
        read()


def listen():
    while True:
        with open(sys.argv[2]) as wishes:       # again when the last writer has gone
            for line in wishes:
                AppHelper.callAfter(obey, line.strip())


if __name__ == "__main__":
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    AppHelper.callAfter(build)
    threading.Thread(target=listen, daemon=True).start()
    app.run()
