"""Answers a11y.py from a process of its own: which controls a window has, what is at a point, what has the keyboard.

    a11y_api      the accessibility calls of macOS
    a11y_windows  which windows there are, and what lies on top
    a11y_tree     the visible part of a window; a11y_words: what macOS calls the things in it
    a11y_names    what they are called, and what is written in them
    a11y_one      one thing: under a point, or with the keyboard
    and for all systems, one folder up: a11y_roles, the kinds of things there are, and a11y_items, what of all that is worth telling

It starts a second one like itself for the long readings (`lists`), so that these do not hold up the short questions. Each asks macOS from its
main thread alone: Apple nowhere says that its accessibility calls may be used from several.

While somebody uses us, that second one looks which program is in front. A new one is asked for its role at once: with that Chrome, Edge,
Firefox and all Electron programs begin to describe their pages, which takes them a moment. Nothing else has to be switched on.
AXManualAccessibility and AXEnhancedUserInterface are left alone on purpose: the first puts Visual Studio Code into its mode for screen
readers, the second disturbs the moving of windows. While nobody uses us it asks nobody anything: since macOS 27.3 a sign in the menu bar
says that a program controls others, and reading counts as that. A browser, once asked, goes on describing its pages as long as it runs.

A process keeps what macOS has told it about the permission when it was started. So this one asks once, and ends when a permission has
changed, or after a while without one: a11y.py starts another, and that gets the new answer.
"""
from __future__ import annotations

import ctypes
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
from functools import lru_cache
from typing import Any, Callable, Iterator

import HIServices
from Foundation import NSBundle

from ...wire import Conn, encode
from ..a11y_items import Item, as_element, choose, find_secrets, merge, uncovered
from ..a11y_roles import ITEMS, R, S
from ..system import Rect, inside
from . import a11y_api as ax
from . import a11y_one as one
from . import a11y_windows as windows
from .a11y_names import Namer
from .a11y_tree import Clock, Reader, Top, box_of, item_of
from .a11y_windows import DOCK, MENU_BAR, Shown
from .a11y_words import TITLE_BAR
from .apps_files import TERMINALS

ALONE = "lists"         # the word that tells the second process what it is for
PAUSE = 0.25            # seconds between two looks at which program is in front
A_MOMENT = 0.1          # until a program that has just come forward is looked at ahead of any question
AHEAD = 1.0             # that look may take this long, but it ends as soon as a question comes
PATIENCE = 0.1          # seconds for an answer that nobody waits for; a question may come in the meantime
TRIES = 60              # a program that is still starting does not answer yet
SAME_DOCK = 5.0         # seconds; it grows with every program that is started, and may hide itself
STUCK = 1.0             # seconds after which nobody believes any more that the second process will answer
NOT_YET = 60.0          # seconds after which a reader without permission makes room for one that asks macOS anew: right after the Mac has
                        # started the answer can be "no" for a while, and nobody tells when that is over
CHANGED = b"com.apple.tcc.access.changed"       # macOS tells everybody when any permission has changed
SMALLEST_POPUP = 16     # points

CHROMIUM = re.compile(r"com\.google\.Chrome|org\.chromium\.Chromium|com\.microsoft\.edgemac|com\.brave\.Browser|com\.vivaldi\.Vivaldi|"
                      r"com\.operasoftware\.Opera|company\.thebrowser\.", re.I)
GECKO = re.compile(r"org\.mozilla\.|app\.zen-browser\.|net\.waterfox\.|io\.gitlab\.librewolf", re.I)
WEBKIT = {"com.apple.Safari", "com.apple.SafariTechnologyPreview"}
# Programs that are Chrome inside: Slack, Visual Studio Code, Discord; and Spotify.
CHROME_INSIDE = ("Electron Framework.framework", "Chromium Embedded Framework.framework")


@lru_cache(256)
def sort_of(id_: str, folder: str) -> str:
    """How a program has to be read, see Reader."""
    if id_ in TERMINALS:
        return "terminal"
    if id_ in WEBKIT:
        return "webkit"
    if CHROMIUM.match(id_) or folder and any(os.path.isdir(f"{folder}/Contents/Frameworks/{name}") for name in CHROME_INSIDE):
        return "chromium"
    return "gecko" if GECKO.match(id_) else ""


def allowed() -> bool:
    """Since macOS 27.3 the person can allow single programs only, and then the old question says yes as soon as there is one."""
    option = getattr(HIServices, "kAXTrustedCheckOptionTargetBundleIdentifier", None)
    if option is not None and hasattr(HIServices, "kAXTrustedCheckTargetAllApplications"):
        return bool(HIServices.AXIsProcessTrustedWithOptions({option: HIServices.kAXTrustedCheckTargetAllApplications}))
    return bool(HIServices.AXIsProcessTrusted())


def still_allowed() -> bool:
    """What `allowed` answers never changes in a process, but what the calls do changes at once."""
    try:
        ax.get(ax.everything(), "AXFocusedApplication")
    except ax.NoAnswer:
        pass
    except ax.NotAllowed:
        return False
    return True


class Worker:
    def __init__(self, asked: Callable[[], bool] = lambda: False):
        """asked: somebody waits for an answer."""
        self.in_use, self.asked = False, asked
        self.pid, self.since, self.tries, self.ahead = 0, 0.0, 0, False
        self.dock: list[Rect] = []
        self.dock_until = 0.0

    # ---------------------------------------------------------------- between questions

    def idle(self) -> None:
        pid, now = windows.front_pid(), time.monotonic()
        if pid != self.pid:
            self.pid, self.since, self.tries, self.ahead = pid, now, TRIES, False
        if not pid:
            return
        if self.tries:
            ax.patience(PATIENCE)
            self.tries -= 1
            if ax.get(ax.app(pid), "AXRole"):
                self.tries = 0                          # it knows now that somebody wants to know
        elif not self.ahead and now - self.since > A_MOMENT:
            ax.patience(3 * PATIENCE)                   # the first reading of a window takes the longest: programs keep what they have made
            shown = windows.on_screen()
            front = next((s for s in shown if s.pid == pid and s.layer == 0 and min(s.rect[2:]) >= windows.SMALL), None)
            self.snapshot(Clock(now + AHEAD, self.asked), front.number if front else 0, 60, [])
            self.ahead = True

    # ---------------------------------------------------------------- everything useful in a window

    def snapshot(self, clock: Clock, xid: int, limit: int, skip: list[int]) -> list[dict]:
        shown = windows.on_screen()
        front = next((s for s in shown if s.number == xid), None)
        r = self._reader(clock, front.pid if front else windows.front_pid())
        monitors, popups = windows.monitors(), popups_of(shown, front, r.pid, skip)
        covered = covering(shown, front, monitors, skip) + self._dock(shown)
        x, y = min(m[0] for m in monitors), min(m[1] for m in monitors)
        everywhere = x, y, max(m[0] + m[2] for m in monitors) - x, max(m[1] + m[3] for m in monitors) - y
        tops = [top for box in popups if (top := r.popup(box))]
        if r.sort in ("chromium", "gecko"):
            r.ask(ax.get, r.app, "AXRole")              # wakes up its pages, if `idle` has not had the time
        window = r.ask(ax.window, r.app, xid, front.rect) if front else None
        if window is not None:
            tops.append(Top(window, everywhere))
        else:
            tops += [Top(el, everywhere) for el in self._desktop(r, shown)]
        if any(s.layer == MENU_BAR and s.rect[3] < 60 for s in shown) and (bar := r.ask(ax.get, r.app, "AXMenuBar")) is not None:
            tops.append(Top(bar, everywhere))
        r.walk(tops)
        self.ahead &= not r.cut                         # what there was no time for is read afterwards, so that the next answer is complete
        return [as_element(i) for i in self._told(r, limit, popups, covered if front else [])]

    def _desktop(self, r: Reader, shown: list[Shown]) -> Iterator[Any]:
        """Without a window: the icons on the desktop, when the Finder is in front, and the Dock."""
        yield from r.ask(ax.some, r.app, "AXChildren", 0, 20) or []
        if dock := dock_of(shown):
            yield from r.ask(ax.some, ax.app(dock), "AXChildren", 0, 5) or []

    def _dock(self, shown: list[Shown]) -> list[Rect]:
        """Where the Dock covers a window. The window that it is drawn in is as large as the screen, so it has to be asked itself."""
        if time.monotonic() > self.dock_until and (dock := dock_of(shown)):
            self.dock_until = time.monotonic() + SAME_DOCK
            try:
                self.dock = [box for el in ax.some(ax.app(dock), "AXChildren", 0, 1) or [] if (box := box_of(ax.several(el, ("AXPosition", "AXSize"))))]
            except ax.NoAnswer:
                pass                                    # it is not worth another question
        return self.dock

    def _told(self, r: Reader, limit: int, popups: list[Rect], covered: list[Rect]) -> list[Item]:
        items = merge([i for n in r.nodes if (i := item_of(n, r.sort == "terminal"))])
        items = _without_alternates(items)
        items = uncovered(items, [*popups, *(n.seen for n in r.nodes if n.is_dialog and n.up)], covered)
        if len(items) > limit:                          # the three buttons of every window say the least
            items = [i for i in items if i.page.kind not in TITLE_BAR]
        items = choose(items, 2 * limit, named=False)   # what follows costs time
        namer = Namer(r)
        namer.name([i for i in items if not i.name])
        items = [i for i in items if i.name or i.st & S.SENSITIVE and i.role not in {*ITEMS, R.MENU_ITEM}]          # a row without any text says nothing
        rows = {id(i.page): i.name for i in items if i.role in ITEMS}
        # System Settings has a button in every line of its list that says the same as the line.
        items = [i for i in items if i.role != R.BUTTON or not any(rows.get(id(a)) == i.name for a in i.page.above())]
        find_secrets(items, False)
        items = choose(items, limit)
        namer.read_values(items)
        return items

    # ---------------------------------------------------------------- one thing

    def at(self, clock: Clock, x: int, y: int, skip: list[int]) -> dict:
        shown = windows.on_screen()
        number = windows.top_at(x, y, skip, shown)
        hit = next((s for s in shown if s.number == number), None)
        if hit and hit.layer != MENU_BAR and ((found := one.at(r := self._reader(clock, hit.pid), x, y)) or r.silent):
            return found
        if any(s.layer == MENU_BAR and inside(s.rect, x, y) for s in shown):             # drawn by the window server, but it belongs to the program in front
            r = self._reader(clock, windows.front_pid())
            if (bar := r.ask(ax.get, r.app, "AXMenuBar")) is not None and (found := one.under(r, bar, x, y)):
                return found
        # The inside of a window may belong to another program than the window, and the desktop with its icons is not in the list. macOS finds
        # these; it could also find our own drawing on top.
        el = ax.at(ax.everything(), x, y)
        pid = ax.pid_of(el) if el is not None else 0
        if not pid or pid in {s.pid for s in shown if s.number in skip}:
            return {}
        return one.describe(self._reader(clock, pid), el)

    def focused(self, clock: Clock, skip: list[int]) -> dict:
        shown, pid = windows.on_screen(), windows.keyboard_pid()
        ours = {s.pid for s in shown if s.number in skip}
        if pid in ours:                                 # our own bar has the keyboard; the program behind it gets it back
            pid = next((s.pid for s in shown if s.pid not in ours and s.layer == 0 and min(s.rect[2:]) >= windows.SMALL), 0)
        return one.focused(self._reader(clock, pid)) if pid else {}

    def _reader(self, clock: Clock, pid: int) -> Reader:
        return Reader(clock, pid, sort_of(*windows.program(pid)))


def _without_alternates(items: list[Item]) -> list[Item]:
    """An entry of a menu that is only there while Option is held has the place of another: "Close All" that of "Close"."""
    seen: set = set()
    return [i for i in items if i.role != R.MENU_ITEM or i.box not in seen and not seen.add(i.box)]


def dock_of(shown: list[Shown]) -> int:
    return next((s.pid for s in shown if windows.program(s.pid)[0] == DOCK), 0)


def popups_of(shown: list[Shown], front: Shown | None, pid: int, skip: list[int]) -> list[Rect]:
    """Menus, popovers, lists of suggestions: what a program shows above its window in front, topmost first."""
    above = shown[:shown.index(front)] if front else [s for s in shown if s.layer > MENU_BAR]
    return [s.rect for s in above if s.pid == pid and s.number not in skip and s.layer != MENU_BAR and min(s.rect[2:]) >= SMALLEST_POPUP][:6]


def covering(shown: list[Shown], front: Shown | None, monitors: list[Rect], skip: list[int]) -> list[Rect]:
    """What other programs have in front of the window. One that is as large as a monitor is left out: that is a drawing through
    which one sees and clicks, or the Dock, whose window may be so large."""
    above = shown[:shown.index(front)] if front else []
    return [s.rect for s in above if s.pid != front.pid and s.number not in skip and 0 <= s.layer < MENU_BAR and s.alpha > 0.3
            and not any(s.rect[2] * s.rect[3] > 0.9 * m[2] * m[3] for m in monitors)]


# ------------------------------------------------------------------ the process


class Lists:
    """The second process: it gets the long readings, and its answers go out as they come."""

    def __init__(self, conn: Conn):
        self.conn, self.ready = conn, threading.Event()
        self.due: dict[int, float] = {}
        self.proc = subprocess.Popen([sys.executable, "-m", __spec__.name, ALONE], bufsize=0, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        threading.Thread(target=self._listen, name="lists", daemon=True).start()

    def send(self, message: dict) -> None:
        now = time.monotonic()
        if any(now > due + STUCK for due in list(self.due.values())):          # the other thread takes away what has come
            leave("the second process does not answer any more")
        if "id" in message:
            self.due[message["id"]] = message["until"]
        self.proc.stdin.write(encode(message))

    def _listen(self) -> None:
        for line in self.proc.stdout:
            if "id" not in (answer := json.loads(line)):
                self.ready.set()
                continue
            self.due.pop(answer["id"], None)
            self.conn.send(answer)
        leave("the second process has ended")


def leave(why: str) -> None:
    """At once and from any thread: a11y.py starts another, and what we have started ends when it hears nothing any more."""
    print(f"a11y: {why}", file=sys.stderr, flush=True)
    os._exit(1)


def when_a_permission_changes(tell: Callable[[], None]) -> None:
    fd, token = ctypes.c_int(-1), ctypes.c_int(-1)
    register = ctypes.CDLL("/usr/lib/libSystem.B.dylib").notify_register_file_descriptor
    register.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_int), ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
    if register(CHANGED, ctypes.byref(fd), 0, ctypes.byref(token)):
        return
    while os.read(fd.value, 4):
        time.sleep(0.3)                                 # the news comes a moment before the answer is right
        tell()


def not_in_the_dock() -> None:
    """A Python that asks the window server something counts as a program, and would hop in the Dock."""
    NSBundle.mainBundle().infoDictionary()["LSBackgroundOnly"] = "1"


def main() -> int:
    not_in_the_dock()
    alone, conn, todo = ALONE in sys.argv[1:], Conn(), queue.SimpleQueue()
    lists = None if alone else Lists(conn)
    ctypes.CDLL(None).pthread_set_qos_class_self_np(0x21, 0)            # QOS_CLASS_USER_INTERACTIVE: else macOS lets a wait of 70 ms last 140
    if not alone:                                       # before we ask, so that nothing is missed
        threading.Thread(target=when_a_permission_changes, args=(lambda: todo.put({"e": "permission"}),), name="permission", daemon=True).start()

    def hear() -> None:
        for m, _ in conn.messages():
            if lists and (m.get("m") == "snapshot" or "e" in m):
                lists.send(m)
            else:
                todo.put(m)
        todo.put(None)

    may, born, worker = allowed(), time.monotonic(), Worker(lambda: not todo.empty())
    methods = {"snapshot": worker.snapshot, "at": worker.at, "focused": worker.focused}

    def answer(m: dict) -> Any:
        clock = Clock(m["until"])
        if clock.over() or not may:
            return None                                 # nobody waits for it any more, or there is nothing to be had
        ax.patience(clock.left())
        try:
            return methods[m["m"]](clock, **m["p"])
        except (ax.NoAnswer, ax.NotAllowed):
            return None
        except Exception:                               # one strange window must not end the reader
            traceback.print_exc()
            return None

    if lists and not lists.ready.wait(5):
        leave("the second process does not start")
    conn.event("ready", bus=may, rests=True)
    threading.Thread(target=hear, name="pipe", daemon=True).start()
    while may or time.monotonic() - born < NOT_YET:
        try:
            m = todo.get(timeout=PAUSE if worker.in_use else 5.0)
        except queue.Empty:
            m = {}
        with windows.pool():
            if m is None:
                return 0
            if "id" in m:
                conn.answer(m["id"], {"value": answer(m), "bus": may})
            elif m.get("e") == "permission":            # of any program, but it may have been ours
                if not may or not still_allowed():
                    leave("the permission has changed")
            elif m:
                worker.in_use, worker.pid = m["p"]["on"], 0
            elif worker.in_use and may:
                try:
                    worker.idle()
                except (ax.NoAnswer, ax.NotAllowed):
                    pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
