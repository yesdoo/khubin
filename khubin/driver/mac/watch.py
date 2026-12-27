"""Hears the person among our own mouse and keys, and tells Person. It lives in a process of its own, see driver/lookout.py, all of it on the main thread.

An event tap that only listens. It gets a copy of everything that enters the session, real devices and remote desktops alike, and cannot hold up or lose
a single event. (A tap that may change events makes every key of the person wait for us, and when somebody takes our permission away while it is open,
macOS lets no input through at all until we are gone.)

What carries the number of the driver's process was us; everything else was the person: 0 is a real device, any other number a program such as AnyDesk.

While a program hides the keyboard, in a password field for instance, no tap gets any key: then only the counter of the hardware says that one was pressed.

Esc twice has to stop the AI also while macOS does not let us listen: then, and while the keyboard is hidden, Esc is a shortcut of ours as long as the
AI is at work.
"""
from __future__ import annotations

import contextlib
import ctypes
import math
import sys
import threading
import time
import traceback
from typing import TYPE_CHECKING, Any, Callable, Container

import AppKit
import objc
import Quartz as Q

from ..keys import Combo
from ..person import TWICE
from ..system import Pointer
from . import carbon, quartz, rights, windows
from .hotkey import HotKeys, keys_of
from .keymap import ESCAPE, MODIFIER_CODES, MODIFIERS, STATES, TYPING, Layout
from .mainloop import on_main
from .quartz import DOWN, MOVES, REAL
from .screen import Ours, Screen

if TYPE_CHECKING:
    from ..own import Own
    from ..person import Person

QUICK = 0x21                    # QOS_CLASS_USER_INTERACTIVE
SELDOM = 0.25                   # seconds between two looks at the windows: while that thread computes, the one that hears the person has to wait
LOOK_AFTER = 0.05               # seconds between two looks whether we still hear
SAME = 1.0                      # a tool for the mouse (Mos) takes our scrolling and sends it again, smoother, under its own number
KEYS = (Q.kCGEventKeyDown, Q.kCGEventKeyUp, Q.kCGEventFlagsChanged)
HEARD = (*DOWN.values(), *MOVES, *KEYS, Q.kCGEventScrollWheel)
TICK, LATEST = 125 / 3 * 1e-9, 0.3                       # seconds; an event that claims to be older has a wrong time on it
OFF = (Q.kCGEventTapDisabledByTimeout, Q.kCGEventTapDisabledByUserInput)
NUMBER = {0: 1, 1: 3, 2: 2}     # of the buttons, as Person knows them
TURNED = (Q.kCGScrollWheelEventPointDeltaAxis1, Q.kCGScrollWheelEventPointDeltaAxis2, Q.kCGScrollWheelEventDeltaAxis1, Q.kCGScrollWheelEventDeltaAxis2)
FLAG_OF = {code: flag for code, flag, _ in MODIFIERS.values()} | {0x36: Q.kCGEventFlagMaskCommand}              # and the right Cmd
SIDE_OF = {code: side for code, _, side in MODIFIERS.values()} | {0x36: 0x10}
HIDDEN_KEY = -1                 # the code of one that only the counter knows
KEYBOARD_NEWS = ("kTISNotifySelectedKeyboardInputSourceChanged", "kTISNotifyEnabledKeyboardInputSourcesChanged")


class KhubinNews(AppKit.NSObject):
    """Receives what macOS tells everybody. `call` belongs to one of them."""

    def came_(self, _news: Any) -> None:
        try:
            self.call()
        except Exception as e:
            traceback.print_exception(e)


def happened(stamp: int) -> float:
    """The time on an event, as time.monotonic() counts. On a computer that is busy we hear of a key up to a tenth of a second late. Some events carry
    nanoseconds and some the ticks of the processor, which are 42 times as long; only one of the two can have been a moment ago."""
    now = time.monotonic()
    return next((at for at in (stamp * 1e-9, stamp * TICK) if 0 <= now - at < LATEST), now)


def _news(call: Callable[[], None]) -> Any:
    n = KhubinNews.alloc().init()
    n.call = call
    return n


class Nearby(Screen):
    """What Person asks before it stops the AI, answered at once: the window server needs a millisecond for each question, but 90 when it has much to
    do. So another thread asks it for the windows now and then, and here is what that one knows."""

    def __init__(self, own: Own):
        super().__init__()
        self._own, self._shown, self._active = own, [], 0
        self.place: quartz.Point | None = None          # of the mouse, by the last event
        self.wanted, self._now = threading.Event(), threading.Event()

    def look(self) -> None:
        self._shown = windows.look()
        self._active = windows.active()

    def look_soon(self) -> None:
        """They have clicked: another window may have the keyboard in a moment."""
        self._now.set()

    def keep_looking(self) -> None:
        while self.wanted.wait():
            with contextlib.suppress(Exception):        # the next look may do better
                self.look()
            if self._now.wait(SELDOM):
                self._now.clear()
                time.sleep(0.05)

    def pointer(self) -> Pointer:
        return Pointer(*self.where().px(*self.place)) if self.place else super().pointer()

    def active(self) -> int:
        return Ours.has_keyboard or self._active

    def top_at(self, x: int, y: int, skip: Container[int] = ()) -> int:
        """Only over a window of ours it matters whether that takes the mouse at this very place, and only the window server knows that."""
        place, ours = self.where().desktop(x, y), self._own.windows - {self._own.overlay}
        there = [s.number for s in self._shown if s.number not in skip and s.number != self._own.overlay and windows.inside(s.rect, *place)]
        return super().top_at(x, y, skip) if ours & set(there) else next(iter(there), 0)


class Watch:
    """See Watch in driver/system.py. It rests until somebody uses us."""

    def __init__(self, person: Person, own: Own, layout_changed: Callable[[], None]):
        self._person, self._tell_layout = person, layout_changed
        self._screen = person.screen = Nearby(own)
        self._layout = Layout(lambda: carbon.translate_layout(STATES, TYPING))
        self._tap: tuple[Any, Any] | None = None
        self._resting, self._heard_before, self._refused = True, False, False
        self._at: quartz.Point | None = None            # where the mouse was last, whoever moved it
        self._scrolled = -math.inf                      # when our own scrolling came by
        self._hot: HotKeys | None = None
        self._combo: Combo | None = None
        self._shortcut: tuple[int, int] | None = None   # key code and flags
        self._escape, self._esc_at = 0, -math.inf       # the number of Esc while that is a shortcut, and when it was pressed last
        self._counted = self._unheard = 0               # keys of real devices, and those of them that nobody has told us about
        self._kept: list[Any] = []

    def start(self) -> None:
        on_main(self._start, 10)

    def end(self) -> None:
        on_main(self._close)

    def rest(self, on: bool) -> None:
        self._resting = on
        (self._screen.wanted.clear if on else self._screen.wanted.set)()
        on_main(self._look_after)

    def sees(self) -> bool:
        tap = self._tap
        return tap is not None and bool(Q.CGEventTapIsEnabled(tap[0]))

    def set_hotkey(self, combo: Combo) -> str:
        """The ui has asked macOS for it and hears it (ui/mac/shortcut.py), and says so when it is taken. Here it only has to be known, because these keys
        are no sign that the person has taken over."""
        on_main(lambda: self._set_hotkey(combo), 4)
        return ""

    # ---- on the main thread

    def _start(self) -> None:
        self._hot = HotKeys()
        front, keyboard = _news(self._turned), _news(self._other_layout)
        AppKit.NSWorkspace.sharedWorkspace().notificationCenter().addObserver_selector_name_object_(
            front, b"came:", AppKit.NSWorkspaceDidActivateApplicationNotification, None)
        for name in KEYBOARD_NEWS:                      # at once: otherwise they wait until our program is the active one
            AppKit.NSDistributedNotificationCenter.defaultCenter().addObserver_selector_name_object_suspensionBehavior_(
                keyboard, b"came:", carbon.constant(name), None, AppKit.NSNotificationSuspensionBehaviorDeliverImmediately)
        ctypes.CDLL(None).pthread_set_qos_class_self_np(QUICK, 0)       # before everything else that wants a processor
        # Whoever is late with a sign of life counts as deaf, so macOS must not slow this process down.
        awake = AppKit.NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
            AppKit.NSActivityUserInitiatedAllowingIdleSystemSleep, "Khubin listens for you")
        self._kept += [front, keyboard, awake]
        threading.Thread(target=self._screen.keep_looking, name="windows", daemon=True).start()
        AppKit.NSTimer.scheduledTimerWithTimeInterval_repeats_block_(LOOK_AFTER, True, self._tick)
        self._turned()

    def _tick(self, _timer: Any) -> None:
        try:
            if not self._resting or self._tap or self._escape:
                self._look_after()
        except Exception as e:
            traceback.print_exception(e)

    def _look_after(self) -> None:
        """macOS switches taps off by itself, after the screen was unlocked or for no known reason, and does not always say so."""
        if self._tap and (self._resting or not self.sees()):
            self._close()
        if not self._resting and self._tap is None and rights.allowed()["control"]:
            self._open()                                # without the permission the mere try would make macOS ask the person
        hidden = carbon.secure_input()
        # After the first of two it has to hear the second, although that one has stopped the AI already.
        self._esc_is_ours((hidden or self._tap is None) and (self._person.armed or time.monotonic() - self._esc_at < TWICE))
        self._count(hidden)

    def _open(self) -> None:
        tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap, Q.kCGEventTapOptionListenOnly, sum(1 << k for k in HEARD), self._came, None)
        if tap is None:                                 # macOS says that we may, and gives us none all the same
            if not self._refused:
                print("watch: macOS gives us no tap", file=sys.stderr, flush=True)
            self._refused = True
            return
        self._refused = False
        source = Q.CFMachPortCreateRunLoopSource(None, tap, 0)
        Q.CFRunLoopAddSource(Q.CFRunLoopGetMain(), source, Q.kCFRunLoopCommonModes)
        self._at = None
        if self._heard_before:                          # nobody knows what was typed meanwhile
            self._person.gaps += 1
        self._tap, self._heard_before, self._counted = (tap, source), True, quartz.hardware_count(Q.kCGEventKeyDown)

    def _close(self) -> None:
        if self._tap:
            (tap, source), self._tap = self._tap, None
            Q.CGEventTapEnable(tap, False)
            Q.CFRunLoopRemoveSource(Q.CFRunLoopGetMain(), source, Q.kCFRunLoopCommonModes)
            Q.CFMachPortInvalidate(tap)

    def _esc_is_ours(self, wanted: bool) -> None:
        if wanted and not self._escape:
            self._escape = self._hot.add(ESCAPE, 0, self._esc)
        elif not wanted and self._escape:
            self._hot.remove(self._escape)
            self._escape = 0

    def _esc(self, pressed: bool) -> None:
        self._unheard -= pressed
        self._esc_at = time.monotonic()
        self._person.key(ESCAPE, pressed, "escape")

    def _count(self, hidden: bool) -> None:
        """Judged one look later: the counter knows of an Esc a moment before we hear of it as a shortcut."""
        now = quartz.hardware_count(Q.kCGEventKeyDown)
        if hidden and self._tap and self._unheard > 0:
            self._person.key(HIDDEN_KEY, True)
            self._person.key(HIDDEN_KEY, False)
            self._unheard = 0
        self._unheard = min(0, self._unheard) + now - self._counted if hidden else 0
        self._counted = now

    def _turned(self) -> None:
        self._screen.look()
        self._person.turned_to(self._screen.active())

    # ---- our shortcut

    def _other_layout(self) -> None:
        self._layout.forget()
        self._tell_layout()
        if self._combo:                                 # its letter may be on another key now
            self._set_hotkey(self._combo)

    def _set_hotkey(self, combo: Combo) -> None:
        found = keys_of(combo, self._layout)
        self._combo, self._shortcut = combo, (found[0], found[2]) if found else None

    # ---- one event

    def _came(self, _proxy: Any, kind: int, event: Any, _data: Any) -> Any:
        """An exception that left this function would end the whole process."""
        try:
            if kind in OFF:
                self._look_after()
            else:
                self._person.at = happened(Q.CGEventGetTimestamp(event))
                self._take(kind, event)
        except Exception as e:
            traceback.print_exception(e)
        self._person.at = math.inf
        return event

    def _take(self, kind: int, event: Any) -> None:
        field, person = Q.CGEventGetIntegerValueField, self._person
        pid = field(event, Q.kCGEventSourceUnixProcessID)
        p = Q.CGEventGetLocation(event)
        before, now = self._at, time.monotonic()
        self._at = self._screen.place = p.x, p.y
        if pid == person.driver:
            if kind == Q.kCGEventScrollWheel:
                self._scrolled = now
        elif kind in MOVES:                             # a real mouse says how far it went, a remote desktop only where the pointer shall be
            way = math.hypot(field(event, Q.kCGMouseEventDeltaX), field(event, Q.kCGMouseEventDeltaY)) if not pid else math.dist(self._at, before or self._at)
            person.moved(way * person.screen.where().density)
        elif kind == Q.kCGEventScrollWheel:
            # Not a page that rolls on by itself after a push, which may take seconds, and not fingers that only rest there.
            turned = not field(event, Q.kCGScrollWheelEventMomentumPhase) and any(field(event, axis) for axis in TURNED)
            if turned and not (pid and now - self._scrolled < SAME):
                person.wheel()
        elif kind in KEYS:
            self._key(kind, event)
        else:
            self._screen.look_soon()
            button = field(event, Q.kCGMouseEventButtonNumber)
            person.button(NUMBER.get(button, button + 1), *person.screen.where().px(*self._at))

    def _key(self, kind: int, event: Any) -> None:
        code, flags = Q.CGEventGetIntegerValueField(event, Q.kCGKeyboardEventKeycode), Q.CGEventGetFlags(event)
        if kind == Q.kCGEventFlagsChanged:              # with key 0 it comes from the window server, whenever another program gets the keyboard
            if code in MODIFIER_CODES and code in FLAG_OF:
                sides = flags & 0x207F                  # which of the two; a remote desktop does not always say
                self._person.key(code, bool(flags & FLAG_OF[code]) and (not sides or bool(sides & SIDE_OF[code])), "modifier")
        elif self._shortcut != (code, flags & REAL):    # the ui tells about ours
            self._person.key(code, kind == Q.kCGEventKeyDown, "escape" if code == ESCAPE and not flags & REAL else "")
