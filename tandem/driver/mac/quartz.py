"""Everything that we send goes out through here: one event source, one place in the stream, all flags said aloud.

What makes an event of ours an ordinary one for macOS 26 and 27:
- press, drag and release of one click carry the same number, and every click a new one: without that macOS 27 does not move a window
  and does not bring one to the front;
- a drag says how far it went, not only where it is;
- the flags are always set, even when there are none: otherwise the event takes over what somebody holds at this moment, or what the
  event before it had.

Nothing is written into the user data of an event: some programs throw such events away, and tools for smooth scrolling choke on them.
We know our own by the number of our process, which the window server puts on everything that a program posts (0: real hardware).
"""
from __future__ import annotations

import os
import threading
import time

import Quartz as Q

Point = tuple[float, float]

WHERE = Q.kCGSessionEventTap            # like Chrome Remote Desktop. Posted further out (kCGHIDEventTap) they would count as hardware, see hardware_count
LEFT, RIGHT, MIDDLE = 0, 1, 2
DOWN = {LEFT: Q.kCGEventLeftMouseDown, RIGHT: Q.kCGEventRightMouseDown, MIDDLE: Q.kCGEventOtherMouseDown}
UP = {LEFT: Q.kCGEventLeftMouseUp, RIGHT: Q.kCGEventRightMouseUp, MIDDLE: Q.kCGEventOtherMouseUp}
DRAGGED = {LEFT: Q.kCGEventLeftMouseDragged, RIGHT: Q.kCGEventRightMouseDragged, MIDDLE: Q.kCGEventOtherMouseDragged}
PRESSES = tuple(DOWN.values())
MOVES = (Q.kCGEventMouseMoved, *DRAGGED.values())
KEYS_OWN = Q.kCGEventFlagMaskSecondaryFn | Q.kCGEventFlagMaskNumericPad | Q.kCGEventFlagMaskHelp       # say which key it is, not what is held
SYSTEM_DEFINED = 14                     # NSEventTypeSystemDefined: louder, softer, play
ME = os.getpid()


class NoDesktop(Exception):
    """There is no window server to talk to: over ssh, or after a logout."""


def pointer() -> Point:
    """Where the mouse is, in points of the whole desktop: 0,0 is the upper left corner of the main screen, others may lie at negative places."""
    e = Q.CGEventCreate(None)
    if e is None:
        raise NoDesktop("no window server")
    p = Q.CGEventGetLocation(e)
    return p.x, p.y


def hardware_count(*kinds: int) -> int:
    """How many events of these kinds real devices have sent since the window server started. What programs post into the session, such
    as we and most remote desktops do, is not in it."""
    return sum(Q.CGEventSourceCounterForEventType(Q.kCGEventSourceStateHIDSystemState, kind) for kind in kinds)


def held() -> int:
    """The modifiers that are down, whoever holds them. Tells the truth during secure input too, unlike CGEventSourceKeyState."""
    real = Q.kCGEventFlagMaskShift | Q.kCGEventFlagMaskControl | Q.kCGEventFlagMaskAlternate | Q.kCGEventFlagMaskCommand
    return (Q.CGEventSourceFlagsState(Q.kCGEventSourceStateHIDSystemState) | Q.CGEventSourceFlagsState(Q.kCGEventSourceStateCombinedSessionState)) & real


class Echo:
    """Whatever we post comes back through the watcher's tap. That it does proves two things at once: that we may post, and that the
    watcher would see the person as well. When it stays away, nothing more may be done: nobody could stop us."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._sent = {"button": 0, "key": 0}
        self._seen = {"button": 0, "key": 0}
        self.at: dict[int, float] = {}          # kind of event -> when we last sent one

    def sent(self, kind: str) -> None:
        with self._changed:
            self._sent[kind] += 1

    def seen(self, kind: str) -> None:
        with self._changed:
            self._seen[kind] += 1
            self._changed.notify_all()

    def wait(self, kind: str, seconds: float) -> bool:
        """Has everything come back that was sent up to now?"""
        with self._changed:
            goal = self._sent[kind]
            there = self._changed.wait_for(lambda: self._seen[kind] >= goal, seconds)
            if not there:
                self._seen[kind] = goal         # it is lost for good; the next one starts even
            return there


class Hands:
    def __init__(self, echo: Echo) -> None:
        self.echo = echo
        self.flags = 0                          # of the modifiers that we hold: they have to stand on every event, mouse included
        self._source = Q.CGEventSourceCreate(Q.kCGEventSourceStateCombinedSessionState)
        if self._source is None:
            raise NoDesktop("no window server")
        # The person's own mouse and keys must reach us while we act, or nobody could take over.
        Q.CGEventSourceSetLocalEventsSuppressionInterval(self._source, 0.0)
        for state in (Q.kCGEventSuppressionStateSuppressionInterval, Q.kCGEventSuppressionStateRemoteMouseDrag):
            Q.CGEventSourceSetLocalEventsFilterDuringSuppressionState(self._source, Q.kCGEventFilterMaskPermitAllEvents, state)
        self._number = 0
        self._last = 0.0

    # ---- mouse

    def next_number(self) -> int:
        """For a new click: higher than any that the system has given out, and never 0. The field has 16 bits with a sign."""
        self._number = max(self._number, hardware_count(*PRESSES) % 32000) % 32767 + 1
        return self._number

    def mouse(self, kind: int, at: Point, button: int = LEFT, number: int = 0, clicks: int = 0, way: Point = (0, 0)) -> None:
        e = Q.CGEventCreateMouseEvent(self._source, kind, at, button)
        if number:
            Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventNumber, number)
        if kind in MOVES:
            Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventDeltaX, round(way[0]))
            Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventDeltaY, round(way[1]))
        Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventClickState, clicks)
        self._post(e, self.flags, "" if kind in MOVES else "button")

    def wheel(self, down: int, right: int, at: Point) -> None:
        """In points. Positive numbers mean for macOS: up, and to the left."""
        e = Q.CGEventCreateScrollWheelEvent(self._source, Q.kCGScrollEventUnitPixel, 2, -down, -right)
        Q.CGEventSetLocation(e, at)             # the window server may not have worked off the last movement yet
        self._post(e, self.flags, "")

    # ---- keyboard

    def key(self, code: int, pressed: bool, flags: int, own: int = 0, repeat: bool = False) -> None:
        """`own`: the flags that a real keyboard sends with this very key (arrows, F keys). Only with the press: after the release they
        would stay in force for the keys that follow, and Cmd+Space after an arrow key would be no Cmd+Space any more."""
        e = Q.CGEventCreateKeyboardEvent(self._source, code, pressed)
        own |= Q.CGEventGetFlags(e) & KEYS_OWN
        if repeat:
            Q.CGEventSetIntegerValueField(e, Q.kCGKeyboardEventAutorepeat, 1)
        self._post(e, flags | own if pressed else flags, "key")

    def text(self, chunk: str, code: int = 0) -> None:
        """Up to 20 UTF-16 units as one stroke of a key that has nothing to do with them. Programs that look at the key and not at the text
        get an A, which is harmless; with the space bar, which others use, they would press whatever button has the focus."""
        units = len(chunk.encode("utf-16-le")) // 2
        for pressed in (True, False):
            e = Q.CGEventCreateKeyboardEvent(self._source, code, pressed)
            Q.CGEventKeyboardSetUnicodeString(e, units, chunk)
            self._post(e, 0, "key")
            if pressed:
                time.sleep(0.002)               # some programs lose what comes in the same breath

    def media(self, key: int) -> None:
        """Louder, softer, play: these are no key codes but events of their own kind (NX_KEYTYPE_* in ev_keymap.h)."""
        from AppKit import NSEvent
        for state in (0xA, 0xB):
            e = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
                SYSTEM_DEFINED, (0, 0), state << 8, 0, 0, None, 8, key << 16 | state << 8, -1).CGEvent()
            self._post(e, state << 8, "")

    # ----

    def _post(self, e, flags: int, kind: str) -> None:
        Q.CGEventSetFlags(e, flags)
        if kind:
            self.echo.sent(kind)
        self.echo.at[Q.CGEventGetType(e)] = self._last = time.monotonic()
        Q.CGEventPost(WHERE, e)

    def settle(self) -> None:
        """Before the process ends: what is still on its way when the event source goes is lost, and a button would stay down."""
        time.sleep(max(0.0, self._last + 0.1 - time.monotonic()))


def let_go_of_leftovers(hands: Hands) -> None:
    """After a crash in the middle of a drag or a shortcut the session still holds what we pressed, while no real device does.
    Not before the watcher listens: this has to come back through its tap too, or the first click is taken for one that got lost."""
    real, session = Q.kCGEventSourceStateHIDSystemState, Q.kCGEventSourceStateCombinedSessionState
    for button in (LEFT, RIGHT, MIDDLE):
        if Q.CGEventSourceButtonState(session, button) and not Q.CGEventSourceButtonState(real, button):
            hands.mouse(UP[button], pointer(), button, clicks=1)
    stuck = Q.CGEventSourceFlagsState(session) & ~Q.CGEventSourceFlagsState(real)
    for code, flag in ((0x37, Q.kCGEventFlagMaskCommand), (0x38, Q.kCGEventFlagMaskShift), (0x3A, Q.kCGEventFlagMaskAlternate), (0x3B, Q.kCGEventFlagMaskControl)):
        if stuck & flag:
            hands.key(code, False, 0)
