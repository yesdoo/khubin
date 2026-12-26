"""Answers driver/a11y.py on Windows, from a process of its own: which controls a window has, what is at a point, what has the keyboard,
and what runs in a terminal. Same questions and answers as driver/a11y_worker.py.

    com.py         calls to COM
    uia.py         UI Automation
    uia_tree.py    the visible part of a window, in the words of a11y_roles.py
    a11y_choose.py what of all that is worth telling (shared with Linux)

A program that hangs holds up whoever asks it, and such a call cannot be taken back. So every question has a thread, Windows gives up
after some tenths of a second (uia.Client), and when nothing helps this whole process is ended and started again. It keeps nothing.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

import com
import terminals_win
import windows_win
from a11y_choose import (PROMPT, as_element, called, choose, dialogs, find_secrets, inside, label_beside, labels_inside, merge, node_item, sounds_secret,
                         tidy, uncovered)
from a11y_roles import CONTAINERS, FIELDS, TICKS, USEFUL, R, S, useful
from com import ComError
from uia import Client, Detail, Element, T, detail, line_at_caret
from uia_tree import BROWSER, HANDS, Reader, Searches, Top, begin_thread, of_the_web, read_values, refresh, translate
from winapi import EnumProc, user32

TRUTH = 0.008           # seconds after which a browser has looked up what is really at a point
SOON = 0.045            # and in which it has begun to describe a page, when nobody has asked it before
GET_OBJECT = 0x003D
WALK = 0.6              # share of the time for the walk; the rest is for what those that were chosen contain
LOOK = 0.15             # seconds between two looks at which window is in front


class Worker:
    def __init__(self) -> None:
        self.client = Client()
        self.hands = ThreadPoolExecutor(HANDS, "hand", begin_thread)
        self.skip: set[int] = set()
        self.met: dict[int, bool] = {}              # browsers that have been asked before
        self.had: dict[int, Element] = {}           # window -> what had the keyboard there when we last looked
        self.last: tuple[int, int] | None = None    # the last point that a browser was asked about
        self.searches = Searches()
        self.idle = threading.Event()               # set when an answer has gone out, and nobody waits

    # ---------------------------------------------------------------- everything useful in a window

    def snapshot(self, until: float, xid: int, limit: int, skip: list[int]) -> list[dict]:
        self.skip = set(skip)
        h = xid or user32.GetForegroundWindow() or 0
        rect = windows_win.visible_rect(h) if h else None
        if rect is None or windows_win.hangs(h):
            return []
        scale = (user32.GetDpiForWindow(h) or 96) / 96
        open_ = windows_win.popups(h, self.skip) if xid else []
        tops = [*(Top(p, r, scale, True) for p, r in open_), Top(h, rect, scale)]
        self._wake(h)
        reader = self._walk(tops, time.monotonic() + WALK * (until - time.monotonic()))
        if tops[-1].cls.startswith(BROWSER) and h not in self.met and not any(p.kids for p in reader.pages) and until - time.monotonic() > SOON:
            time.sleep(SOON)
            reader = self._walk(tops, time.monotonic() + WALK * (until - time.monotonic()))
        self.met[h] = True
        late = lambda: time.monotonic() > until
        items = merge(once([i for n in [*reader.nodes, *reader.lines] if (i := node_item(n))]))
        items = uncovered(items, [*(r for _, r in open_), *dialogs(reader.nodes)], windows_win.above(h, self.skip) if xid else [])
        items = refresh(self.client, choose(items, limit + limit // 2, named=False), late, self.hands)
        name_from_around(items, reader.nodes)
        items = [i for i in items if useful(i.role, i.st) and (i.name or i.st & S.SENSITIVE)]
        find_secrets(items, False)
        items = choose(items, limit)
        read_values(self.client, items, late)
        self.idle.set()
        return [as_element(i) for i in items]

    def _walk(self, tops: list[Top], until: float) -> Reader:
        return Reader(self.client, tops, lambda: time.monotonic() > until, pool=self.hands, searches=self.searches,
                      spare=lambda: 0.8 * (until - time.monotonic())).read()

    def _wake(self, h: int) -> None:
        """Electron programs older than version 39 have no UI Automation of their own; Windows translates for them. They describe their page only
        after somebody has asked for this number, which means nothing else, and then for a name."""
        if h in self.met or not windows_win.class_of(h).startswith("Chrome_WidgetWin"):
            return

        def look(part: int, _: int) -> int:
            if windows_win.class_of(part) == "Chrome_RenderWidgetHostHWND":
                user32.SendMessageTimeoutW(part, GET_OBJECT, 0, 1, windows_win.IF_NOT_HUNG, 50, None)
            return 1

        user32.EnumChildWindows(h, EnumProc(look), 0)

    # ---------------------------------------------------------------- one thing: under a point, or with the keyboard

    def at(self, until: float, x: int, y: int, skip: list[int]) -> dict:
        self.skip = set(skip)
        h = windows_win.top_at(x, y, self.skip)
        if not h:
            return {}
        if h != windows_win.top_at(x, y):                   # one of ours lies over it, and would answer
            e = self._below(h, x, y, until)
        else:
            e = self._really_at(h, x, y, until)
        return self._describe(e, h, until, climb=True) if e else {}

    def _really_at(self, h: int, x: int, y: int, until: float) -> Element | None:
        """A browser answers with the last thing that it has really looked up, as long as the point lies in the box of that, or with a guess.
        The truth is there some milliseconds later, for whoever asks again."""
        e = self.client.at(x, y)
        before, self.last = self.last, (x, y)
        if e is None or not of_the_web(e.get_CachedFrameworkId(), windows_win.class_of(h)):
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
        rect = windows_win.visible_rect(h)
        if rect is None:
            return None
        reader = Reader(self.client, [Top(h, rect, 1.0)], lambda: time.monotonic() > until - 0.015, (x, y), self.hands).read()
        found = [n for n in [*reader.nodes, *reader.lines] if n.up and inside(n.seen, x, y)]
        hit = next((n for n in reversed(found) if useful(n.role, n.st)), found[-1] if found else None)
        return self.client.again(hit.ref) if hit else None

    def focused(self, until: float, skip: list[int]) -> dict:
        self.skip = set(skip)
        front = user32.GetForegroundWindow() or 0
        if front in self.skip:                              # our bar has the keyboard; the program behind it gets it back
            h = next((w for w in windows_win.clients() if w not in self.skip and windows_win.is_shown(w)), 0)
            e = self.had.get(h)
            if e is None:
                return {}
            e = self.client.again(e)
        else:
            h, e = windows_win.active(), self.client.focused()
            if e is not None and h:
                self.had[h] = e
        return self._describe(e, h, until) if e else {}

    def note(self, until: float) -> dict:
        """Something of ours is about to take the keyboard: remember who has it. The driver asks this when it sees the shortcut or a click on
        our bar, which is before the bar gets it."""
        h = windows_win.active()
        if h and h not in self.skip and (e := self.client.focused()) is not None:
            self.had[h] = e
        while len(self.had) > 20:
            del self.had[next(iter(self.had))]
        return {}

    def runs(self, until: float, xid: int) -> str | None:
        """What runs in a terminal: see terminals_win.py."""
        def line() -> str:
            e = self.client.focused()
            return line_at_caret(e) if e is not None else ""
        return terminals_win.in_front(xid, line)

    def _describe(self, e: Element, h: int, until: float, climb: bool = False) -> dict:
        """`climb`: when this is only the text on a button or link, take the button."""
        first = best = None
        for _ in range(6 if climb else 1):
            d = detail(e)
            role, st = translate(d, windows_win.class_of(h))
            first = first or (e, d, role, st)
            if useful(role, st):
                best = e, d, role, st
                break
            if role in (R.WEB, R.DIALOG) or time.monotonic() > until - 0.01:
                break
            up = self.client.parent(e, self.client.detail)
            if up is None:
                break
            e = up
        e, d, role, st = best or first
        name = "" if role in CONTAINERS else called(role, d.name) or called(role, d.help)
        secret = sounds_secret(role, name) or d.password
        if role == R.TERMINAL:
            secret = bool(PROMPT.search(line_at_caret(e).rstrip()))
        if role in TICKS and of_the_web(d.framework, windows_win.class_of(h)) and self._has_words_on_it(e, d):
            role = R.BUTTON
        kind = R.PASSWORD if secret and role in FIELDS else role
        w = windows_win.describe(self._program_of(h)) if h else None
        return {"role": USEFUL[kind][0] if kind in USEFUL else "part", "name": name, "app": w.app if w else "", "window": w.title if w else "",
                "password": secret, "editable": bool(st & S.EDITABLE) or role in (R.PASSWORD, R.TERMINAL)}

    def _program_of(self, h: int) -> int:
        """A menu has no title: the window that it belongs to."""
        if windows_win.is_program(h):
            return h
        pid = windows_win.process_of(h)
        return windows_win.owner_of(h) or next((w for w in windows_win.clients() if windows_win.process_of(w) == pid), h)

    def _has_words_on_it(self, tick: Element, d: Detail) -> bool:
        """A page may call its button "Delete account" a switch, and boxes to tick are not asked about. A real one has its words beside it."""
        try:
            return any(k.get_CachedControlType() == T.TEXT and k.get_CachedName().strip() and k.get_CachedName().strip() in d.name
                       for k in self.client.children(tick))
        except ComError:
            return True                                     # not known: then it is a button

    # ---------------------------------------------------------------- before anybody asks

    def look_ahead(self) -> None:
        """A browser begins to describe its pages when somebody asks for the first time, and that takes longer than anybody waits for an
        answer. So it is asked as soon as its window comes to the front."""
        begin_thread()
        seen = 0
        while True:
            try:
                if self.idle.wait(LOOK):                    # somebody has just got an answer: time to try what was too risky for them to wait for
                    self.idle.clear()
                    self.searches.try_due(self.client)
                h = windows_win.active()
                if h != seen and h not in self.skip:
                    seen = h
                    self._meet(h)
            except Exception as e:                          # nobody waits for this, so nobody would notice that it has ended
                say(f"could not look ahead: {e!r}")

    def _meet(self, h: int) -> None:
        """A window has come to the front."""
        if not h or windows_win.hangs(h):
            return
        self.note(0)
        if h not in self.met and (rect := windows_win.visible_rect(h)):
            self._wake(h)
            self._walk([Top(h, rect, 1.0)], time.monotonic() + 0.25)
            self.met[h] = True
            self.idle.set()
        while len(self.met) > 50:
            del self.met[next(iter(self.met))]


def say(text: str) -> None:
    """Into the log. To look into a console this process leaves its own (terminals_win.attached): started by hand it has nowhere to write to then."""
    try:
        print(f"uia: {text}", file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass


def once(items: list) -> list:
    """A menu, or a dialog with a window of its own, also stands in the tree of the window that it belongs to. The first of two counts."""
    seen, out = set(), []
    for i in items:
        if (key := (i.role, i.node.name, i.box)) not in seen:
            seen.add(key)
            out.append(i)
    return out


def _look_of(e: Element) -> tuple:
    return e.get_CachedControlType(), e.get_CachedName(), e.get_CachedBoundingRectangle()


def name_from_around(items: list, nodes: list) -> None:
    """For those that have no name of their own: the text in them, else the label beside them."""
    labels = [n for n in nodes if n.role == R.LABEL and n.name]
    free = [n for n in labels if not any(useful(a.role, a.st) for a in n.above())]
    for i in items:
        if not i.name:
            words = " ".join(dict.fromkeys(n.name for n in labels_inside(i, labels)))
            beside = label_beside(i, free) if not words else None
            i.name = tidy(words or (beside.name if beside else ""))
        i.name = called(i.role, i.name)


# ------------------------------------------------------------------ the process


def main(conn: Any) -> int:
    """`conn`: wire.Conn()."""
    windows_win.real_pixels()
    com.begin(com.MULTITHREADED)
    try:
        worker = Worker()
    except ComError as e:
        say(str(e))
        conn.event("ready", bus=False)
        return 1
    conn.event("ready", bus=True)
    threading.Thread(target=worker.look_ahead, name="ahead", daemon=True).start()
    answering = ThreadPoolExecutor(4, "ask", begin_thread)
    methods: dict[str, Callable] = {m: getattr(worker, m) for m in ("snapshot", "at", "focused", "note", "runs")}

    def answer(message: dict) -> None:
        value = None
        try:
            value = methods[message["m"]](message["until"], **message["p"])
        except (ComError, OSError) as e:                    # the window has gone, or its program does not answer
            say(f"{message['m']}: {e}")
        except Exception as e:
            import traceback
            say("".join(traceback.format_exception(e)))
        conn.answer(message["id"], {"value": value, "bus": True})

    for message, _ in conn.messages():
        answering.submit(answer, message)
    os._exit(0)                                             # the driver is gone, and a thread may be stuck in a program that hangs
