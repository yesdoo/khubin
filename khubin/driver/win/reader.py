"""Answers a11y.py from a process of its own: which controls a window has, what is at a point, what has the keyboard.

    names_com      calls to COM
    names_uia      UI Automation
    names_windows  which window lies where
    names_tree     the visible part of a window, in the words of a11y_roles.py
    names_around   what can be used of it, and what it is called when it does not say so itself
    and for all systems, one folder up: a11y_items, what of all that is worth telling

A program that hangs holds up whoever asks it, and such a call cannot be taken back. So every question has a thread, Windows gives up
after some tenths of a second (names_uia.Client), and when nothing helps this whole process is ended and started again. It keeps nothing but
shortcuts.

It rests while nobody uses Khubin: a browser that has been asked once describes all its pages from then on, which costs it time.
"""
from __future__ import annotations

import faulthandler
import os
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from ...wire import Conn
from ..a11y_items import PROMPT, as_element, called, choose, find_secrets, merge, sounds_secret, uncovered
from ..a11y_roles import CONTAINERS, FIELDS, TICKS, USEFUL, R, S, useful
from ..system import inside
from . import names_com, names_files as files, names_windows as windows
from .names_api import EnumProc, user32, winmm
from .names_around import dialogs, name, node_item, once
from .names_com import ComError
from .names_tree import BROWSER, Hands, Reader, Top, of_the_web, read_values, room_for_words, tell, translate, words
from .names_uia import Client, Element, T, detail, line_at_caret

TRUTH = 0.008           # seconds after which a browser has looked up what is really at a point
SOON = 0.045            # and in which it has begun to describe a page, when nobody has asked it before
GET_OBJECT = 0x003D     # WM_GETOBJECT
WALK = 0.85             # share of the time for the walk; the rest is for what those that were chosen contain
LOOK = 0.15             # seconds between two looks at which window is in front
KNOWN_WINDOWS = 50
TITLE_BAR = 48          # css px: as high as those of browsers, with their tabs in it


class Worker:
    def __init__(self) -> None:
        self.client, self.hands = Client(), Hands()
        self.skip: set[int] = set()
        self.met: dict[int, bool] = {}              # windows that have been read before
        self.had: dict[int, Element] = {}           # window -> what had the keyboard there when we last looked
        self.last: tuple[int, int] | None = None    # the last point that a browser was asked about
        self.used = threading.Event()               # somebody uses Khubin just now

    # ---------------------------------------------------------------- everything useful in a window

    def snapshot(self, until: float, xid: int, limit: int, skip: list[int]) -> list[dict]:
        self.skip = set(skip)
        tops, front, above = self._tops(xid) if xid else self._desktop()
        if not tops or windows.hangs(tops[-1].hwnd):
            return []
        h, now = tops[-1].hwnd, time.monotonic()
        self._wake(h)
        reader = Reader(self.client, self.hands, tops, now + WALK * (until - now)).read()
        if tops[-1].cls.startswith(BROWSER) and h not in self.met and not any(n.found for n in reader.nodes) and until - time.monotonic() > 2 * SOON:
            time.sleep(SOON)
            now = time.monotonic()
            reader = Reader(self.client, self.hands, tops, now + WALK * (until - now)).read()
        self._meet(h)
        items = merge(once([i for n in reader.nodes if (i := node_item(n))]))
        items = uncovered(items, [*front, *dialogs(reader.nodes)], above)
        items = choose(items, limit + limit // 2, named=False)
        tell(items)
        name(items, reader.nodes)
        items = [i for i in items if useful(i.role, i.st) and (i.name or i.st & S.SENSITIVE)]
        find_secrets(items, False)
        items = choose(items, limit)
        read_values(self.client, self.hands, items, until)
        return [as_element(i) for i in items]

    def _tops(self, h: int) -> tuple[list[Top], list, list]:
        """A window with its open menus, their places, and those of the windows that lie over it."""
        rect = windows.visible_rect(h)
        if rect is None:
            return [], [], []
        scale, open_ = windows.scale_of(h), windows.popups(h, self.skip)
        return [*(Top(p, r, scale, True) for p, r in open_), Top(h, rect, scale)], [r for _, r in open_], windows.above(h, self.skip)

    def _desktop(self) -> tuple[list[Top], list, list]:
        """The taskbar, and what of the system has the keyboard: Start, its search, the notifications. Or the icons on the desktop."""
        front = user32.GetForegroundWindow() or 0
        shown = [w for w in windows.clients() if w not in self.skip and windows.is_shown(w)]
        bar = user32.FindWindowExW(None, None, "Shell_TrayWnd", None) or 0
        parts = [w for w in dict.fromkeys((front, bar)) if w and w not in self.skip and windows.class_of(w) in windows.DESKTOP]
        tops = [Top(w, r, windows.scale_of(w)) for w in parts if (r := windows.visible_rect(w))]
        behind = front and windows.class_of(front) in ("Progman", "WorkerW")
        return tops, [], [r for w in shown if (r := windows.visible_rect(w))] if behind else []

    def _wake(self, h: int) -> None:
        """Electron programs older than version 39 have no UI Automation of their own; Windows translates for them. They describe their page only
        after somebody has asked for this number, which means nothing else, and then for a name."""
        if h in self.met or not windows.class_of(h).startswith("Chrome_WidgetWin"):
            return

        def look(part: int, _: int) -> int:
            if windows.class_of(part) == "Chrome_RenderWidgetHostHWND":
                user32.SendMessageTimeoutW(part, GET_OBJECT, 0, 1, windows.IF_NOT_HUNG, 50, None)
            return 1

        user32.EnumChildWindows(h, EnumProc(look), 0)

    def _meet(self, h: int) -> None:
        self.met[h] = True
        for known in (self.met, self.had):
            while len(known) > KNOWN_WINDOWS:
                known.pop(next(iter(known)), None)

    # ---------------------------------------------------------------- one thing: under a point, or with the keyboard

    def at(self, until: float, x: int, y: int, skip: list[int]) -> dict:
        self.skip = set(skip)
        h = windows.top_at(x, y, self.skip)
        if not h or windows.hangs(h):
            return {}
        # One of ours that lies over it would answer itself.
        e = self._really_at(h, x, y, until) if h == windows.top_at(x, y) else self._below(h, x, y, until)
        found = self._describe(e, h, until, climb=True) if e else {}
        if found.get("role") == "part" and y - windows.visible_rect(h)[1] < TITLE_BAR * windows.scale_of(h) and (e := self._below(h, x, y, until)):
            return self._describe(e, h, until)              # a title bar answers for its buttons
        return found

    def _really_at(self, h: int, x: int, y: int, until: float) -> Element | None:
        """A browser answers with the last thing that it has really looked up, as long as the point lies in the box of that, or with a guess.
        The truth is there some milliseconds later, for whoever asks again."""
        e = self.client.at(x, y)
        before, self.last = self.last, (x, y)
        if e is None or not of_the_web(e.get_CachedFrameworkId(), windows.class_of(h)):
            return e
        seen = _look_of(e)
        while time.monotonic() + TRUTH + 0.02 < until:
            time.sleep(TRUTH)
            e = self.client.at(x, y) or e
            now, was = _look_of(e), seen
            seen = now
            if now == was and not (before and before != (x, y) and inside(e.get_CachedBoundingRectangle(), *before)):
                break
            before = None                                   # this one has been asked for twice now
        return e

    def _below(self, h: int, x: int, y: int, until: float) -> Element | None:
        rect = windows.visible_rect(h)
        if rect is None:
            return None
        nodes = Reader(self.client, self.hands, [Top(h, rect, windows.scale_of(h))], until - 0.015, (x, y)).read().nodes
        found = [n for n in nodes if n.up and inside(n.seen, x, y)]
        hit = next((n for n in reversed(found) if useful(n.role, n.st)), found[-1] if found else None)
        return self.client.again(hit.ref) if hit else None

    def focused(self, until: float, skip: list[int]) -> dict:
        self.skip = set(skip)
        front = user32.GetForegroundWindow() or 0
        if front in self.skip:                              # our bar has the keyboard; the program behind it gets it back
            h = next((w for w in windows.clients() if w not in self.skip and windows.is_shown(w)), 0)
            e = self.had.get(h)
            e = e and self.client.again(e)
        elif windows.hangs(front):
            return {}
        else:
            h, e = windows.active() or front, self.client.focused()
            self._remember(front, h, e)
        found = self._describe(e, h, until) if e else {}
        return {**found, "commands": True} if files.runs_commands(front) else found

    def _remember(self, front: int, h: int, e: Element | None) -> None:
        """What has the keyboard in a window: for the time when ours has it. Unless another one came to the front in this very moment."""
        if e is not None and front == user32.GetForegroundWindow():
            self.had[h] = e

    def _describe(self, e: Element, h: int, until: float, climb: bool = False) -> dict:
        """`climb`: when this is only the text on a button or link, take the button. Without `app` and `window`: only the driver knows what it calls them."""
        first = best = None
        cls = windows.class_of(h)
        for _ in range(6 if climb else 1):
            d = detail(e)
            role, st = translate(d, cls)
            first = first or (e, d, role, st)
            if useful(role, st) and not (climb and role in FIELDS and not st & S.EDITABLE and cls in files.FOLDERS):      # a column of a list of files: a click there is one on the file
                best = e, d, role, st
                break
            if role in (R.WEB, R.DIALOG) or time.monotonic() > until - 0.01:
                break
            up = self.client.parent(e)
            if up is None:
                break
            e = up
        e, d, role, st = best or first
        own = "" if role in CONTAINERS else called(role, words(d.name)) or called(role, words(d.help))
        secret = sounds_secret(role, own) or d.password
        if role == R.TERMINAL:
            secret = bool(PROMPT.search(line_at_caret(e).rstrip()))
        if role in TICKS and of_the_web(d.framework, cls) and room_for_words(d, windows.scale_of(h)):
            role = R.BUTTON
        kind = R.PASSWORD if secret and role in FIELDS else role
        found = {"role": USEFUL[kind][0] if kind in USEFUL else "part", "name": own, "password": secret,
                 "editable": bool(st & S.EDITABLE) or role in (R.PASSWORD, R.TERMINAL)}
        if d.type in (T.LIST_ITEM, T.DATA_ITEM, T.TREE_ITEM) and (file := _file(h, d.name, until)):
            found["file"] = file
        return found

    # ---------------------------------------------------------------- before anybody asks

    def look_ahead(self) -> None:
        """A browser begins to describe its pages when somebody asks for the first time, and that takes longer than anybody waits for an answer. So it is asked
        as soon as its window comes to the front. And Windows does not tell what has the keyboard inside a program once our bar has it: so we remember that."""
        names_com.begin()
        while self.used.wait():
            try:
                h = user32.GetForegroundWindow() or 0
                if h and h not in self.skip and not _is_ours(h) and not windows.hangs(h):
                    self._remember(h, windows.active() or h, self.client.focused())
                    if windows.class_of(h) in files.FOLDERS:
                        files.folders_of(h)
                    if h not in self.met and (rect := windows.visible_rect(h)):
                        self._wake(h)
                        Reader(self.client, self.hands, [Top(h, rect, windows.scale_of(h))], time.monotonic() + 0.5).read()
                        self._meet(h)
            except ComError:
                pass                                        # the window has gone, or its program does not answer
            except Exception:                               # nobody waits for this, so nobody would notice that it has ended
                say(traceback.format_exc())
            time.sleep(LOOK)


def _is_ours(h: int) -> bool:
    """Our bar may come to the front before the first question has told us which windows are ours. All processes of Khubin are the same program."""
    from .programs_list import path_of
    return path_of(windows.process_of(h)).lower() == sys.executable.lower()


def _file(window: int, shown: str, until: float) -> str:
    try:
        return files.real_name(window, shown, until)
    except ComError as e:                                   # an Explorer that is ending
        say(f"the name of a file: {e}")
        return ""


def say(text: str) -> None:
    print(f"names: {text}", file=sys.stderr, flush=True)


def _look_of(e: Element) -> tuple:
    return e.get_CachedControlType(), e.get_CachedName(), e.get_CachedBoundingRectangle()


# ------------------------------------------------------------------ the process


def main() -> int:
    conn = Conn()
    faulthandler.enable()                                   # a wild address in a program's answer would end this process without a word
    windows.real_pixels()
    winmm.timeBeginPeriod(1)                                # else nobody here can wait for less than 16 ms
    names_com.begin()
    try:
        worker = Worker()
    except OSError as e:
        say(str(e))
        conn.event("ready", bus=False)
        return 1
    conn.event("ready", bus=True, rests=True)
    threading.Thread(target=worker.look_ahead, name="ahead", daemon=True).start()
    answering = ThreadPoolExecutor(4, "ask", names_com.begin)
    methods = {"snapshot": worker.snapshot, "at": worker.at, "focused": worker.focused}

    def answer(message: dict[str, Any]) -> None:
        value = None
        try:
            value = methods[message["m"]](message["until"], **message["p"])
        except ComError:
            pass                                            # the window has gone, or its program does not answer
        except Exception:
            say(traceback.format_exc())
        conn.answer(message["id"], {"value": value, "bus": True})

    for message, _ in conn.messages():
        if message.get("e") == "in_use":
            (worker.used.set if message["p"]["on"] else worker.used.clear)()
        else:
            answering.submit(answer, message)
    os._exit(0)                                             # the driver is gone, and a thread may be stuck in a program that hangs


if __name__ == "__main__":
    sys.exit(main())
