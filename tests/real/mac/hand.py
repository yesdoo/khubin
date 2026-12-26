"""Stands for a person: another process that posts into the HID stream, where only real devices and a few programs do. python hand.py; on stdin one of
move, wheel, click X Y, key CODE [FLAGS], esc2. It prints when it has done so (time.monotonic(), one clock for all processes of a Mac)."""
import sys
import time

import Quartz as Q

SOURCE = Q.CGEventSourceCreate(Q.kCGEventSourceStateHIDSystemState)


def post(e, flags=0):
    Q.CGEventSetFlags(e, flags)
    Q.CGEventPost(Q.kCGHIDEventTap, e)


def key(code, flags=0):
    for down in (True, False):
        post(Q.CGEventCreateKeyboardEvent(SOURCE, code, down), flags)
        time.sleep(0.02)


for line in sys.stdin:
    what, *about = line.split()
    p = Q.CGEventGetLocation(Q.CGEventCreate(None))
    at = time.monotonic()
    if what == "move":
        for i in range(1, 4):
            e = Q.CGEventCreateMouseEvent(SOURCE, Q.kCGEventMouseMoved, (p.x + 7 * i, p.y + 3 * i), 0)
            Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventDeltaX, 7)
            post(e)
    elif what == "wheel":
        post(Q.CGEventCreateScrollWheelEvent(SOURCE, Q.kCGScrollEventUnitLine, 1, -1))
    elif what == "click":
        for kind in (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp):
            post(Q.CGEventCreateMouseEvent(SOURCE, kind, (float(about[0]), float(about[1])), 0))
            time.sleep(0.02)
    elif what == "key":
        key(int(about[0]), int(about[1]) if about[1:] else 0)
    elif what == "esc2":
        key(0x35)
        time.sleep(0.1)
        key(0x35)
    print(at, flush=True)
