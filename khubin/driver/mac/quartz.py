"""Everything that we send goes out through here: one event source, one place in the stream, all flags said aloud.

What makes an event of ours an ordinary one:
- press, drag and release of one click carry the same number, else macOS 27 leaves a dragged window where it is. Every click gets a new one, as
  from a real mouse;
- a drag says how far it went, not only where it is, and these distances add up to the way;
- the flags are always set, even when there are none: otherwise the event takes over what somebody holds at this moment, or what the event before had.

We know our own by the number of our process, which the window server puts on everything that a program posts (0: a real device). Nothing is written
into the user data of an event: some programs throw such events away, and tools for smooth scrolling choke on them.
"""
from __future__ import annotations

import math
import select
import threading
import time
from typing import Any, Callable

import Quartz as Q

Point = tuple[float, float]

WHERE = Q.kCGSessionEventTap            # posted further out, at kCGHIDEventTap, they would count as hardware: see hardware_count
LEFT, RIGHT, MIDDLE = 0, 1, 2
DOWN = {LEFT: Q.kCGEventLeftMouseDown, RIGHT: Q.kCGEventRightMouseDown, MIDDLE: Q.kCGEventOtherMouseDown}
UP = {LEFT: Q.kCGEventLeftMouseUp, RIGHT: Q.kCGEventRightMouseUp, MIDDLE: Q.kCGEventOtherMouseUp}
DRAGGED = {LEFT: Q.kCGEventLeftMouseDragged, RIGHT: Q.kCGEventRightMouseDragged, MIDDLE: Q.kCGEventOtherMouseDragged}
MOVES = (Q.kCGEventMouseMoved, *DRAGGED.values())
REAL = Q.kCGEventFlagMaskShift | Q.kCGEventFlagMaskControl | Q.kCGEventFlagMaskAlternate | Q.kCGEventFlagMaskCommand
HARDWARE, SESSION = Q.kCGEventSourceStateHIDSystemState, Q.kCGEventSourceStateCombinedSessionState
SYSTEM_DEFINED = 14                     # NSEventTypeSystemDefined: louder, softer, play
ARRIVES = 0.060                         # seconds until the window server has worked off an event: 0.3 ms, 24 at worst


def pointer() -> Point:
    """Where the mouse is, in points of the whole desktop."""
    p = Q.CGEventGetLocation(Q.CGEventCreate(None))
    return p.x, p.y


def hardware_count(*kinds: int) -> int:
    """How many events of these kinds real devices have sent so far. What programs post into the session, such as we, is not in it."""
    return sum(Q.CGEventSourceCounterForEventType(HARDWARE, kind) for kind in kinds)


def held() -> int:
    """The modifiers that are down, whoever holds them."""
    return (Q.CGEventSourceFlagsState(HARDWARE) | Q.CGEventSourceFlagsState(SESSION)) & REAL


_naps = threading.local()


def nap(seconds: float) -> None:
    """Short and exact: macOS makes 10 ms of time.sleep(0.002), to save power."""
    if not hasattr(_naps, "queue"):
        _naps.queue = select.kqueue()
    critical, in_ns = 0x20, 0x04                                        # NOTE_CRITICAL, NOTE_NSECONDS
    timer = select.kevent(1, select.KQ_FILTER_TIMER, select.KQ_EV_ADD | select.KQ_EV_ONESHOT, critical | in_ns, max(1, int(seconds * 1e9)))
    _naps.queue.control([timer], 1, seconds + 1)


def until(what: Callable[[], bool], seconds: float = ARRIVES) -> bool:
    """The window server works off what we post a moment after CGEventPost has returned."""
    end = time.monotonic() + seconds
    while not (there := what()) and time.monotonic() < end:
        nap(0.0002)
    return there


class Hands:
    def __init__(self) -> None:
        self.flags = 0                          # of the modifiers that we hold: they have to stand on every event, mouse included
        self.clicked: tuple[Point, int] | None = None       # the place of the last click and the program there, until a key may have led elsewhere
        self.written = 0.0                      # when we wrote the last character; 0 when we have done something else since
        self._source = Q.CGEventSourceCreate(SESSION)
        if self._source is None:
            raise OSError("no window server")
        # The person's own mouse and keys must get through while we act, or nobody could take over.
        Q.CGEventSourceSetLocalEventsSuppressionInterval(self._source, 0.0)
        for state in (Q.kCGEventSuppressionStateSuppressionInterval, Q.kCGEventSuppressionStateRemoteMouseDrag):
            Q.CGEventSourceSetLocalEventsFilterDuringSuppressionState(self._source, Q.kCGEventFilterMaskPermitAllEvents, state)
        self._number = 0

    # ---- mouse

    def next_number(self) -> int:
        """For a new click: higher than any that the system has given out, and never 0. The field has 16 bits with a sign."""
        self._number = max(self._number, hardware_count(*DOWN.values()) % 32000) % 32767 + 1
        return self._number

    def mouse(self, kind: int, at: Point, button: int = LEFT, number: int = 0, clicks: int = 0, way: Point = (0, 0)) -> None:
        self.written = 0.0
        e = Q.CGEventCreateMouseEvent(self._source, kind, at, button)
        if number:
            Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventNumber, number)
        if kind in MOVES:
            Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventDeltaX, round(way[0]))
            Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventDeltaY, round(way[1]))
        Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventClickState, clicks)
        self._post(e, self.flags)

    def wheel(self, down: int, right: int, at: Point) -> None:
        """In points. Positive numbers mean for macOS: up, and to the left. The setting for natural scrolling is for real devices only."""
        e = Q.CGEventCreateScrollWheelEvent(self._source, Q.kCGScrollEventUnitPixel, 2, -down, -right)
        Q.CGEventSetLocation(e, at)
        self._post(e, self.flags)

    # ---- keyboard

    def key(self, code: int, pressed: bool, flags: int, own: int = 0, repeat: bool = False) -> None:
        """own: the flags that a real keyboard sends with this very key (arrows, F keys). Only with the press: after the release they would stay in
        force for the keys that follow, and Cmd+Space after an arrow key would be no Cmd+Space any more."""
        self.clicked, self.written = None, 0.0
        e = Q.CGEventCreateKeyboardEvent(self._source, code, pressed)
        if repeat:
            Q.CGEventSetIntegerValueField(e, Q.kCGKeyboardEventAutorepeat, 1)
        self._post(e, flags | own if pressed else flags)

    def text(self, piece: str) -> None:
        """Some UTF-16 units as one stroke of a key that has nothing to do with them. Programs that look at the key and not at the text get an A, which
        is harmless; with the space bar, which others use, they would press whatever button has the focus."""
        units = len(piece.encode("utf-16-le")) // 2
        for pressed in (True, False):
            e = Q.CGEventCreateKeyboardEvent(self._source, 0, pressed)
            Q.CGEventKeyboardSetUnicodeString(e, units, piece)
            self._post(e, 0)
            if pressed:
                nap(0.002)                      # some programs lose what comes in the same breath
        self.written = time.monotonic()

    def media(self, key: int) -> None:
        """Louder, softer, play: no key codes but events of their own kind (NX_KEYTYPE_* in ev_keymap.h)."""
        from AppKit import NSEvent
        for state in (0xA, 0xB):
            self._post(NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
                SYSTEM_DEFINED, (0, 0), state << 8, 0, 0, None, 8, key << 16 | state << 8, -1).CGEvent(), state << 8)

    @staticmethod
    def _post(e: Any, flags: int) -> None:
        Q.CGEventSetFlags(e, flags)
        Q.CGEventPost(WHERE, e)


def near(a: Point, b: Point) -> bool:
    return math.dist(a, b) < 1
