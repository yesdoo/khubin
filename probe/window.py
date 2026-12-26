"""A window that says what arrives in it, one JSON line for each event. probe.py starts it and sends it commands, one word per line:

    pad | text | secret     give the keyboard to the grey field, to the text, to the password field
    clear                   empty text and password
    read                    what stands in the text, how long the password is, where the window is
"""
from __future__ import annotations

import json
import sys
import threading

import AppKit
import objc
from Foundation import NSMakeRect
from PyObjCTools import AppHelper

parts: dict[str, object] = {}


def say(name: str, **more) -> None:
    print(json.dumps({"event": name, **more}, ensure_ascii=False), flush=True)


def place(view) -> list[float]:
    """Where a view is, in the coordinates of CGEvent: from the upper left corner of the main screen."""
    r = view.window().convertRectToScreen_(view.convertRect_toView_(view.bounds(), None))
    height = AppKit.NSScreen.screens()[0].frame().size.height
    return [r.origin.x, height - r.origin.y - r.size.height, r.size.width, r.size.height]


class Pad(AppKit.NSView):
    def acceptsFirstResponder(self):
        return True

    def acceptsFirstMouse_(self, _event):
        return True

    def drawRect_(self, rect):
        AppKit.NSColor.lightGrayColor().set()
        AppKit.NSRectFill(rect)

    @objc.python_method
    def mouse(self, name, e):
        say(name, clicks=e.clickCount(), number=e.eventNumber(), button=e.buttonNumber(), flags=e.modifierFlags(), dx=e.deltaX(), dy=e.deltaY())

    def mouseDown_(self, e): self.mouse("down", e)
    def mouseUp_(self, e): self.mouse("up", e)
    def mouseDragged_(self, e): self.mouse("dragged", e)
    def rightMouseDown_(self, e): self.mouse("right_down", e)
    def rightMouseUp_(self, e): self.mouse("right_up", e)
    def otherMouseDown_(self, e): self.mouse("other_down", e)
    def otherMouseUp_(self, e): self.mouse("other_up", e)

    def scrollWheel_(self, e):
        say("wheel", dx=e.scrollingDeltaX(), dy=e.scrollingDeltaY(), lines=e.deltaY(), precise=bool(e.hasPreciseScrollingDeltas()), inverted=bool(e.isDirectionInvertedFromDevice()))

    @objc.python_method
    def key(self, name, e):
        say(name, code=e.keyCode(), text=e.characters(), bare=e.charactersIgnoringModifiers(), flags=e.modifierFlags(), repeat=bool(e.isARepeat()))

    def keyDown_(self, e): self.key("key_down", e)
    def keyUp_(self, e): self.key("key_up", e)
    def flagsChanged_(self, e): say("flags", code=e.keyCode(), flags=e.modifierFlags())

    def performKeyEquivalent_(self, e):
        if self.window().firstResponder() is not self:
            return False
        self.key("equivalent", e)
        return True


def build() -> None:
    style = AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable
    w = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(160, 160, 900, 420), style, AppKit.NSBackingStoreBuffered, False)
    w.setTitle_("Tandem probe")
    w.setReleasedWhenClosed_(False)
    pad = Pad.alloc().initWithFrame_(NSMakeRect(10, 60, 430, 350))
    scroll = AppKit.NSScrollView.alloc().initWithFrame_(NSMakeRect(460, 60, 430, 350))
    text = AppKit.NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, 430, 350))
    text.setRichText_(False)
    text.setAllowsUndo_(True)
    for off in ("QuoteSubstitution", "DashSubstitution", "SpellingCorrection", "TextReplacement"):
        getattr(text, f"setAutomatic{off}Enabled_")(False)
    scroll.setDocumentView_(text)
    secret = AppKit.NSSecureTextField.alloc().initWithFrame_(NSMakeRect(10, 15, 430, 28))
    for view in (pad, scroll, secret):
        w.contentView().addSubview_(view)
    parts.update(window=w, pad=pad, text=text, secret=secret)
    menu, item, edit = AppKit.NSMenu.alloc().init(), AppKit.NSMenuItem.alloc().init(), AppKit.NSMenu.alloc().initWithTitle_("Edit")
    for title, action, key in (("Copy", "copy:", "c"), ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a")):         # Cmd+C works only where a menu has it
        edit.addItemWithTitle_action_keyEquivalent_(title, action, key)
    item.setSubmenu_(edit)
    menu.addItem_(item)
    AppKit.NSApp().setMainMenu_(menu)
    w.makeKeyAndOrderFront_(None)
    AppKit.NSApp().activateIgnoringOtherApps_(True)
    w.makeFirstResponder_(pad)
    AppHelper.callLater(0.7, ready)


def ready() -> None:
    w = parts["window"]
    f, height = w.frame(), AppKit.NSScreen.screens()[0].frame().size.height
    say("ready", key=bool(w.isKeyWindow()), active=bool(AppKit.NSApp().isActive()), pad=place(parts["pad"]), text=place(parts["text"]), secret=place(parts["secret"]),
        window=[f.origin.x, height - f.origin.y - f.size.height, f.size.width, f.size.height], pid=AppKit.NSProcessInfo.processInfo().processIdentifier())


def obey(word: str) -> None:
    if word in ("pad", "text", "secret"):
        parts["window"].makeFirstResponder_(parts[word])
    elif word == "clear":
        parts["text"].setString_("")
        parts["secret"].setStringValue_("")
    elif word == "read":
        ready()
    say("did", what=word, content=parts["text"].string(), secret=len(parts["secret"].stringValue()))


def listen() -> None:
    for line in sys.stdin:
        AppHelper.callAfter(obey, line.strip())
    AppHelper.callAfter(AppKit.NSApp().terminate_, None)


if __name__ == "__main__":
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    AppHelper.callAfter(build)
    threading.Thread(target=listen, daemon=True).start()
    app.run()
