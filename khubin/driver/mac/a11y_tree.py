"""The visible part of a window of macOS, read with as few questions as possible.

A question costs a trip to the other program and back, and all of its questions wait in the same line there. So the tree is
read the most important things first, and what has been found when the time is up is what the AI gets:

    1. every thing is asked once, for nine properties together
    2. what is scrolled out of sight is left out with everything in it, and long lists are asked for their visible rows only
    3. a web page is not walked at all: the browser itself is asked for what one can use on it, in one question
"""
from __future__ import annotations

import heapq
import itertools
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Iterator, NamedTuple

from ..a11y_items import Box, Item, called, overlap
from ..a11y_roles import R, S
from . import a11y_api as api
from .a11y_words import DIALOGS, IN_A_LIST, IN_SAFARI, INSIDE, LEAVES, ON_PAGES, POPUPS, role_of

WALK = ("AXRole", "AXSubrole", "AXPosition", "AXSize", "AXTitle", "AXDescription", "AXEnabled", "AXFocused", "AXSelected")
MOST_CHILDREN = 150             # of one thing; whatever has more shows only a few of them
MOST_ON_A_PAGE = 120
MOST_NODES = 2500
FOR_THE_WALK, AT_MOST = 0.65, 0.85      # of the time; the rest is for names and values
FEW = 40                        # as long as there are no more things than these, the walk may take the second share
PLACES = 3                      # see `walk`
AT_ONCE = 12                    # things right in a window are all looked at first, because one may be a question that blocks the others
INSIDE_A_ROW = 6                # levels; what a row consists of is looked at when there is time left


class Clock:
    def __init__(self, until: float, stop: Callable[[], bool] = lambda: False):
        self.began, self.until, self._stop = time.monotonic(), until, stop

    def over(self, share: float = 1.0) -> bool:
        return time.monotonic() >= self.began + (self.until - self.began) * share or self._stop()

    def left(self) -> float:
        return self.until - time.monotonic()


class Top(NamedTuple):
    """Where to begin: a window, a menu, the menu bar."""
    el: Any
    clip: Box                   # nothing outside of this can be seen
    popup: bool = False


@dataclass(slots=True, eq=False)
class Node:
    el: Any
    role: str
    kind: str                   # the finer kind (AXSubrole), "" for none
    name: str                   # what it has told by itself
    box: Box
    seen: Box                   # the part of it that is not scrolled away; for a thing without a size what it hangs in
    up: "Node | None" = None
    popup: bool = False
    page: bool = False          # it stands on a web page
    enabled: bool = True
    focused: bool = False
    selected: bool = False
    kids: "list[Node]" = field(default_factory=list, repr=False)
    waiting: int = 0            # so many things in it have not been looked at yet, so `kids` are not all

    def above(self) -> "Iterator[Node]":
        n = self.up
        while n is not None:
            yield n
            n = n.up

    @property
    def is_dialog(self) -> bool:
        return self.role in DIALOGS or self.kind in DIALOGS


class Reader:
    """`sort`: what is known about the program: "chromium", "gecko" (Firefox), "webkit" (Safari), "terminal" or ""."""

    def __init__(self, clock: Clock, pid: int, sort: str = ""):
        self.clock, self.pid, self.app, self.sort = clock, pid, api.app(pid), sort
        self.silent = False             # the program has stopped answering
        self.cut = False                # the time was too short for all of it
        self.asked = 0                  # how many questions it took
        self.nodes: list[Node] = []
        self._known: set[Any] = set()   # a menu may hang in the tree and be found at its place as well

    def ask(self, question: Callable, *about: Any, otherwise: Any = None) -> Any:
        """Every question goes through here: none is asked when the time is up or the program does not answer."""
        if self.silent or self.clock.over():
            return otherwise
        self.asked += 1
        try:
            return question(*about)
        except api.NoAnswer:
            self.silent = True
            return otherwise

    def look(self, el: Any, up: Node | None, clip: Box, popup: bool = False, page: bool = False) -> Node | None:
        """One thing. None when it is gone or out of sight."""
        said = self.ask(api.several, el, WALK, otherwise={})
        box = box_of(said)
        seen = clip if box is None else overlap(box, clip)
        if "AXRole" not in said or box is not None and min(seen[2:]) <= 0 or said["AXRole"] == "AXMenu" and box is None:
            return None                 # out of sight; a menu without a size is not open, and is not asked what is in it
        n = node_of(el, said, seen, up)
        n.page = page
        n.popup = popup or n.role in POPUPS or n.is_dialog and up is not None
        if up:
            up.kids.append(n)
        self.nodes.append(n)
        return n

    def _enough(self) -> bool:
        return self.silent or len(self.nodes) >= MOST_NODES or self.clock.over(AT_MOST if len(self.nodes) < FEW else FOR_THE_WALK)

    def walk(self, tops: Iterable[Top]) -> None:
        """Best first. A level down costs as much as three places to the right: so the first entries of a long list are known in
        full before the last ones are looked at, and still no corner of the window is forgotten."""
        count, todo = itertools.count(), []     # what is to be asked next: (cost, order, a thing, what it hangs in, where it began)
        blocked: dict[int, Node] = {}           # windows that wait for the answer to a question -> that question
        sheet: Node | None = None               # a question that was found at its place on the screen, before the window was looked at
        for top in tops:
            for el in self.new([top.el]):
                heapq.heappush(todo, (0.0, next(count), el, None, top))
        while todo and not self._enough():
            cost, _, el, up, top = heapq.heappop(todo)
            around = [up, *up.above()] if up else []
            if any(id(a) in blocked and blocked[id(a)] not in around for a in around):
                continue
            if el is None:                      # it has been looked at, and now it is the turn of what is inside of it
                if up.role != "AXWebArea" or not self._page(up):
                    kids, free = list(self.new(self.inside(up))), AT_ONCE if up.role == "AXWindow" else 0
                    up.waiting = len(kids)
                    for place, kid in enumerate(kids):
                        # One thing that holds only one other is a wrapping. Electron and SwiftUI have many, one in the other.
                        heapq.heappush(todo, (cost + max(0, place - free) / PLACES - 0.75 * (len(kids) == 1), next(count), kid, up, top))
                continue
            if up:
                up.waiting -= 1
            n = self.look(el, up, up.seen if up else top.clip, up.popup if up else top.popup)
            if n is None or n.role in LEAVES:
                continue
            if n.role == "AXSheet" and up and up.role == "AXWindow":
                blocked[id(up)] = n             # nothing else in the window can be used before this is answered
                self.nodes = [m for m in self.nodes if m is n or up not in m.above()]
            elif n.role == "AXSheet" and up is None:
                sheet = n
            elif n.role == "AXWindow" and up is None and sheet and min(overlap(n.box, sheet.box)[2:]) > 0:
                blocked[id(n)] = sheet          # it is known already and will not be found in here once more
            heapq.heappush(todo, (cost + (INSIDE_A_ROW if n.role == "AXRow" else 1), next(count), None, n, top))

        self.cut = bool(todo)

    def inside(self, n: Node) -> list[Any]:
        """Some lists know the word for what can be seen of them and have nothing to say to it, so an empty answer is not the last."""
        for name in INSIDE.get(n.role, ("AXChildren",)):
            if kids := self.ask(api.some, n.el, name, 0, MOST_CHILDREN):
                return kids
        return []

    def new(self, els: Iterable[Any]) -> Iterator[Any]:
        for el in els:
            if el not in self._known:
                self._known.add(el)
                yield el

    def _page(self, page: Node) -> bool:
        """Ask the browser what can be used on its page. False when it does not know the question."""
        gecko = self.sort == "gecko"            # it does not leave out what is scrolled away, so it begins at the top of what one sees
        keys = (ON_PAGES[0], ON_PAGES[-1]) if gecko else IN_SAFARI if self.sort == "webkit" else ON_PAGES
        found = self.ask(api.search, page.el, keys, MOST_ON_A_PAGE, self._top_of(page) if gecko else None)
        if found is None:
            return False
        for el in self.new(found):              # the same thing may be found as two kinds
            if self._enough():
                break
            self.look(el, page, page.seen, page.popup, page=True)
        return True

    def _top_of(self, page: Node) -> Any:
        """Something near the upper edge of what can be seen of a page. An empty place there belongs to a large part of the page, one that
        begins far above; then the next places are tried."""
        x, y, w, h = page.seen
        for across, down in ((0.5, 4), (0.15, 4), (0.5, 40), (0.15, 40), (0.3, 90)):
            el = self.ask(api.at, self.app, x + w * across, y + min(down, h / 2))
            box = box_of(self.ask(api.several, el, ("AXPosition", "AXSize"), otherwise={})) if el is not None else None
            if box and box[1] > y - h / 2:
                return el
        return None

    def popup(self, box: Box) -> Top | None:
        """An open menu, a popover or a list of suggestions has a window of its own, but where it hangs in the tree differs from
        program to program. So it is found from what is drawn at its place, by climbing as long as it stays within."""
        x, y, w, h = box
        el = self.ask(api.at, self.app, x + w / 2, y + min(h / 2, 40))
        best = None
        for _ in range(12 if el is not None else 0):
            said = self.ask(api.several, el, ("AXRole", "AXPosition", "AXSize", "AXParent"), otherwise={})
            place = box_of(said)
            if not said or place and not _within(place, box):
                break
            best = el
            if said.get("AXRole") in ("AXMenu", "AXPopover", "AXSheet", "AXWindow") or said.get("AXParent") is None:
                break
            el = said["AXParent"]
        return Top(best, box, popup=True) if best is not None else None


# ------------------------------------------------------------------ small things


def node_of(el: Any, said: dict, seen: Box, up: Node | None = None) -> Node:
    name = next((v for key in ("AXTitle", "AXDescription") if isinstance(v := said.get(key), str) and v.strip()), "")
    return Node(el, str(said["AXRole"]), str(said.get("AXSubrole") or ""), name, box_of(said) or (0, 0, 0, 0), seen, up,
                enabled=bool(said.get("AXEnabled", True)), focused=bool(said.get("AXFocused")), selected=bool(said.get("AXSelected")))


def box_of(said: dict) -> Box | None:
    """None for something without a size: many groups say that they have none, although what is in them can be seen."""
    at, size = said.get("AXPosition"), said.get("AXSize")
    return (*at, *size) if isinstance(at, tuple) and isinstance(size, tuple) and min(size) > 0 else None


def _within(a: Box, b: Box) -> bool:
    """With a little room: what macOS says about menus and about their windows differs by some points."""
    return a[0] >= b[0] - 6 and a[1] >= b[1] - 6 and a[0] + a[2] <= b[0] + b[2] + 6 and a[1] + a[3] <= b[1] + b[3] + 6


def is_a_name(n: Node) -> bool:
    """A text field that only says what an entry of a list is: the name of a file below its picture. Not while somebody writes in it."""
    if n.role != "AXTextField" or n.kind or n.focused or n.page:
        return False
    return any(a.role in IN_A_LIST and a.up and a.up.role == "AXList" for a in itertools.islice(n.above(), 3))


def item_of(n: Node, terminal: bool) -> Item | None:
    if is_a_name(n):
        return None
    role = role_of(n.role, n.kind, n.up.role if n.up else "")
    if n.page and n.role == "AXStaticText":
        role = R.LIST_ITEM                      # the browser says that one can use it: that is how it calls the choices of a list
    if terminal and n.role == "AXTextArea":
        role = R.TERMINAL
    if role is None or n.box[2] <= 0:
        return None
    if min(n.seen[2:]) < 3 or n.role != "AXTextArea" and n.seen[2] * n.seen[3] < 0.15 * n.box[2] * n.box[3]:
        return None                             # scrolled out of sight, or all but; of a long letter one never sees more
    st = S.SENSITIVE * n.enabled | S.FOCUSED * n.focused | S.SELECTED * n.selected
    # Without its place in the tree for things on pages: `merge` then looks for twins among those before it.
    return Item(n.el, role, st, called(role, n.name), n.seen, None if n.page else n, n, n.popup or any(a.popup for a in n.above()))
