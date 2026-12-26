"""The visible part of a window as a tree of objects, and the true place of each of them on the screen.

Places are the hard part. Measured on Ubuntu 24.04:

- GTK 3, Firefox and the toolbar of Chrome give logical pixels of the screen; the pages of Chrome and GNOME Shell give
  real ones.
- LibreOffice forgets the height of its own menu bar in the parts it draws itself.
- GTK 4 knows only places inside its window, and there the corner of a widget's *inside* together with the size of its
  *outside*. Its popovers have windows of their own, whose places it does not tell at all.

And two dangers: a LibreOffice sheet has 2^31 cells, so nothing is listed before asking how many there are; and
`GetMatches` on such a sheet never ends and freezes LibreOffice for good, so only web pages are ever searched.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Callable, Generator, Iterable, Iterator, NamedTuple

from .a11y_bus import (CACHE, CACHE_PATH, COMPONENT, IN_PARENT, SCREEN, Call, Job, Ref, as_bits, as_ref, as_refs, ask,
                       at_point, extents, kids, prop, role, state)
from .a11y_roles import CHILDLESS, ITEMS, MENU_ITEMS, PRESSABLE, SMALL, USEFUL, R, S, useful

Box = tuple[float, float, float, float]             # x, y, width, height
Question = tuple[Ref, str]                          # an object, and a field of Node
EVERYWHERE: Box = (-1e6, -1e6, 2e6, 2e6)

CROWD = 12              # more siblings than this: first ask which of them are showing at all
HUGE = 150              # more children than this are never listed; what is visible is found by pointing at it
LONG_LIST = 14          # the lines of a longer list, or the cells of a larger grid, are listed, but not what is in them
MOST_NODES = 1600
POPUP_LAYER = 5         # how GTK 4 marks its popovers
LISTS = {R.LIST, R.LIST_BOX, R.TABLE, R.TREE, R.TREE_TABLE}
# Where nobody needs to look for an open menu.
NO_MENUS = {R.TOOL_BAR, R.STATUS_BAR, R.TABLE, R.TREE, R.TREE_TABLE, R.LIST, R.SHEET, R.DOCUMENT, R.PRESENTATION}


def overlap(a: Box, b: Box) -> Box:
    x, y = max(a[0], b[0]), max(a[1], b[1])
    return x, y, max(0.0, min(a[0] + a[2], b[0] + b[2]) - x), max(0.0, min(a[1] + a[3], b[1] + b[3]) - y)


def inside(box: Box, x: float, y: float) -> bool:
    return box[0] <= x < box[0] + box[2] and box[1] <= y < box[1] + box[3]


# ------------------------------------------------------------------ what the tree is made of


class App(NamedTuple):
    name: str           # as it calls itself
    root: Ref
    nested: bool        # GTK 4: places are relative to the parent
    vcl: bool           # LibreOffice: draws most of its window itself
    shell: bool         # GNOME Shell: real pixels, and no X window
    gecko: bool         # Firefox and Thunderbird


class Surface:
    """One window of a program: how its places become pixels of the screen, and which part of the screen it covers."""
    __slots__ = ("ref", "x", "y", "scale", "rect", "popup", "real_points")

    def __init__(self, ref: Ref | None, x: float, y: float, scale: float, rect: Box, popup: bool = False, real_points: bool = False):
        self.ref, self.x, self.y, self.scale, self.rect, self.popup = ref, x, y, scale, rect, popup
        self.real_points = real_points      # Firefox gives logical pixels but wants to be asked about real ones

    def pixels(self, x: float, y: float, w: float, h: float) -> Box:
        s = self.scale
        return self.x + x * s, self.y + y * s, w * s, h * s


class Node:
    """One object of the tree. None means: not asked, or no answer."""
    __slots__ = ("ref", "up", "kids", "top", "st", "role", "raw", "count", "refs", "layer", "x", "y", "shift", "pad", "box",
                 "clip", "name")

    def __init__(self, ref: Ref, up: "Node | None", top: Surface):
        self.ref, self.up, self.top = ref, up, top
        self.kids: list[Node] = []
        self.st: int | None = None
        self.role: int | None = None
        self.raw: tuple[int, int, int, int] | None = None       # as the program gives it
        self.count: int | None = None
        self.refs: list[Ref] | None = None
        self.layer: int | None = None
        self.name: str | None = None
        self.x = self.y = 0.0           # logical pixels inside the window or on the screen, already repaired
        self.shift = self.pad = (0.0, 0.0)
        self.box: Box = (0, 0, 0, 0)    # pixels of the screen
        self.clip: Box = top.rect       # the part of the screen in which its children can be seen

    def above(self) -> Iterator["Node"]:
        n = self.up
        while n is not None:
            yield n
            n = n.up

    @property
    def seen(self) -> Box:
        return overlap(self.box, self.up.clip if self.up else self.top.rect)


class Tree(NamedTuple):
    nodes: list[Node]                   # parents before children
    pages: list[Node]                   # web pages: their inside is not in `nodes`
    cells: list[tuple[Node, Ref]]       # (table, cell) found by pointing into a table too long to list


def as_drawn(nodes: list[Node]) -> Iterator[Node]:
    """The nodes in the order in which a program draws them: what comes later lies above. The walk goes level by level, and
    there the rows of a list come after the button that floats over them."""
    known = {id(n) for n in nodes}
    todo = [n for n in reversed(nodes) if id(n.up) not in known]
    while todo:
        n = todo.pop()
        yield n
        todo += reversed(n.kids)


QUESTIONS: dict[str, tuple[Callable[[Ref], Call], Callable[[Any], Any]]] = {
    "st": (state, as_bits), "role": (role, int), "raw": (extents, lambda v: tuple(int(i) for i in v)),
    "count": (lambda r: prop(r, "ChildCount"), int), "refs": (kids, as_refs), "name": (lambda r: prop(r, "Name"), str),
    "layer": (lambda r: ask(r, COMPONENT, "GetLayer"), int)}


# ------------------------------------------------------------------ reading it


class Reader:
    """Walks through a window level by level and asks each object only what is not known yet.

    With a `point` only the branches that can hold it are followed, with `menus` only those that can hold a menu or a page.

    A window has 15 to 30 levels, and each costs a question and the wait for its answer. Most windows look much as they did
    the last time, so all that was asked then (`asked` of that reader) is asked again at once, and the walk waits only for
    what is new. Every answer is a fresh one.
    """

    def __init__(self, job: Job, app: App, tops: list[Surface], popups: list[Box], point: tuple[int, int] | None = None,
                 menus: bool = False, before: Iterable[Question] = ()):
        self.job, self.app, self.popups, self.point, self.menus = job, app, list(popups), point, menus
        self.asked: list[Question] = []
        self._before = list(before)
        self._answers: dict[Question, Any] = {}
        self.tree = Tree([], [], [])
        self._menus = bool(popups)          # without a popup window no menu is open
        self._level = [Node(t.ref, None, t) for t in tops if t.ref]
        self._known: dict[str, tuple[int, int, str, int]] = {}      # path -> state, role, name, number of children
        self._below: dict[str, list[Ref]] = {}
        self._long: set[int] = set()            # kinds of which there are too many to look into each

    def read(self) -> Generator[list[Call], list, Tree]:
        # GTK 4 tells all about its widgets, except where they are, in one answer: three questions out of four are saved.
        # But it knows only those that somebody has asked for before.
        recall = [ask((self.app.root[0], CACHE_PATH), CACHE, "GetItems")] if self.app.nested and self.point is None else []
        answers = yield recall + [self._call(q) for q in self._before]
        if recall:
            self._recall(answers[0])
        self._answers = dict(zip(self._before, answers[len(recall):]))
        yield from self._walk()
        self._settle()
        return self.tree

    def read_below(self, pages: list[Node]) -> Generator[list[Call], list, None]:
        """List what is on web pages that cannot be searched."""
        yield from self._ask([(n, "count") for n in pages])
        few = [n for n in pages if 0 < (n.count or 0) <= HUGE]
        yield from self._ask([(n, "refs") for n in few])
        for n in few:
            self._open(n)
        yield from self._walk()
        self._settle()

    def _walk(self) -> Generator[list[Call], list, None]:
        layers: list[Node] = []             # may be popovers; their children are placed only once that is known
        while self._level and not self.job.late and len(self.tree.nodes) < MOST_NODES:
            level, self._level = self._level[:250], self._level[250:]
            if self.app.nested:
                yield from self._ask([(n, f) for n in level for f in ("st", "role", "raw", "refs")] + [(n, "layer") for n in layers])
                for n in layers:
                    if n.layer == POPUP_LAYER:
                        self._float(n)
            else:
                yield from self._ask([(n, "st") for n in level if n.up and len(n.up.refs or ()) > CROWD])
                level = [n for n in level if n.st is None or self._shows(n)]
                yield from self._ask([(n, f) for n in level for f in ("st", "role", "raw")])
            found = [n for n in level if self._take(n)]
            layers = [n for n in found if self.app.nested and n.up and self._popup_of(n)]
            yield from self._go_on(found)

    def _call(self, question: Question) -> Call:
        ref, f = question
        return extents(ref, IN_PARENT if self.app.nested else SCREEN) if f == "raw" else QUESTIONS[f][0](ref)

    def _ask(self, wanted: list[tuple[Node, str]]) -> Generator[list[Call], list, None]:
        """Fill in what is not known yet."""
        wanted = [(n, f) for n, f in wanted if getattr(n, f) is None]
        questions = [(n.ref, f) for n, f in wanted]
        self.asked += questions
        new = [q for q in questions if q not in self._answers]
        self._answers |= zip(new, (yield [self._call(q) for q in new]))
        for (n, f), q in zip(wanted, questions):
            if (answer := self._answers[q]) is not None:
                setattr(n, f, QUESTIONS[f][1](answer))

    def _recall(self, items: Any) -> None:
        """Take what GTK 4 has told about its widgets."""
        below: dict[str, list[tuple[int, Ref]]] = {}
        for ref, _, parent, index, count, _, name, role_, _, states in items or ():
            path = str(ref[1])
            self._known[path] = (as_bits(states), int(role_), str(name), int(count))
            below.setdefault(str(parent[1]), []).append((int(index), (str(ref[0]), path)))
        self._below = {parent: [ref for _, ref in sorted(children)] for parent, children in below.items()}

    # ---- one node

    def _shows(self, n: Node) -> bool:
        if n.st & S.SHOWING or n.up is None:
            return True                 # the window itself is on the screen, whatever its program says
        if n.up.role == R.TAB_LIST and (n.raw is None or n.raw[2] <= 1):
            return True                 # the page of a notebook hangs below its tab, and some show no tabs
        # The page of a WebKit program hangs below connectors that say nothing at all about themselves.
        return n.up.ref[0] != n.ref[0] or (n.up.role in (R.FILLER, R.PANEL) and not n.st & ~S.FOCUSABLE)

    def _take(self, n: Node) -> bool:
        """Note where a node is. False when this branch ends here."""
        if n.st is None or n.role is None or not self._shows(n) or n.raw is None and n.up:
            return False
        if self.app.nested and n.role == R.FILLER:
            n.role = R.COLUMN_HEADER            # GTK 4.14 has the wrong number for it
        elif self.app.vcl and n.role == R.PANEL and n.st & S.FOCUSABLE and n.up and n.up.role == R.TOOL_BAR:
            n.role = R.ENTRY                    # the box with the font's name: the real field in it stays hidden
        n.raw = n.raw or (0, 0, 0, 0)
        if n.up:
            n.top = n.up.top                    # by now it is known whether the parent is a popover
        if n.role == R.TAB and n.raw[2] <= 1 and n.up:
            n.role, n.raw = R.PANEL, n.up.raw   # the terminal has one page and shows no tab for it
        self._place(n)
        if n.up and (n.raw[2] <= 0 or n.raw[3] <= 0):
            if not self.app.shell or n.raw[2] < 0:
                return False                    # a hidden page, or a menu bar that is drawn elsewhere
            if n.st & S.FOCUSED:                # GNOME's open menus hang below something without any size
                n.top = Surface(n.ref, 0, 0, 1.0, n.top.rect, popup=True)
        self.tree.nodes.append(n)
        if n.up:
            n.up.kids.append(n)
        return True

    def _place(self, n: Node) -> None:
        """Where it is, in logical pixels. Parents are always placed before their children."""
        x, y, w, h = n.raw
        up = n.up
        if up is None:
            n.x, n.y = (0.0, 0.0) if self.app.nested else (x, y)
        elif self.app.nested:
            if n.raw == up.raw and (x or y) and up.up:
                n.x, n.y = up.x, up.y           # the page of a GtkStack repeats the place of the widget it stands for
            else:
                n.x, n.y = up.x + x, up.y + y
        else:
            n.shift = up.shift
            if self.app.vcl and (w, h) == up.raw[2:]:
                # The parts LibreOffice draws itself are off by the height of its menu bar. A child as large as its
                # parent can only be in the same place, which tells by how much, there and back.
                n.shift = (up.x - x, up.y - y)
            n.x, n.y = x + n.shift[0], y + n.shift[1]

    def _popup_of(self, n: Node) -> Box | None:
        return next((p for p in self.popups if gap(n.raw, n.top.scale, p)), None)

    def _float(self, n: Node) -> None:
        """This is a GTK 4 popover: it has an X window of its own, and only that knows where it is."""
        if p := self._popup_of(n):
            self.popups.remove(p)
            n.x, n.y = gap(n.raw, n.top.scale, p)
            n.top = Surface(n.ref, p[0], p[1], n.top.scale, p, popup=True)

    # ---- what comes below it

    def _near(self, n: Node) -> bool:
        """Can the point we look for be in there? Generous, because a GTK 4 corner may be off by its padding, and the boxes
        around GNOME's menus and dialogs by the height of a line or two; some claim to be in the corner of the screen."""
        if self.menus and n.role in NO_MENUS:
            return False
        if self.point is None or n.up is None or self.app.shell and (n.raw[2] == 0 or n.raw[:2] == (0, 0)):
            return True
        if n.role == R.TAB and n.st & S.SELECTED:
            return True                 # the page of a GTK 3 notebook hangs below its tab
        x, y, w, h = on_screen(n)
        m = 26 * n.top.scale if self.app.nested else 160 if self.app.shell else 1
        more = m if self.app.shell else 1
        return x - m <= self.point[0] <= x + w + more and y - m <= self.point[1] <= y + h + more

    def _go_on(self, found: list[Node]) -> Generator[list[Call], list, None]:
        parents = []
        self._long = {kind for kind, count in Counter(n.role for n in found if n.role in ITEMS).items() if count > LONG_LIST}
        for n in found:
            if n.role in CHILDLESS or not self._near(n):
                continue
            if n.role == R.WEB and not self.app.vcl:        # they get searched, which LibreOffice would not survive
                self.tree.pages.append(n)
            elif self.app.nested:
                self._open(n)
            elif self.app.shell or not (n.role in PRESSABLE or n.role == R.MENU and not self._is_open(n)):
                parents.append(n)
        # Names are asked for along the way: at the end there may be no time left, and a button without one is worth little.
        names = [(n, "name") for n in found if self.point is None and useful(n.role, n.st)]
        yield from self._ask([(n, "count") for n in parents if n.role not in SMALL])
        yield from self._ask([(n, "refs") for n in parents if (n.count or 0) <= HUGE and n.count != 0] + names)
        for n in parents:
            self._open(n)
        yield from self._point_into([n for n in parents if (n.count or 0) > HUGE])

    def _is_open(self, menu: Node) -> bool:
        """Listing the entries of closed menus would double the work in LibreOffice."""
        return self._menus and (menu.up is None or menu.up.role not in (R.MENU, R.MENU_BAR)
                                or bool(menu.st & (S.SELECTED | S.EXPANDED | S.FOCUSED)))

    def _open(self, n: Node) -> None:
        if n.role in self._long and self.point is None:
            # What is in the lines of a long list is not worth hundreds of questions. Their words are known already.
            if (words := self._words_in(n.ref)) is not None:
                n.name = n.name or " ".join(words)
                return
        for ref in n.refs or ():
            k = Node(ref, n, n.top)
            if known := self._known.get(ref[1]):
                k.st, k.role, k.name, count = known
                below = self._below.get(ref[1], [])
                if len(below) == count:
                    k.refs = below
            self._level.append(k)

    def _words_in(self, ref: Ref) -> list[str] | None:
        """The labels below an object, as far as the cache knows them; None when it does not know everything there."""
        if ref[1] not in self._known:
            return None
        _, role_, name, count = self._known[ref[1]]
        below = self._below.get(ref[1], [])
        if len(below) != count:
            return None
        words = [name] if role_ == R.LABEL and name else []
        for k in below:
            if (more := self._words_in(k)) is None:
                return None
            words += more
        return words

    def _point_into(self, tables: list[Node]) -> Generator[list[Call], list, None]:
        """A table may have more cells than anyone can list: point into it, and see what is there."""
        spots = [(n, spot) for n in tables for spot in self._spots(n)]
        answers = yield [at_point(n.ref, *spot) for n, spot in spots]
        known = set()
        for (n, _), answer in zip(spots, answers):
            if (ref := as_ref(answer)) and ref not in known and ref != n.ref:
                known.add(ref)
                self.tree.cells.append((n, ref))

    def _spots(self, n: Node) -> list[tuple[float, float]]:
        """Where to point into a table, in the program's own coordinates."""
        (dx, dy), s = n.shift, n.top.scale
        if self.point:
            return [(self.point[0] / s - dx, self.point[1] / s - dy)]
        if self.app.vcl:
            return []                   # a sheet: the grid is plain to see, and its cells have names like C4
        x, y, w, h = overlap(on_screen(n), n.up.clip if n.up else n.top.rect)
        return [(x / s - dx + 14, y / s - dy + 6 + i) for i in range(0, min(1400, round(h / s) - 6), 12)]

    # ---- from places to pixels

    def _settle(self) -> None:
        """Give every node its box on the screen and find out which part of it can be seen."""
        if self.app.nested:
            undo_padding(self.tree.nodes)
        for n in self.tree.nodes:
            n.box = on_screen(n)
            if n.up is None or n.top is not n.up.top:
                n.clip = n.top.rect
            elif n.role in (R.MENU, R.COMBO_BOX) and not self.app.nested:
                n.clip = EVERYWHERE         # what it opens lies outside the bar or pane it sits in
            else:
                cuts = n.role in (R.SCROLL_PANE, R.VIEWPORT) or self.app.nested and n.role in LISTS     # else its rows would lie on its header
                n.clip = overlap(n.up.clip, n.box) if cuts else n.up.clip


def gap(raw: Any, scale: float, window: Box) -> tuple[float, float] | None:
    """Where in its X window a GTK 4 popover begins, in logical pixels. A list leaves a little space to the button it hangs
    below, the others fill their window. None when this is not the window of that popover."""
    room = [(window[i + 2] - raw[i + 2] * scale) / scale for i in (0, 1)]
    if not all(-1 <= r <= 9 for r in room):
        return None
    return min(max(raw[0], 0), max(room[0], 0)), min(max(raw[1], 0), max(room[1], 0))


def on_screen(n: Node) -> Box:
    if n.role == R.WEB:
        s = page_scale(n)
        return n.raw[0] * s, n.raw[1] * s, n.raw[2] * s, n.raw[3] * s
    return n.top.pixels(n.x - n.pad[0], n.y - n.pad[1], n.raw[2], n.raw[3])


def page_scale(n: Node) -> float:
    """What one unit of a web page's positions is in pixels.

    The parent of the page belongs to the browser's own window and is as large as the page. Chrome gives that in
    logical and the page in real pixels; Firefox and WebKit give both in logical ones.
    """
    s = n.top.scale
    if n.up is None or not n.up.raw[2]:
        return s
    return 1.0 if abs(n.raw[2] - n.up.raw[2] * s) < abs(n.raw[2] - n.up.raw[2]) else s


# How far the inside of a GTK 4 widget is from its edge, for those that do not show us their inside. The others tell
# through their children.
PADDING = {R.ENTRY: (9, 1), R.TEXT: (9, 1), R.PASSWORD: (9, 1), R.SLIDER: (12, 12), R.CHECK_BOX: (2, 2), R.SPIN: (1, 1),
           **dict.fromkeys(MENU_ITEMS, (12, 0)), **dict.fromkeys(ITEMS, (0, 0))}
MOST_PADDING = 24


def undo_padding(nodes: list[Node]) -> None:
    """GTK 4 gives the corner of a widget's inside with the size of its outside: find the corner of the outside.

    Two things are certain: a widget lies within its parent, and its children lie in its middle.
    """
    guess: dict[int, tuple[float, float]] = {}
    for n in reversed(nodes):                       # children first
        if n.role not in USEFUL:
            guess[id(n)] = (0.0, 0.0)               # a mere container; its true edge does not matter
            continue
        boxes = [(k.x - guess[id(k)][0], k.y - guess[id(k)][1], k.raw[2], k.raw[3]) for k in n.kids if k.top is n.top]
        if boxes and len(n.kids) == len(n.refs or ()):
            middle = [(min(b[i] for b in boxes) + max(b[i] + b[i + 2] for b in boxes)) / 2 for i in (0, 1)]
            guess[id(n)] = (n.x - middle[0] + n.raw[2] / 2, n.y - middle[1] + n.raw[3] / 2)
        else:
            guess[id(n)] = PADDING.get(n.role, (5, 5))
    for n in nodes:                                 # parents first
        if n.up is None or n.top is not n.up.top:
            continue
        up = (n.up.x - n.up.pad[0], n.up.y - n.up.pad[1], n.up.raw[2], n.up.raw[3])
        pad = []
        for i, at in enumerate((n.x, n.y)):
            most = min(MOST_PADDING, max(0.0, at - up[i]))
            least = max(0.0, at + n.raw[i + 2] - up[i] - up[i + 2])
            if i and n.role in ITEMS:
                least = 0.0                         # the last row of a list may well stick out: it scrolls
            wish = max(0.0, guess[id(n)][i])
            pad.append(min(wish, most) if least > most else min(max(wish, least), most))
        n.pad = (pad[0], pad[1])
