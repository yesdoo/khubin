"""The visible part of a window as a tree of objects, and UI Automation's words translated into those of a11y_roles.py, so that everything
after this is the same code as on the other systems (a11y_items.py).

A window is read level by level: one question for the children of each container, with all that the choice needs in the answer. One
question for a whole window would be quicker, but nobody can say how long it takes: a sheet of LibreOffice has billions of cells, and the
program answers nobody else, not even the person, until it has gone through all of them.

A web page lies deep and most of it out of sight, so it is searched with one question, which a page of ordinary length answers in 5 to 50 ms.
A long one is not (a browser stands still for seconds over 8,000 lines): there somebody points at the page here and there, and goes on
from what is found to both sides until that is out of sight. "Level by level" would be no protection: browsers count their plain boxes (div)
as no part of the view that is searched, so one question for the children of a page may bring all its words.
"""
from __future__ import annotations

import ctypes as C
import time
import unicodedata
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Any, Callable, Iterable, Iterator

from ..a11y_items import HIDDEN, NAME, Box, Item, overlap, tidy
from ..a11y_roles import CHILDLESS, FIELDS, ITEMS, PRESSABLE, R, S
from ..system import inside
from . import names_com, names_windows
from .names_api import ULONG_PTR, user32
from .names_uia import Client, Detail, Element, P, T, detail

MOST_NODES = 1500
HUGE = 300              # more lines or cells than this are not listed; what can be seen is found by pointing at it
LONG_LIST = 14          # the lines of a longer list are listed, but not what is in them
HANDS = 8               # questions under way at a time. A program answers one after the other, but the way there and back is shared
LONG_PAGE, LONG_PART = 10, 2    # so many times as high as what can be seen of it: a page, or a part of one, that nobody goes through
# Where a long page is pointed at, one after the other: a dialog in the middle, a line of text at the left, the corner in which some keep a button to chat.
# What is around that is found from there. A point costs up to 15 ms, a step to what is beside it less than 1.
A_POINT = 0.015
SPOTS, ENOUGH = ((0.5, 0.5), (0.06, 0.5), (0.85, 0.92), (0.3, 0.25), (0.06, 0.12), (0.5, 0.08), (0.75, 0.3)), 3
TIRING, PEACE = 0.1, 120.0      # seconds: a page whose search took so long is not searched again for a while: nobody waits for more
BROWSER = ("Chrome_WidgetWin", "MozillaWindowClass", "MozillaDialogClass")
WEB = ("Chrome", "Gecko")       # what browsers, Electron programs and WebView2 call their framework
EXPLORER = "CabinetWClass"
LATE = object()                 # instead of an answer that has not come in time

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
        self.hwnd, self.cls, self.rect, self.scale, self.popup = hwnd, names_windows.class_of(hwnd), rect, scale, popup


class Node:
    """The fields that a11y_items.py asks for."""
    __slots__ = ("ref", "up", "kids", "top", "type", "role", "st", "name", "box", "clip", "cells", "web", "found")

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
        self.found = False                  # there is nothing more to be asked about what is in it
        self.cells = max(1, ref.value(P.ROWS) or 0) * max(1, ref.value(P.COLUMNS) or 0) if self.role in LISTS else 0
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


class Hands:
    """Threads that ask, so that whoever waits for the answers need not wait for a program that hangs: such a call cannot be taken back."""

    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(HANDS, "hand", names_com.begin)
        self.do = self._pool.submit

    def map(self, ask: Callable[[Any], Any], things: Iterable[Any], until: float) -> list[Any]:
        """The answer about each; LATE where it has not come by then."""
        def one(thing: Any) -> Any:
            return ask(thing) if time.monotonic() < until else LATE

        asked = [self.do(one, t) for t in things]
        wait(asked, max(0.0, until - time.monotonic()))
        return [f.result() if f.done() else LATE for f in asked]


class Reader:
    """Walks through a window and its open menus. With a `point` only what can hold it is followed."""

    tired: dict[tuple[int, str], float] = {}    # page, by its window and title -> until when it is not searched
    anchors: dict[tuple[int, str, int], Element] = {}      # a long page, or part of one -> something in it that could be seen at the last look

    def __init__(self, client: Client, hands: Hands, tops: list[Top], until: float, point: tuple[int, int] | None = None):
        self.client, self.hands, self.tops, self.until, self.point = client, hands, tops, until, point
        self.nodes: list[Node] = []         # parents before children, the windows in the order of `tops`

    def late(self) -> bool:
        return time.monotonic() > self.until

    def read(self) -> "Reader":
        """Every part goes on by itself, so that a page that takes its time does not hold up the buttons beside it."""
        roots = [n for n in self.hands.map(self._root, self.tops, self.until) if isinstance(n, Node)]
        asked, count = {self.hands.do(self._below, n): n for n in roots}, len(roots)
        while asked and not self.late() and count < MOST_NODES:
            for f in wait(asked, max(0.0, self.until - time.monotonic()), FIRST_COMPLETED).done:
                n = asked.pop(f)
                n.kids = f.result()
                count += len(n.kids)
                lines = Counter(k.role for k in n.kids if k.role in ITEMS)
                asked |= {self.hands.do(self._below, k): k for k in n.kids if self._goes_on(k) and (k.web or lines[k.role] <= LONG_LIST or self.point)}
        for f, n in asked.items():
            f.cancel()
            if f.done() and not f.cancelled():
                n.kids = f.result()         # what has been brought is brought
        todo = roots[::-1]
        while todo:
            self.nodes.append(n := todo.pop())
            todo += n.kids[::-1]
        return self

    def _root(self, top: Top) -> Node | None:
        try:
            return Node(self.client.window(top.hwnd), None, top)
        except OSError:
            return None                     # closed in this moment, or a program that hangs

    def _goes_on(self, n: Node) -> bool:
        if n.up is None:
            return True
        if n.found or n.role in CHILDLESS and (n.web or n.type != T.SPINNER) or n.role in PRESSABLE and n.role != R.MENU_ITEM:
            return False                    # what is on a button adds nothing
        if n.role == R.LIST_ITEM and n.top.cls == EXPLORER:
            return False                    # name, date and size of a file, each as a field of its own
        if n.role == R.TREE_ITEM and not n.web and n.ref.value(P.EXPANDED) not in (1, None):
            return False                    # there is nothing in it, or that is folded in
        seen = n.seen
        return seen[2] > 2 and seen[3] > 2 or not n.box[2] or not n.box[3]      # a box without a size may hold things all the same

    def _below(self, n: Node) -> list[Node]:
        """What is in this one, as far as it can be seen. Runs in one of the hands."""
        if self.late():
            return []
        try:
            if n.type == T.DOCUMENT:
                n.web = n.web or of_the_web(n.ref.get_CachedFrameworkId(), n.top.cls)
                if not n.web:
                    return []               # a letter or a PDF: nobody needs to look into these, and nobody knows how long they are
                if not self.point:
                    tired = time.monotonic() < self.tired.get((n.top.hwnd, n.name), 0.0)
                    return self._in_sight(n) if tired or self._is_long(n) else self._search(n)
            if not n.web:
                return self._point_into(n) if self._too_long(n) else self._kids(n)
            if n.role in ITEMS:             # what is in a line of a page is little, but lies deep: cells, and boxes in the cells
                return self._found(n, self.client.search(n.ref))
            return self._in_sight(n) if n.box[3] > LONG_PART * n.top.rect[3] else self._kids(n)
        except OSError:                     # a ComError, or a wild address in what its program has answered
            return []

    def _kids(self, n: Node) -> list[Node]:
        there = self.client.children(n.ref)
        # WinUI calls what is around an open menu "off the screen", and gives it no size.
        found = [Node(e, n, n.top) for e in there if not e.get_CachedIsOffscreen() or n.top.popup and not any(e.get_CachedBoundingRectangle()[2:])]
        if n.type == T.SPINNER:             # WinUI makes a number box of one with an ordinary field in it; its arrows are of no use
            found = [k for k in found if k.type == T.EDIT]
        return [k for k in found if self._near(k)]

    def _near(self, n: Node) -> bool:
        return self.point is None or not n.box[2] or not n.box[3] or inside(n.box, *self.point)

    # ---- web pages

    def _is_long(self, page: Node) -> bool:
        """What it begins and ends with tells how far it reaches, also beyond what can be seen."""
        _, y, _, h = page.seen
        first, last = (e and e.get_CachedBoundingRectangle() for e in self.client.ends(page.ref))
        return bool(first and last) and max(y - first[1], last[1] + last[3] - y, last[3]) > LONG_PAGE * h

    def _search(self, page: Node) -> list[Node]:
        begun = time.monotonic()
        try:
            found = self.client.search(page.ref)
        finally:
            if time.monotonic() - begun > TIRING:       # its browser stood still so long
                self.tired[page.top.hwnd, page.name] = begun + PEACE
                while len(self.tired) > 100:
                    self.tired.pop(next(iter(self.tired)), None)
        return self._found(page, found)

    def _found(self, n: Node, them: list[Element]) -> list[Node]:
        """What a search has brought: complete, so that nobody looks into it."""
        kids = in_order(n, [Node(e, n, n.top) for e in them])
        for k in kids:
            k.found = True
        return kids

    def _in_sight(self, n: Node) -> list[Node]:
        """The parts of a long page, or of a long part of one, that can be seen."""
        if self.point:
            part = self._part_at(n, *self.point)
            return [Node(part, n, n.top)] if part else []
        x, y, w, h = n.seen
        end, key = self.until - A_POINT, (n.top.hwnd, n.name, n.type)        # what comes too late is lost altogether
        out: list[Node] = []

        def around(part: Element) -> None:
            after = self.hands.do(self._beside, n, part, self.client.next, lambda b: b[1] >= y + h, end)       # both at once: half of the time is the way
            line = [*self._beside(n, part, self.client.previous, lambda b: b[1] + b[3] <= y, end)[::-1], Node(part, n, n.top)]
            wait([after], max(0.0, end - time.monotonic()))
            line += after.result() if after.done() and not after.exception() else []
            out[:] = {(k.type, k.name, k.box): k for k in out + line}.values()

        if anchor := self._again(key, n):
            around(anchor)
        for tried, (across, down) in enumerate(SPOTS):
            px, py = round(x + w * across), round(y + h * down)
            if time.monotonic() > end or out and tried >= ENOUGH:
                break
            if not any(inside(k.box, px, py) for k in out) and names_windows.top_at(px, py) == n.top.hwnd and (part := self._part_at(n, px, py)) is not None:
                around(part)
        if out:
            self.anchors[key] = out[len(out) // 2].ref
            while len(self.anchors) > 100:
                self.anchors.pop(next(iter(self.anchors)), None)
        return out

    def _again(self, key: tuple[int, str, int], n: Node) -> Element | None:
        """What stood in the middle at the last look, when it can still be seen. Browsers go on answering for something that they have taken out of the page,
        but then nothing is around it."""
        try:
            e = self.client.again(self.anchors[key])
            up = self.client.parent(e)
        except (KeyError, OSError):
            return None
        seen = overlap(e.get_CachedBoundingRectangle(), n.seen)
        return e if up is not None and _is(up, n) and seen[3] and not e.get_CachedIsOffscreen() else None

    def _part_at(self, n: Node, x: int, y: int) -> Element | None:
        """What is at this point, or whatever is around that, as far as it is directly below n."""
        e = self.client.at(x, y)
        for _ in range(16):
            if e is None or _is(e, n):
                return None
            up = self.client.parent(e)
            if up is None or _is(up, n):
                return e if up is not None else None
            e = up
        return None

    def _beside(self, n: Node, e: Element, step: Callable[[Element], Element | None], beyond: Callable[[Box], bool], end: float) -> list[Node]:
        out: list[Node] = []
        unseen = 0
        while len(out) < 150 and unseen < 3 and time.monotonic() < end:        # what is only there for those who listen lies out of sight, too
            try:
                e = step(e)
            except OSError:
                break
            if e is None or beyond(box := e.get_CachedBoundingRectangle()) and box[2] and box[3]:
                break
            if e.get_CachedIsOffscreen():
                unseen += 1
            else:
                out.append(Node(e, n, n.top))
        return out

    # ---- lists without end

    def _too_long(self, n: Node) -> bool:
        if n.role not in LISTS:
            return False
        if n.cells > HUGE:
            return True
        if n.top.cls.startswith("SAL") and n.type != T.LIST:        # a sheet of LibreOffice does not tell its size this way
            return True
        part = n.ref.get_CachedNativeWindowHandle()
        cls = names_windows.class_of(part) if part else ""
        message = next((m for c, m in COUNTS.items() if c in cls), 0)
        count = ULONG_PTR()
        return bool(message and user32.SendMessageTimeoutW(part, message, 0, 0, names_windows.IF_NOT_HUNG, 30, C.byref(count)) and count.value > HUGE)

    def _point_into(self, n: Node) -> list[Node]:
        """Whoever asks for the children of such a list waits until it has gone through all of them. So: what is at this place?"""
        x, y, w, h = n.seen
        spots = [self.point] if self.point else [(round(x + 14 * n.top.scale), round(at)) for at in _steps(y + 6 * n.top.scale, y + h, 12 * n.top.scale)][:80]
        out: list[Node] = []
        for px, py in spots:
            if self.late():
                break
            if any(k.box[1] <= py < k.box[1] + k.box[3] for k in out) or names_windows.top_at(px, py) != n.top.hwnd:
                continue                    # still the same line, or another window lies over it
            try:
                e = self.client.at(px, py)
                for _ in range(4):
                    if e is None or ROLES.get(e.get_CachedControlType()) in ITEMS:
                        break
                    e = self.client.parent(e)
            except OSError:
                continue
            if e is not None and ROLES.get(e.get_CachedControlType()) in ITEMS:
                line = Node(e, n, n.top)
                line.found = True
                if all(line.box != k.box for k in out):
                    out.append(line)
        return out


def _is(e: Element, n: Node) -> bool:
    return e.get_CachedControlType() == n.type and e.get_CachedBoundingRectangle() == n.box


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


def words(name: str) -> str:
    """Without the letters of fonts that hold pictures: many a button is called nothing but that."""
    return tidy("".join(c for c in name if not "\ue000" <= c <= "\uf8ff"))


def tell(items: list[Item]) -> None:
    """All that the walk has brought about those that were chosen: whether they are ticked, chosen, a password."""
    for i in items:
        d = detail(i.ref)
        i.role, i.st = translate(d, i.node.top.cls, bool(i.node.up and i.node.up.role == R.MENU_BAR))
        i.name = words(d.name) or words(d.help)
        i.secret = i.role == R.PASSWORD


def read_values(client: Client, hands: Hands, items: list[Item], until: float) -> None:
    """What short fields contain and what lists and sliders are set to, but never anything of a password field."""
    def one(i: Item) -> Any:
        try:
            e = client.again(i.ref, client.value)
            return e.value(P.RANGE_VALUE) if i.role == R.SLIDER else e.value(P.VALUE)
        except OSError:
            return None

    wanted = [i for i in items if not i.secret and (i.role in FIELDS and i.st & (S.EDITABLE | S.READ_ONLY | S.EXPANDED) or i.role in (R.COMBO_BOX, R.SLIDER))]
    for i, value in zip(wanted, hands.map(one, wanted, until)):
        if isinstance(value, float):
            i.text = f"{value:g}"
        elif isinstance(value, str):
            if HIDDEN.fullmatch(value.strip()):
                i.secret = True
            elif len(value) <= NAME:
                i.text = tidy(value)
