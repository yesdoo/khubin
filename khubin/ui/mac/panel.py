"""The settings window on a Mac, and that of the start: ordinary windows of a program that is hardly ever in front."""
from __future__ import annotations

import os
from typing import Any, Callable

from AppKit import (NSApp, NSAppearance, NSAppearanceNameDarkAqua, NSBackingStoreBuffered, NSColor, NSRunningApplication, NSView, NSWindow,
                    NSWindowCollectionBehaviorMoveToActiveSpace, NSWindowStyleMaskClosable, NSWindowStyleMaskMiniaturizable, NSWindowStyleMaskResizable,
                    NSWindowStyleMaskTitled, NSWindowTabbingModeDisallowed, NSWorkspace, NSWorkspaceApplicationKey,
                    NSWorkspaceDidDeactivateApplicationNotification)
from Foundation import NSMakeRect, NSMakeSize, NSObject

from ..system import INK, log
from . import places
from .kit import Kit
from .loop import after, guarded
from .view import View
from .window import KhubinPanel

# ms after which the window comes to the front once more, if it is not there. macOS may take 0.4 s to go to another Space, and then
# bring the program forward that was last used there.
AGAIN = (400, 900)
OURS = (os.getpid(), os.getppid())          # this process and the core: neither is a program that somebody works in


class KhubinSettings(NSWindow):
    steps_back = False                      # while the keyboard goes back from the bar to another program, see keyboard.py

    def canBecomeKeyWindow(self):
        return not self.steps_back


class KhubinUsher(NSObject):
    """What AppKit tells about the settings window."""

    closed = remember = None

    def windowShouldClose_(self, _window):
        guarded(self.closed)
        return False                        # it only goes away; its number stays

    def programLeft_(self, note):
        """Some program is no longer the one in front."""
        guarded(lambda: self.remember(note.userInfo()[NSWorkspaceApplicationKey]))


class PanelHost:
    def __init__(self, kit: Kit, size: tuple[int, int], smallest: tuple[int, int], closed: Callable[[], None]):
        self._kit = kit
        self._before: Any = None            # the program that was in front last, apart from us
        style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable
        w = self._window = KhubinSettings.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, *size), style, NSBackingStoreBuffered, False)
        w.setReleasedWhenClosed_(False)
        w.setContentMinSize_(NSMakeSize(*smallest))
        w.setCollectionBehavior_(NSWindowCollectionBehaviorMoveToActiveSpace)       # it opens where the person is
        w.setTabbingMode_(NSWindowTabbingModeDisallowed)
        # The same colour as the page, also behind the title, so that nothing flashes while the page loads or the window grows. Light letters in
        # the title belong to it, whatever the person has chosen for macOS.
        w.setBackgroundColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(*(int(INK[i:i + 2], 16) / 255 for i in (1, 3, 5)), 1))
        w.setTitlebarAppearsTransparent_(True)
        w.setAppearance_(NSAppearance.appearanceNamed_(NSAppearanceNameDarkAqua))
        self._usher = KhubinUsher.alloc().init()
        self._usher.closed, self._usher.remember = closed, self._remember
        w.setDelegate_(self._usher)
        NSWorkspace.sharedWorkspace().notificationCenter().addObserver_selector_name_object_(
            self._usher, "programLeft:", NSWorkspaceDidDeactivateApplicationNotification, None)
        kit.keyboard.panels.append(self)
        self.id = w.windowNumber()

    def fill(self, view: View | None) -> None:
        # Something has to take the place of a page that goes: a window without a view cannot say how large the next one has to be.
        self._window.setContentView_(view.widget if view else NSView.alloc().initWithFrame_(self._window.contentView().frame()))
        self._window.makeFirstResponder_(view.widget if view else None)

    def title(self, text: str) -> None:
        self._window.setTitle_(text)

    def show(self) -> None:
        if self._window.isMiniaturized():
            self._window.deminiaturize_(None)
        elif not self._window.isVisible():
            self._place()
        self._come_to_front()
        for ms in AGAIN:
            after(ms, self._come_to_front_again)

    def _place(self) -> None:
        """In the middle of the free part of the screen in use, and no larger than that."""
        free, (left, top), size = self._kit.area().free, self._kit.origin(), self._window.frame().size
        w, h = min(size.width, free.w), min(size.height, free.h)
        self._window.setFrame_display_(places.cocoa(left + free.x + (free.w - w) // 2, top + free.y + (free.h - h) // 2, w, h), False)

    def _come_to_front(self) -> None:
        """The person asked for this window, but by a click into the bar, which leaves another program in front. Since macOS 14 a
        program may only ask to come to the front. Asking the one that is there now is granted where the plain request is not, and the old
        call still works; the window is above the others in any case."""
        self._window.orderFrontRegardless()
        me, front = NSRunningApplication.currentApplication(), NSWorkspace.sharedWorkspace().frontmostApplication()
        if front is not None and not me.isActive():
            self._remember(front)
            me.activateFromApplication_options_(front, 0)
        NSApp.activateIgnoringOtherApps_(True)
        self._window.makeKeyAndOrderFront_(None)

    def _come_to_front_again(self) -> None:
        key = NSApp.keyWindow()
        if key is not None and key != self._window:                 # they are writing in the bar by now
            return
        if self._window.isVisible() and not NSRunningApplication.currentApplication().isActive():
            log("macOS did not let the settings come to the front at once")
            self._come_to_front()

    def hide(self) -> None:
        there = self.visible() or self._window.isMiniaturized()
        self._window.orderOut_(None)
        if there and not isinstance(NSApp.keyWindow(), KhubinPanel):        # else they are writing in the bar, and go on doing so
            self._kit.keyboard.to_the_next()

    def visible(self) -> bool:
        return bool(self._window.isVisible())

    def active(self) -> bool:
        return bool(self._window.isKeyWindow())

    # ---- for keyboard.py, which knows all of them

    def keep_out(self, on: bool) -> None:
        self._window.steps_back = on

    def depth(self) -> int:
        """0: the topmost of ours."""
        return self._window.orderedIndex()

    def come_back(self) -> None:
        if NSRunningApplication.currentApplication().isActive():
            self._window.makeKeyAndOrderFront_(None)

    # ---- who was there before

    def _remember(self, program: Any) -> None:
        if program is not None and program.processIdentifier() not in OURS:
            self._before = program

    def step_back(self) -> None:
        """We have no window any more in which somebody could work. macOS leaves a program in front all the same, and the person's next
        keys would go nowhere. So whoever was in front before us gets the place back."""
        me, before = NSRunningApplication.currentApplication(), self._before
        if not me.isActive():
            return
        if before is None or before.isTerminated():
            NSApp.hide_(None)               # then macOS chooses the next one; the bar cannot be hidden that way
            return
        NSApp.yieldActivationToApplication_(before)                 # with this macOS promises to grant the next line
        before.activateFromApplication_options_(me, 0)
