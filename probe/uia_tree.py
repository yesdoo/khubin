"""The visible part of a window as a tree of objects, and UI Automation's words translated into those of a11y_roles.py, so that everything
after this is the same code as on Linux (a11y_choose.py).

A window is read level by level: one question for the children of each container, with all that the choice needs in the answer. One
question for a whole window would be quicker, but nobody can say how long it takes: a sheet of LibreOffice has billions of cells, a page may
have a hundred thousand parts, and the program answers nobody else, not even the person, until it has gone through all of them.

A web page lies deep, and most of it out of sight. So it is searched as a whole once while nobody waits, and when that was quick, it is
the way for the next looks (`Searches`). That is what the reader on Linux does too. And "level by level" is no protection there: browsers count
their plain boxes (div) as no part of the view that is searched, and Windows then takes what is in them for children of the page itself. So a
single question may well bring the whole page, with all its words.
"""
from __future__ import annotations

import ctypes as C
import time
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Iterator

import com
import windows_win
from a11y_choose import HIDDEN, Box, Item, inside, overlap, tidy
from a11y_roles import CHILDLESS, FIELDS, ITEMS, PRESSABLE, R, S
from com import ComError
from uia import Client, Detail, Element, P, T, detail
from winapi import ULONG_PTR, user32

MOST_NODES = 1500
HUGE = 300              # more lines or cells than this are not listed; what can be seen is found by pointing at it
HUGE_PAGE = 1500        # the same for the lines of a table on a web page, in which there are buttons and links
LONG_LIST = 14          # the lines of a longer list are listed, but not what is in them
HANDS = 4               # questions under way at a time. A program answers one after the other, but the way there and back is shared
TIRING, PEACE = 0.25, 120.0     # seconds: a search that took so long is not tried in this window again for a while, whatever its page is called by then
BROWSER = ("Chrome_WidgetWin", "MozillaWindowClass", "MozillaDialogClass")
WEB = ("Chrome", "Gecko")       # what browsers, Electron programs and WebView2 call their framework

ROLES = {
    T.BUTTON: R.BUTTON, T.SPLIT_BUTTON: R.BUTTON, T.CHECK_BOX: R.CHECK_BOX, T.COMBO_BOX: R.COMBO_BOX, T.EDIT: R.ENTRY, T.LINK: R.LINK,
    T.IMAGE: R.IMAGE, T.LIST_ITEM: R.LIST_ITEM, T.LIST: R.LIST, T.MENU: R.POPUP_MENU, T.MENU_BAR: R.MENU_BAR, T.MENU_ITEM: R.MENU_ITEM,
    T.RADIO: R.RADIO, T.SCROLL_BAR: R.SCROLL_BAR, T.SLIDER: R.SLIDER, T.SPINNER: R.SPIN, T.STATUS_BAR: R.STATUS_BAR, T.TAB: R.TAB_LIST,
    T.TAB_ITEM: R.TAB, T.TEXT: R.LABEL, T.TOOL_BAR: R.TOOL_BAR, T.TOOL_TIP: R.TOOL_TIP, T.TREE: R.TREE, T.TREE_ITEM: R.TREE_ITEM,
    T.THUMB: R.SEPARATOR, T.DATA_GRID: R.TABLE, T.TABLE: R.TABLE, T.CALENDAR: R.TABLE, T.DATA_ITEM: R.ROW, T.DOCUMENT: R.DOCUMENT,
    T.WINDOW: R.DIALOG, T.HEADER: R.HEADER, T.HEADER_ITEM: R.COLUMN_HEADER, T.SEPARATOR: R.SEPARATOR, T.APP_BAR: R.TOOL_BAR}


def of_the_web(framework: str, cls: str) -> bool:
    """Is this part of a browser, or of a program that is one inside? Windows translates for older Electron programs and then names itself as
    the framework, so the class of the window counts too."""
    return framework in WEB or cls.startswith(BROWSER)


LISTS = {R.LIST, R.TABLE, R.TREE}
TERMINALS = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"}
# How the old lists of Windows say how many lines they have. Their class may stand inside a longer one, as in Windows Forms.
COUNTS = {"SysListView32": 0x1004, "SysTreeView32": 0x1105, "ListBox": 0x018B, "ComboLBox": 0x018B}


class Top:
    """One window: the program's own, or a menu or list that it has opened."""
    __slots__ = ("hwnd", "cls", "rect", "scale", "popup")

    def __init__(self, hwnd: int, rect: Box, scale: float, popup: bool = False):
        self.hwnd, self.cls, self.rect, self.scale, self.popup = hwnd, windows_win.class_of(hwnd), rect, scale, popup


class Node:
    """The fields that a11y_choose.py knows from a11y_tree.Node."""
    __slots__ = ("ref", "up", "kids", "top", "type", "role", "st", "name", "box", "clip", "rows", "cells", "web", "__weakref__")

    def __init__(self, ref: Element, up: "Node | None", top: Top):
        self.ref, self.up, self.top = ref, up, top
        self.kids: list[Node] = []
        self.type, self.box = ref.get_CachedControlType(), ref.get_CachedBoundingRectangle()
        self.name = ref.get_CachedName()
        self.role = ROLES.get(self.type, R.PANEL)
        if self.type == T.MENU_ITEM and up and up.role == R.MENU_BAR:
            self.role = R.MENU
        elif top.cls in TERMINALS and self.type in (T.TEXT, T.DOCUMENT) and ref.get_CachedIsKeyboardFocusable():
            self.role = R.TERMINAL          # the screen of a console; see is_terminal, which is sure
        self.st = S.SHOWING | (S.SENSITIVE if ref.get_CachedIsEnabled() else 0) | (S.FOCUSABLE | S.EDITABLE if ref.get_CachedIsKeyboardFocusable() else 0)
        # What stands in a menu bar can be opened, and the lines of many lists can be picked, without ever having the keyboard themselves. (The bar in the title
        # has only the little picture at its left end.)
        if self.role == R.MENU and up and not (up.up and up.up.type == T.TITLE_BAR) or self.role in ITEMS and ref.value(P.HAS_SELECTION):
            self.st |= S.SELECTABLE
        self.web = bool(up and up.web)      # part of a web page
        self.rows = self.cells = 0
        if self.role in LISTS:
            self.rows = ref.value(P.ROWS) or 0
            self.cells = max(1, self.rows) * max(1, ref.value(P.COLUMNS) or 0)
        whole = top.rect if up is None else up.clip
        self.clip: Box = overlap(whole, self.box) if self.role in LISTS or self.role == R.DOCUMENT else whole

    def above(self) -> Iterator["Node"]:
        n = self.up
        while n is not None:
            yield n
            n = n.up

    @property
    def seen(self) -> Box:
        return overlap(self.box, self.up.clip if self.up else self.top.rect)


class Searches:
    """How long it took to search each page as a whole. A page is known by its window and its title."""

    def __init__(self) -> None:
        self.took: dict[tuple[int, str], float] = {}
        self.due: dict[tuple[int, str], Node] = {}
        self.step: dict[tuple[int, str], float] = {}        # the first question of a walk through it took so long
        self.rest: dict[int, float] = {}            # window -> until when it is left in peace

    def quick(self, page: Node, seconds: float) -> bool:
        key = page.top.hwnd, page.name
        if key not in self.took and time.monotonic() > self.rest.get(page.top.hwnd, 0.0):
            self.due[key] = page                    # to be tried when nobody waits
        return self.took.get(key, 1e9) < max(seconds, self.step.get(key, 0.0))         # slow, but the walk would be slower still

    def stepped(self, page: Node, seconds: float) -> None:
        self.step[page.top.hwnd, page.name] = seconds
        while len(self.step) > 100:
            self.step.pop(next(iter(self.step)), None)

    def search(self, client: Client, page: Node) -> list[Element]:
        begun = time.monotonic()
        try:
            found = client.search(page.ref)
        finally:
            took = time.monotonic() - begun
            if took > TIRING:                       # its browser stood still so long. Pages that count something in their title would have that again and again
                self.rest[page.top.hwnd] = begun + PEACE
        while len(self.took) > 100:
            self.took.pop(next(iter(self.took)), None)
        self.took[page.top.hwnd, page.name] = took
        return found

    def try_due(self, client: Client) -> None:
        """Search the pages that have only been walked through so far. Each at most once: a page that takes long is walked from then on."""
        pages, self.due = list(self.due.values()), {}
        for page in pages[:3]:
            try:
                self.search(client, page)
            except ComError:
                self.took[page.top.hwnd, page.name] = 1e9


class Reader:
    """Walks through a window and its open menus. With a `point` only what can hold it is followed."""

    def __init__(self, client: Client, tops: list[Top], late: Callable[[], bool], point: tuple[int, int] | None = None,
                 pool: ThreadPoolExecutor | None = None, searches: Searches | None = None, spare: Callable[[], float] = lambda: 0.0):
        """`spare`: seconds that a search of a whole page may still take."""
        self.client, self.tops, self.late, self.point, self.pool = client, tops, late, point, pool
        self.searches, self.spare = searches, spare
        self.nodes: list[Node] = []         # parents before children
        self.lines: list[Node] = []         # found by pointing into a list too long to be listed
        self.pages: list[Node] = []         # web pages
        self.asked = 0

    def read(self) -> "Reader":
        level = []
        for top in self.tops:
            try:
                level.append(Node(self.client.window(top.hwnd), None, top))
            except ComError:
                continue                    # closed in this moment, or a program that hangs
        self.nodes += level
        while level and not self.late() and len(self.nodes) < MOST_NODES:
            many = {r for r, count in Counter(n.role for n in level if n.role in ITEMS and not n.web).items() if count > LONG_LIST}
            open_ = [n for n in level if self._goes_on(n) and (n.web or n.role not in many or self.point)]
            for n in [n for n in open_ if n.type == T.DOCUMENT]:
                if self._page(n):
                    open_.remove(n)
            for n in [n for n in open_ if self._too_long(n)]:
                open_.remove(n)
                self._point_into(n)
            level = [k for kids in self._ask(open_) for k in kids]
            self.nodes += level             # also when time is up now: what has been brought is brought
        self.pages = [n for n in self.nodes if n.type == T.DOCUMENT]
        return self

    def _ask(self, parents: list[Node]) -> Iterator[list[Node]]:
        return self.pool.map(self._kids, parents) if self.pool and len(parents) > 1 else map(self._kids, parents)

    def _kids(self, n: Node) -> list[Node]:
        if self.late():
            return []
        self.asked += 1
        begun = time.monotonic()
        try:
            # What is in a line of a web page is little, but lies deep: cells, and boxes in the cells.
            all_ = self.client.search(n.ref) if n.web and n.role in ITEMS else self.client.children(n.ref)
            if n.web and n.type == T.DOCUMENT and self.searches:
                self.searches.stepped(n, time.monotonic() - begun)
            found = [Node(e, n, n.top) for e in all_ if not e.get_CachedIsOffscreen()]
        except ComError:
            return []                       # it has gone, or its program does not answer in time
        if n.type == T.SPINNER:             # WinUI makes a number box of one with an ordinary field in it; its arrows are of no use
            found = [k for k in found if k.type == T.EDIT]
        n.kids = [k for k in found if self._near(k)]
        return n.kids

    def _goes_on(self, n: Node) -> bool:
        if n.up is None:
            return True
        if n.role in CHILDLESS and (n.web or n.type != T.SPINNER) or n.role in PRESSABLE and n.role != R.MENU_ITEM:
            return False                    # what is on a button adds nothing
        seen = n.seen
        return seen[2] > 2 and seen[3] > 2 or not n.box[2] or not n.box[3]      # a box without a size may hold things all the same

    def _near(self, n: Node) -> bool:
        return self.point is None or not n.box[2] or not n.box[3] or inside(n.box, *self.point)

    # ---- web pages

    def _page(self, n: Node) -> bool:
        """True when this page has been read as a whole, or is none but a letter or a PDF: nobody needs to look into these, and nobody knows how
        long they are."""
        try:
            n.web = n.web or of_the_web(detail(self.client.again(n.ref)).framework, n.top.cls)
            if not n.web:
                return True
            if self.searches is None or self.point or any(a.type == T.DOCUMENT and a.web for a in n.above()):
                return False                # a page in a page belongs to the outer one
            if not self.searches.quick(n, self.spare()):
                return False
            self.asked += 1
            self.nodes += in_order(n, [Node(e, n, n.top) for e in self.searches.search(self.client, n)])
            return True
        except ComError:
            return False

    # ---- lists without end

    def _too_long(self, n: Node) -> bool:
        if n.role not in LISTS:
            return False
        if n.web:
            return n.rows > HUGE_PAGE
        if n.cells > HUGE:
            return True
        if n.top.cls.startswith("SAL") and n.type != T.LIST:        # a sheet of LibreOffice does not tell its size this way
            return True
        part = n.ref.get_CachedNativeWindowHandle()
        cls = windows_win.class_of(part) if part else ""
        message = next((m for c, m in COUNTS.items() if c in cls), 0)
        count = ULONG_PTR()
        return bool(message and user32.SendMessageTimeoutW(part, message, 0, 0, windows_win.IF_NOT_HUNG, 30, C.byref(count)) and count.value > HUGE)

    def _point_into(self, n: Node) -> None:
        """Whoever asks for the children of such a list waits until it has gone through all of them. So: what is at this place?"""
        x, y, w, h = n.seen
        spots = [self.point] if self.point else [(round(x + 14 * n.top.scale), round(at)) for at in _steps(y + 6 * n.top.scale, y + h, 12 * n.top.scale)][:80]
        known: set[Box] = set()
        for px, py in spots:
            if self.late():
                return
            if any(b[1] <= py < b[1] + b[3] for b in known) or windows_win.top_at(px, py) != n.top.hwnd:
                continue                    # still the same line, or another window lies over it
            try:
                e = self.client.at(px, py, self.client.shape)
                for _ in range(4):
                    if e is None or ROLES.get(e.get_CachedControlType()) in ITEMS:
                        break
                    e = self.client.parent(e)
                if e is not None and ROLES.get(e.get_CachedControlType()) in ITEMS and (box := e.get_CachedBoundingRectangle()) not in known:
                    known.add(box)
                    self.lines.append(Node(e, n, n.top))
            except ComError:
                continue


def in_order(page: Node, found: list[Node]) -> list[Node]:
    """What a search has found on a page, in the order of the page. What a dialog hides comes before it there; what follows it and lies in it, is
    in it."""
    out: list[Node] = []
    dialogs: list[Node] = []
    for n in found:
        if n.role == R.DIALOG:
            out = [o for o in out if not inside(n.box, o.box[0] + o.box[2] / 2, o.box[1] + o.box[3] / 2)]
            dialogs.append(n)
        else:
            n.up = next((d for d in reversed(dialogs) if inside(d.box, n.box[0] + n.box[2] / 2, n.box[1] + n.box[3] / 2)), page)
        out.append(n)
    return out


def _steps(start: float, end: float, step: float) -> Iterator[float]:
    while start < end:
        yield start
        start += step


# ------------------------------------------------------------------ in the words of a11y_roles.py


def is_terminal(d: Detail, cls: str) -> bool:
    """Windows Terminal promises never to change this name; an old console window has one thing in it."""
    return d.cls in ("TermControl", "WPFTermControl") or cls == "ConsoleWindowClass" and d.type == T.DOCUMENT


def room_for_words(d: Detail, scale: float) -> bool:
    """Could the name of a box to tick stand on it? Beside a real one it stands because there is no room. A page may call its button "Delete
    account" a switch, and nobody is asked about switches. But what stands on a control cannot be had from a browser: Chromium (IsUIAControl, AXNode::IsLeaf)
    and Firefox (uiaRawElmProvider::IsControl) leave out the text that a control has its name from, and Chromium the label of a real box besides."""
    w, h = d.box[2] / scale, d.box[3] / scale
    if d.type in (T.CHECK_BOX, T.RADIO) and max(w, h) <= 28 and abs(w - h) <= 2:
        return False                                        # the usual little square
    letters = sum(not c.isspace() and unicodedata.category(c) != "Mn" for c in d.name)          # Thai vowels and tone marks above and below take no room
    return w * max(1, h // 11) >= 4 * letters               # css px: no letter that can be read is smaller


def translate(d: Detail, cls: str = "", in_bar: bool = False) -> tuple[int, int]:
    """Role and states. `cls`: the class of its window. `in_bar`: it stands in a menu bar."""
    st = S.SHOWING | (S.SENSITIVE if d.enabled else 0) | (S.FOCUSABLE if d.focusable else 0) | (S.FOCUSED if d.has_focus else 0)
    st |= (S.SELECTABLE if d.selected is not None else 0) | (S.SELECTED if d.selected else 0) | (S.EXPANDED if d.expanded == 1 else 0)
    role = ROLES.get(d.type, R.PANEL)
    if is_terminal(d, cls):
        return R.TERMINAL, st | S.EDITABLE
    if d.type == T.EDIT:
        role = R.PASSWORD if d.password else R.SPIN if d.aria == "spinbutton" else R.ENTRY
        st |= S.READ_ONLY if d.read_only else S.EDITABLE
    elif d.type == T.DOCUMENT:
        role = R.WEB if of_the_web(d.framework, cls) else R.DOCUMENT
        st |= S.EDITABLE if role == R.DOCUMENT and d.focusable and not d.read_only else 0
    elif d.type == T.COMBO_BOX:
        st |= S.EDITABLE if d.read_only is False else 0
    elif d.type in (T.BUTTON, T.SPLIT_BUTTON) and (d.toggled is not None or d.aria == "switch" or d.cls == "ToggleSwitch"):
        role = R.SWITCH if d.aria == "switch" or d.cls == "ToggleSwitch" else R.TOGGLE
    elif d.type in (T.CHECK_BOX, T.RADIO) and d.aria.startswith("menuitem"):
        role = R.CHECK_ITEM if d.type == T.CHECK_BOX else R.RADIO_ITEM
    elif d.type == T.MENU_ITEM and in_bar:
        role, st = R.MENU, st | S.SELECTABLE
    elif d.type == T.MENU_ITEM and (d.toggled is not None or d.selected is not None):
        role = R.CHECK_ITEM if d.toggled is not None else R.RADIO_ITEM
    elif d.type in (T.DATA_ITEM, T.TREE_ITEM) and d.aria:
        role = R.ROW if "row" == d.aria else R.CELL if "cell" in d.aria or "header" in d.aria else role
    elif d.type == T.SPINNER:
        if d.read_only is None and d.aria != "spinbutton":
            role = R.PANEL                                  # only the two arrows beside a field, or what is around a field of its own
        else:
            st |= S.READ_ONLY if d.read_only else S.EDITABLE
    elif d.type == T.IMAGE and d.invokable and d.focusable:
        role = R.ICON
    if d.toggled == 1 or d.selected and (d.type == T.RADIO or role == R.RADIO_ITEM):
        st |= S.CHECKED | (S.PRESSED if role == R.TOGGLE else 0)
    return role, st


def refresh(client: Client, items: list[Item], late: Callable[[], bool], pool: ThreadPoolExecutor | None = None) -> list[Item]:
    """Ask for everything about those that were chosen: whether they are ticked, chosen, a password. Those that have gone are left out."""
    def one(i: Item) -> Detail | ComError | None:
        if late():
            return None
        try:
            return detail(client.again(i.ref))
        except ComError as e:
            return e

    out = []
    for i, d in zip(items, pool.map(one, items) if pool else map(one, items)):
        if isinstance(d, ComError):
            continue
        if d is not None:                                   # else there was no time: what the walk has brought has to do
            i.role, i.st = translate(d, i.node.top.cls, bool(i.node.up and i.node.up.role == R.MENU_BAR))
            i.name = tidy(d.name) or i.name or tidy(d.help)
            i.secret = i.role == R.PASSWORD
        else:
            i.st &= ~S.EDITABLE                             # it might be a password field: nobody reads its value
        out.append(i)
    return out


def read_values(client: Client, items: list[Item], late: Callable[[], bool]) -> None:
    """What short fields contain and what lists and sliders are set to, but never anything of a password field."""
    for i in items:
        if late():
            return
        reads = i.role in FIELDS and i.st & (S.EDITABLE | S.READ_ONLY | S.EXPANDED) or i.role in (R.COMBO_BOX, R.SLIDER)
        if not reads or i.secret:
            continue
        try:
            e = client.again(i.ref, client.value)
            value: Any = e.value(P.RANGE_VALUE) if i.role == R.SLIDER else e.value(P.VALUE)
        except ComError:
            continue
        if isinstance(value, float):
            i.text = f"{value:g}"
        elif isinstance(value, str):
            if HIDDEN.fullmatch(value.strip()):
                i.secret = True
            elif len(value) <= 60:
                i.text = tidy(value)


def begin_thread() -> None:
    """For the threads of a pool: all of them share the objects of the multithreaded apartment."""
    com.begin(com.MULTITHREADED)
