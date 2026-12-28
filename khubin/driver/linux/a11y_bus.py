"""Questions to programs over the accessibility bus (AT-SPI): many at a time, and never waited for longer than allowed.

A program answers in its own main loop. A hung one never does, so nothing here waits for a single answer: calls go out in
batches, and a request ends when its time is up, with whatever has come in. A call costs 25 microseconds when many are
under way together, and ten times that when each waits for the last.
"""
from __future__ import annotations

import os
import sys
import time
import traceback
from functools import partial
from typing import Any, Callable, Generator, Iterable, Iterator

import dbus.bus
import dbus.lowlevel
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

from .x11 import Display

Ref = tuple[str, str]                               # (the program's name on the bus, the object's path)
Call = tuple[str, str, str, str, str, tuple]        # name, path, interface, method, signature, arguments
Work = Generator[list[Call], list, Any]             # yields batches of calls, gets the answers, returns the result

ACCESSIBLE = "org.a11y.atspi.Accessible"
APPLICATION = "org.a11y.atspi.Application"
COLLECTION = "org.a11y.atspi.Collection"
COMPONENT = "org.a11y.atspi.Component"
TEXT = "org.a11y.atspi.Text"
VALUE = "org.a11y.atspi.Value"
CACHE, CACHE_PATH = "org.a11y.atspi.Cache", "/org/a11y/atspi/cache"
REGISTRY: Ref = ("org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root")
DAEMON: Ref = ("org.freedesktop.DBus", "/org/freedesktop/DBus")
SCREEN, IN_PARENT = dbus.UInt32(0), dbus.UInt32(2)  # what a position is relative to
AT_ONCE = 0.1           # seconds within which several things take the keyboard together
SOON = 0.03             # seconds for an answer without which we can do
MOST_SLACK = 0.03
SILENT = 1.0            # a program that has not answered for this long is asked whether it is there at all; a browser that is
                        # loading a page is often away for half a second


# ------------------------------------------------------------------ questions and answers


def ask(ref: Ref, interface: str, method: str, signature: str = "", *args: Any) -> Call:
    return ref[0], ref[1], interface, method, signature, args


def prop(ref: Ref, name: str, interface: str = ACCESSIBLE) -> Call:
    return ref[0], ref[1], "org.freedesktop.DBus.Properties", "Get", "ss", (interface, name)


def state(ref: Ref) -> Call:
    return ref[0], ref[1], ACCESSIBLE, "GetState", "", ()


def role(ref: Ref) -> Call:
    return ref[0], ref[1], ACCESSIBLE, "GetRole", "", ()


def kids(ref: Ref) -> Call:
    return ref[0], ref[1], ACCESSIBLE, "GetChildren", "", ()


def extents(ref: Ref, relative_to: int = SCREEN) -> Call:
    return ref[0], ref[1], COMPONENT, "GetExtents", "u", (relative_to,)


def at_point(ref: Ref, x: float, y: float) -> Call:
    """What is at a point inside `ref`, which is in the program's own idea of screen coordinates."""
    return ref[0], ref[1], COMPONENT, "GetAccessibleAtPoint", "iiu", (round(x), round(y), SCREEN)


def text(ref: Ref, start: int = 0, end: int = -1) -> Call:
    return ref[0], ref[1], TEXT, "GetText", "ii", (start, end)


def matches(ref: Ref, roles: Iterable[int], states: int, most: int) -> Call:
    """Everything below `ref` that has one of the roles and all of the states."""
    def words(bits: int, n: int) -> dbus.Array:
        parts = [bits >> 32 * i & 0xFFFFFFFF for i in range(n)]
        return dbus.Array([dbus.Int32(p - (p >> 31 << 32)) for p in parts], signature="i")
    every, some = dbus.Int32(1), dbus.Int32(2)
    rule = dbus.Struct((words(states, 2), every, dbus.Dictionary({}, signature="ss"), every,
                        words(sum(1 << r for r in set(roles)), 5), some, dbus.Array([], signature="s"), every, False),
                       signature="aiia{ss}iaiiasib")
    return ask(ref, COLLECTION, "GetMatches", "(aiia{ss}iaiiasib)uib", rule, dbus.UInt32(1), dbus.Int32(most), True)


def as_ref(value: Any) -> Ref | None:
    """An object reference from an answer, None for the bus's way of saying "nothing"."""
    if not value or not value[0] or str(value[1]).endswith("/null"):
        return None
    return str(value[0]), str(value[1])


def as_refs(values: Any) -> list[Ref]:
    return [r for v in values or () if (r := as_ref(v))]


def as_bits(value: Any) -> int:
    return int(value[0]) | int(value[1]) << 32 if value and len(value) > 1 else 0


# ------------------------------------------------------------------ the connection


class Bus:
    """Sending never waits; answers arrive in the main loop. It also keeps an ear on where the keyboard goes."""

    def __init__(self, display: Display):
        self._display = display
        self._loop = DBusGMainLoop()
        self._conn: dbus.bus.BusConnection | None = None
        self._tried = -1e9
        self._owed: dict[str, list] = {}        # program -> [answers it owes us, since when without giving any]
        # program -> what took the keyboard there last, the newest at the end, and whether it still has it. LibreOffice
        # names several things in one go: a line of text, the box it is in, and the pane around that.
        self.focus: dict[str, dict[str, bool]] = {}
        self._moved: dict[str, float] = {}      # program -> when
        self.cell: dict[str, tuple[str, Ref]] = {}      # program -> (its table, the current cell of that)
        self.slack: dict[str, float] = {}       # kind of request -> see Job
        self.moved: Callable[[], None] = lambda: None               # something has taken the keyboard
        self.gone: Callable[[str], None] = lambda name: None        # a program has ended
        self.lost: Callable[[], None] = lambda: None                # the bus itself has

    def connect(self) -> bool:
        """True when there is an accessibility bus. After a failure it tries again, but not more than once in 3 s."""
        if self._conn is not None:
            return True
        if time.monotonic() - self._tried < 3:
            return False
        self._tried = time.monotonic()
        for address in self._addresses():
            try:
                self._conn = dbus.bus.BusConnection(address, mainloop=self._loop)
                break
            except dbus.DBusException as e:
                print(f"a11y: no bus at {address}: {e}", file=sys.stderr)
        if self._conn is None:
            return False
        self._conn.add_message_filter(self._signal)
        for rule in ("type='signal',interface='org.a11y.atspi.Event.Object',member='StateChanged',arg0='focused'",
                     "type='signal',interface='org.a11y.atspi.Event.Focus'",
                     "type='signal',interface='org.a11y.atspi.Event.Object',member='ActiveDescendantChanged'",
                     "type='signal',interface='org.freedesktop.DBus',member='NameOwnerChanged'"):
            self._conn.add_match_string_non_blocking(rule)
        # Programs send only the events somebody has registered for.
        for event in ("object:state-changed:focused", "focus:", "object:active-descendant-changed"):
            self.send((REGISTRY[0], "/org/a11y/atspi/registry", "org.a11y.atspi.Registry", "RegisterEvent", "sass",
                       (event, dbus.Array([], signature="s"), "")), lambda answer: None)
        return True

    def _addresses(self) -> Iterator[str]:
        if address := os.environ.get("AT_SPI_BUS_ADDRESS") or self._display.text(self._display.root, "AT_SPI_BUS"):
            yield address
        try:
            session = dbus.SessionBus(private=True)
            yield str(session.call_blocking("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress", "", (), timeout=2))
            session.close()
        except dbus.DBusException as e:
            print(f"a11y: the session has no accessibility bus: {e}", file=sys.stderr)

    def _signal(self, conn: Any, message: Any) -> int:
        if message.get_type() == dbus.lowlevel.MESSAGE_TYPE_SIGNAL:
            member, args, sender = message.get_member(), message.get_args_list(), str(message.get_sender())
            if member == "Focus" or member == "StateChanged" and args and args[0] == "focused":
                self._focus_moved(sender, str(message.get_path()), member == "Focus" or bool(args[1]))
            elif member == "ActiveDescendantChanged" and len(args) > 3 and (cell := as_ref(args[3])):
                self.cell[sender] = str(message.get_path()), cell
            elif member == "NameOwnerChanged" and len(args) == 3 and not args[2]:
                for known in (self.focus, self._moved, self.cell, self._owed):
                    known.pop(str(args[0]), None)
                self.gone(str(args[0]))
            elif member == "Disconnected":
                print("a11y: the accessibility bus has gone", file=sys.stderr)
                self.lost()
        return dbus.lowlevel.HANDLER_RESULT_NOT_YET_HANDLED

    def _focus_moved(self, program: str, path: str, gained: bool) -> None:
        trail = self.focus.setdefault(program, {})
        if not gained:
            if path in trail:
                trail[path] = False
            return
        if time.monotonic() - self._moved.get(program, 0.0) > AT_ONCE:
            trail.clear()
        self._moved[program] = time.monotonic()
        trail.pop(path, None)
        trail[path] = True
        self.moved()

    def send(self, call: Call, done: Callable[[Any], None]) -> Any:
        """Send a call; `done` gets its value, or None when it failed. Returns something with cancel()."""
        name, path, interface, method, signature, args = call
        message = dbus.lowlevel.MethodCallMessage(name, path, interface, method)
        if args:
            message.append(*args, signature=signature)
        debt = self._owed.setdefault(name, [0, 0.0])
        if not debt[0]:
            debt[1] = time.monotonic()
        debt[0] += 1

        def answered(reply: Any) -> None:
            debt[0], debt[1] = debt[0] - 1, time.monotonic()
            if reply.get_type() != dbus.lowlevel.MESSAGE_TYPE_METHOD_RETURN:
                return done(None)
            values = reply.get_args_list()
            done(values[0] if len(values) == 1 else values)

        return self._conn.send_message_with_reply(message, answered, 60)

    def silent(self, name: str) -> bool:
        """This program has not answered anything for a while although it was asked."""
        count, since = self._owed.get(name, (0, 0.0))
        return count > 0 and time.monotonic() - since > SILENT


# ------------------------------------------------------------------ requests


class Patient(list):
    """A batch that is not waited for longer than `seconds`. `keep` gets every answer, also one that comes too late."""

    def __init__(self, calls: Iterable[Call], seconds: float, keep: Callable[[int, Any], None] | None = None):
        super().__init__(calls)
        self.seconds, self.keep = seconds, keep


class Pause(Patient):
    def __init__(self, seconds: float):
        super().__init__((), seconds)


class Job:
    """One request. Its generator yields batches of calls and gets a list of answers back, None where none came.

    When the time is up the generator is run to its end at once: every further batch answers None without being sent.
    That takes a few milliseconds, and many more on a busy computer, where an answer that comes too late is lost as a whole.
    So a job stops as much earlier as the last ones of its kind were late (`bus.slack`).

    Several jobs can be under way together, so a look at the whole window does not hold up "is this a password field?".
    """

    def __init__(self, bus: Bus, until: float, done: Callable[[Any], None], kind: str = ""):
        self._bus, self._until, self._done, self._kind = bus, until - bus.slack.get(kind, 0.0), done, kind
        self._work: Work | None = None
        self._round = self._missing = 0
        self._answers: list = []
        self._timer = 0
        self.late = False

    def start(self, work: Work) -> None:
        self._work = work
        self._timer = GLib.timeout_add(max(0, round(self.left() * 1000)), self._time_up)
        self._go(None)

    def left(self) -> float:
        """Seconds until the answer is due."""
        return self._until - time.monotonic()

    def _go(self, answers: list | None) -> None:
        while True:
            try:
                batch = self._work.send(answers)
            except StopIteration as end:
                return self._finish(end.value)
            except Exception:
                traceback.print_exc()
                return self._finish(None)
            answers = [None] * len(batch)
            if (batch or isinstance(batch, Pause)) and not self.late and self._send(batch):
                return

    def _send(self, batch: list[Call]) -> bool:
        self._round += 1
        self._answers, self._missing = [None] * len(batch), len(batch) or 1
        patient = batch if isinstance(batch, Patient) else None
        keep = patient.keep if patient else None
        try:
            for i, call in enumerate(batch):
                self._bus.send(call, partial(self._answer, self._round, i, keep))
        except (dbus.DBusException, AttributeError) as e:       # the connection has just been lost
            print(f"a11y: cannot send: {e}", file=sys.stderr)
            self._round += 1
            return False
        if patient is not None:
            GLib.timeout_add(max(0, round(patient.seconds * 1000)), self._stop_waiting, self._round)
        return True

    def _answer(self, round_: int, i: int, keep: Callable[[int, Any], None] | None, value: Any) -> None:
        if keep:
            keep(i, value)
        if round_ != self._round or self.late:
            return
        self._answers[i] = value
        self._missing -= 1
        if not self._missing:
            self._go(self._answers)

    def _stop_waiting(self, round_: int) -> bool:
        """This batch has had its time."""
        if round_ == self._round and self._missing and not self.late:
            self._round += 1
            self._go(self._answers)
        return False

    def give_up(self) -> None:
        """End now, with what there is."""
        if self._timer:
            GLib.source_remove(self._timer)
            self._time_up()

    def _time_up(self) -> bool:
        self._timer = 0
        self.late = True
        self._go(self._answers)
        return False

    def _finish(self, value: Any) -> None:
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        self._done(value)
        slack = self._bus.slack
        slack[self._kind] = min(MOST_SLACK, max(0.7 * slack.get(self._kind, 0.0), time.monotonic() - self._until))
