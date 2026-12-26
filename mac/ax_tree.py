"""What can be pressed, chosen or filled in in a window of macOS, found with as few questions as possible.

    r = Reader(api, Clock(until), sort="chromium")
    r.snapshot(app, window, popups=[], covered=[], screen=(0, 0, 1512, 982), limit=60)   -> the elements for the AI
    r.at(app, 900, 700)                                                                  -> what a click there reaches
    r.focused(app)                                                                       -> what the keyboard writes into

`api` is the module ax_api, or something that behaves like it in a test: nothing here is imported from macOS.

A question costs a trip to the other program and back, and all of its questions wait in the same line there. So the tree is
read the most important things first, and what has been found when the time is up is what the AI gets:

    1. every thing is asked once, for nine properties together
    2. what is scrolled out of sight is left out with everything in it, and long lists are asked for their visible rows only
    3. a web page is not walked at all: the browser itself is asked for what one can use on it, in one question
    4. only what makes it into the list is asked for its name, when it has not told it, and for its value
"""
from __future__ import annotations

import heapq
import itertools
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Iterator, NamedTuple

from .ax_items import (HIDDEN, NAME, PROMPT, REVEAL, Box, Item, as_element, called, choose, find_secrets, merge, overlap, sounds_secret, tidy,
                       uncovered)
from .ax_roles import (CONTAINERS, DIALOGS, FIELDS, HAVE_MENUS, IN_A_LIST, INSIDE, ITEMS, LABELS, LEAVES, ON_PAGES, PLAIN, POPUPS, TICKS, TITLE_BAR,
                       useful)

WALK = ("AXRole", "AXSubrole", "AXPosition", "AXSize", "AXTitle", "AXDescription", "AXEnabled", "AXFocused", "AXSelected")
MORE = ("AXTitleUIElement", "AXPlaceholderValue", "AXHelp")
MOST_CHILDREN = 150             # of one thing; whatever has more shows only a few of them
MOST_ON_A_PAGE = 120
MOST_NODES = 2500
FOR_THE_WALK = 0.65             # of the time; the rest is for names and values
PLACES = 3                      # see `walk`
AT_ONCE = 12                    # things right in a window are all looked at first, because one may be a question that blocks the others
INSIDE_A_ROW = 6                # levels; what a row consists of is looked at when there is time left
NOT_LISTED = 200                # how far left of a field its label may be, in points
IN_CACHE = 0.008                # seconds until a browser that answered from memory has looked itself
CLIMB = 6                       # levels from the text on a button to the button
BROWSERS = {"chromium", "gecko", "webkit"}


class Clock:
    def __init__(self, until: float, stop: Callable[[], bool] | None = None):
        self.began, self.until, self._stop = time.monotonic(), until, stop

    def over(self, share: float = 1.0) -> bool:
        return time.monotonic() >= self.began + (self.until - self.began) * share or bool(self._stop and self._stop())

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
    page: bool = False
    enabled: bool = True
    focused: bool = False
    selected: bool = False
    kids: "list[Node]" = field(default_factory=list, repr=False)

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

    def __init__(self, api: Any, clock: Clock, sort: str = ""):
        self.api, self.clock, self.sort = api, clock, sort
        self.silent = False             # the program has stopped answering
        self.asked = 0                  # how many questions it took
        self.nodes: list[Node] = []
        self._app: Any = None           # the program that `snapshot` looks into
        self._known: set[Any] = set()   # a menu may hang in the tree and be found at its place as well

    def _ask(self, question: Callable, *about: Any, otherwise: Any = None) -> Any:
        """Every question goes through here: none is asked when the time is up or the program does not answer."""
        if self.silent or self.clock.over():
            return otherwise
        self.asked += 1
        try:
            return question(*about)
        except self.api.NoAnswer:
            self.silent = True
            return otherwise

    # ---------------------------------------------------------------- walking

    def look(self, el: Any, up: Node | None, clip: Box, popup: bool = False, page: bool = False) -> Node | None:
        """One thing. None when it is gone or out of sight."""
        said = self._ask(self.api.several, el, WALK, otherwise={})
        role = said.get("AXRole")
        if not isinstance(role, str):
            return None
        box = _box(said)
        seen = clip if box is None else overlap(box, clip)
        if box is not None and min(seen[2:]) <= 0 or role == "AXMenu" and box is None:
            return None                 # out of sight; a menu without a size is not open, and must not be asked what is in it
        name = said.get("AXTitle") or said.get("AXDescription")
        n = Node(el, role, str(said.get("AXSubrole") or ""), str(name) if isinstance(name, str) else "", box or (0, 0, 0, 0), seen, up, popup, page,
                 bool(said.get("AXEnabled", True)), bool(said.get("AXFocused")), bool(said.get("AXSelected")))
        n.popup |= n.role in POPUPS or n.is_dialog and up is not None
        if up:
            up.kids.append(n)
        self.nodes.append(n)
        return n

    def walk(self, tops: Iterable[Top], share: float = FOR_THE_WALK) -> None:
        """Best first. A level down costs as much as three places to the right: so the first entries of a long list are known in
        full before the last ones are looked at, and still no corner of the window is forgotten."""
        count, todo = itertools.count(), []     # what is to be asked next: (cost, order, a thing, what it hangs in, where it began)
        blocked: dict[int, Node] = {}           # windows that wait for the answer to a question -> that question
        sheet: Node | None = None               # a question that was found at its place on the screen, before the window was looked at
        for top in tops:
            for el in self._new([top.el]):
                heapq.heappush(todo, (0.0, next(count), el, None, top))
        while todo and not self.silent and not self.clock.over(share) and len(self.nodes) < MOST_NODES:
            cost, _, el, up, top = heapq.heappop(todo)
            around = [up, *up.above()] if up else []
            if any(id(a) in blocked and blocked[id(a)] not in around for a in around):
                continue
            if el is None:                      # it has been looked at, and now it is the turn of what is inside of it
                if up.role != "AXWebArea" or not self._page(up):
                    kids, free = list(self._new(self._inside(up))), AT_ONCE if up.role == "AXWindow" else 0
                    for place, kid in enumerate(kids):
                        # One thing that holds only one other is a wrapping. Electron and SwiftUI have many, one in the other.
                        heapq.heappush(todo, (cost + max(0, place - free) / PLACES - 0.75 * (len(kids) == 1), next(count), kid, up, top))
                continue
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

    def _inside(self, n: Node) -> list[Any]:
        """Some lists know the word for what can be seen of them and have nothing to say to it, so an empty answer is not the last."""
        for name in INSIDE.get(n.role, ("AXChildren",)):
            if kids := self._ask(self.api.some, n.el, name, 0, MOST_CHILDREN):
                return kids
        return []

    def _new(self, els: Iterable[Any]) -> Iterator[Any]:
        for el in els:
            if el not in self._known:
                self._known.add(el)
                yield el

    def _page(self, page: Node) -> bool:
        """Ask the browser what can be used on its page. False when it does not know the question."""
        gecko = self.sort == "gecko"            # it does not leave out what is scrolled away, so it begins at the top of what one sees
        found = self._ask(self.api.search, page.el, (ON_PAGES[0], ON_PAGES[-1]) if gecko else ON_PAGES, MOST_ON_A_PAGE, self._top_of(page) if gecko else None)
        if found is None:
            return False
        for el in self._new(found):     # the same thing may be found as two kinds
            if self.clock.over(FOR_THE_WALK) or self.silent:
                break
            self.look(el, page, page.seen, page.popup, page=True)
        return True

    def _top_of(self, page: Node) -> Any:
        """Something near the upper edge of what can be seen of a page. An empty place there belongs to a large part of the page, one that
        begins far above; then the next places are tried."""
        x, y, w, h = page.seen
        for across, down in ((0.5, 4), (0.15, 4), (0.5, 40), (0.15, 40), (0.3, 90)) if self._app is not None else ():
            el = self._ask(self.api.at, self._app, x + w * across, y + min(down, h / 2))
            box = _box(self._ask(self.api.several, el, ("AXPosition", "AXSize"), otherwise={})) if el is not None else None
            if box and box[1] > y - h / 2:
                return el
        return None

    # ---------------------------------------------------------------- the list for the AI

    def snapshot(self, app: Any, window: Any | None, popups: list[Box], covered: list[Box], screen: Box, limit: int,
                 more: Iterable[Any] = (), menu_bar: bool = True) -> list[dict]:
        """`popups`: where the window server shows menus and the like of this program. `covered`: what other programs have put
        over the window. `more`: other things to look into, such as the Dock when no window is in front. `menu_bar`: it is not
        hidden, as it is for a window that fills the screen."""
        self._app = app
        tops = [top for box in popups if (top := self._popup(app, box))]
        if window is not None:
            tops.append(Top(window, screen))
        tops += [Top(el, screen) for el in more]
        if menu_bar and (bar := self._ask(self.api.get, app, "AXMenuBar")) is not None:
            tops.append(Top(bar, screen))
        self.walk(tops)
        items = merge([i for n in self.nodes if (i := item_of(n, self.sort == "terminal"))])
        front = [*popups, *(n.seen for n in self.nodes if n.is_dialog and n.up)]
        items = choose(uncovered(items, front, covered), 2 * limit, named=False)
        self.name([i for i in items if not i.name])
        items = [i for i in items if i.name or i.enabled and i.word not in ITEMS]          # a row without any text says nothing
        find_secrets(items)
        items = choose(items, limit)
        self.read_values(items)
        return [as_element(i) for i in items]

    def _popup(self, app: Any, box: Box) -> Top | None:
        """An open menu, a popover or a list of suggestions has a window of its own, but where it hangs in the tree differs from
        program to program. So it is found from what is drawn at its place, by climbing as long as it stays within."""
        x, y, w, h = box
        el = self._ask(self.api.at, app, x + w / 2, y + min(h / 2, 40))
        best = None
        for _ in range(12 if el is not None else 0):
            said = self._ask(self.api.several, el, ("AXRole", "AXPosition", "AXSize", "AXParent"), otherwise={})
            place = _box(said)
            if not said or place and not _within(place, box):
                break
            best = el
            if said.get("AXRole") in ("AXMenu", "AXPopover", "AXSheet", "AXWindow") or said.get("AXParent") is None:
                break
            el = said["AXParent"]
        return Top(best, box, popup=True) if best is not None else None

    # ---------------------------------------------------------------- names

    def name(self, items: list[Item]) -> None:
        """Find a name for what has not told one: its label, the text inside it, its tooltip, or the text next to it."""
        labels = self._labels()
        for i in items:
            i.name = called(i.word, self._name(i.node, i.word, labels))

    def _name(self, n: Node, word: str, labels: list[Node]) -> str:
        if n.kind in TITLE_BAR:
            return TITLE_BAR[n.kind]
        if word in ITEMS:
            return self._text_inside(n)
        said = self._ask(self.api.several, n.el, MORE, otherwise={})
        if (title := said.get("AXTitleUIElement")) is not None and not isinstance(title, str) and (name := self._words(title)):
            return name
        for key in ("AXPlaceholderValue", "AXHelp"):
            if tidy(said.get(key) if isinstance(said.get(key), str) else ""):
                return said[key]
        if word not in FIELDS and (name := self._text_inside(n)):
            return name
        if (word in FIELDS or word in TICKS or word == "slider") and (label := beside(n, labels)):
            return self._words(label.el)
        return ""

    def _words(self, el: Any) -> str:
        """What a label says. It is the only thing whose value is read without a second thought."""
        said = self._ask(self.api.several, el, ("AXRole", "AXValue", "AXTitle", "AXDescription"), otherwise={})
        if said.get("AXRole") not in LABELS:
            said.pop("AXValue", None)
        return next((v for key in ("AXValue", "AXTitle", "AXDescription") if isinstance(v := said.get(key), str) and v.strip()), "")

    def _text_inside(self, n: Node) -> str:
        """The first texts in a row, a button or an entry of a list, as one reads them. Three levels down at most."""
        found, level = [], [n]
        if n.role in LABELS or n.role == "AXTextField" and n.kind != "AXSecureTextField":
            return self._short_text(n)                                      # it is the text itself
        if n.role in HAVE_MENUS:
            return ""
        for _ in range(3):
            below = []
            for m in level:
                below += m.kids or [k for el in self._ask(self.api.some, m.el, "AXChildren", 0, 4, otherwise=None) or []
                                    if (k := self.look(el, m, m.seen, m.popup, m.page))]
            for k in below[:8]:
                if words := self._short_text(k) if k.role in (*LABELS, "AXTextField") else k.name if k.role == "AXImage" else "":
                    found.append(words)
                if len(found) == 3:
                    break
            if found:
                return " ".join(dict.fromkeys(found))
            level = [k for k in below if k.role not in LEAVES][:4]
        return ""

    def _short_text(self, n: Node) -> str:
        if n.kind == "AXSecureTextField":
            return ""
        if n.role in LABELS:
            value = self._ask(self.api.get, n.el, "AXValue")
            return value if isinstance(value, str) and value.strip() else n.name
        said = self._ask(self.api.several, n.el, ("AXNumberOfCharacters", "AXDescription"), otherwise={})
        count = said.get("AXNumberOfCharacters")
        if isinstance(count, (int, float)) and count > 4 * NAME:
            return self._ask(self.api.letters, n.el, 0, 2 * NAME, otherwise="")
        value = self._ask(self.api.get, n.el, "AXValue")
        return value if isinstance(value, str) else n.name

    def _labels(self) -> list[Node]:
        """Texts that do not belong to a control."""
        return [n for n in self.nodes if n.role == "AXStaticText"
                and not any(useful(a.role, a.kind, a.up.role if a.up else "") for a in n.above())]

    # ---------------------------------------------------------------- values

    def read_values(self, items: list[Item]) -> None:
        """What is ticked, chosen and typed in, but never anything of a password field."""
        for i in sorted(items, key=lambda i: (i.word not in FIELDS, i.word not in TICKS)):
            role = i.node.role
            if i.word == "field":
                self._read_field(i)
            elif i.word in ("combo box", "slider", "number field"):
                value = self._ask(self.api.get, i.el, "AXValue")
                if isinstance(value, str):
                    i.text = tidy(value)
                elif isinstance(value, (int, float)) and not isinstance(value, bool):
                    i.text = f"{value:g}"
            elif i.word in TICKS or i.word == "tab":
                value = self._ask(self.api.get, i.el, "AXValue")
                on = isinstance(value, (bool, int, float)) and value == 1
                if role == "AXDisclosureTriangle":
                    i.expanded = on
                elif i.word == "tab":
                    i.selected |= on
                else:
                    i.on = on

    def _read_field(self, i: Item) -> None:
        said = self._ask(self.api.several, i.el, ("AXNumberOfCharacters",), otherwise={})
        count = said.get("AXNumberOfCharacters")
        if isinstance(count, (int, float)) and count <= NAME:
            value = self._ask(self.api.get, i.el, "AXValue") if count else ""
            if isinstance(value, str):
                if HIDDEN.fullmatch(value.strip()):
                    i.word = "password field"
                else:
                    i.text = tidy(value)
        i.fixed = i.enabled and self._ask(self.api.settable, i.el, "AXValue", otherwise=True) is False

    # ---------------------------------------------------------------- one thing: under a point, or with the keyboard

    def at(self, app: Any, x: float, y: float) -> dict:
        found: dict = {}
        for again in (False, True):
            el = self._ask(self.api.at, app, x, y)
            found = self._describe(el, CLIMB) if el is not None else {}
            # Chrome answers from memory first and looks itself afterwards. Nobody is asked before a click on something to
            # tick, so there the second answer counts.
            if again or self.sort != "chromium" or found.get("role") not in TICKS or self.clock.left() < 3 * IN_CACHE:
                break
            time.sleep(IN_CACHE)
        return found

    def describe(self, el: Any) -> dict:
        """The same for something that has been found in another way."""
        return self._describe(el, CLIMB)

    def focused(self, app: Any) -> dict:
        el = self._ask(self.api.get, app, "AXFocusedUIElement")
        if el is None:
            return {}
        role = self._ask(self.api.get, el, "AXRole")
        chosen = {"AXTable": "AXSelectedRows", "AXOutline": "AXSelectedRows", "AXList": "AXSelectedChildren"}.get(role)
        if chosen and (rows := self._ask(self.api.some, el, chosen, 0, 1)):
            el = rows[0]                        # the list has the keyboard, and in it this is what Return acts on
        return self._describe(el, 0)

    def _describe(self, el: Any, climb: int) -> dict:
        """`climb`: how far it may be from the text on a button to the button."""
        chain: list[Node] = []
        for _ in range(climb + 2):
            said = self._ask(self.api.several, el, (*WALK, "AXParent"), otherwise={})
            if not isinstance(said.get("AXRole"), str):
                break
            name = said.get("AXTitle") or said.get("AXDescription")
            chain.append(Node(el, said["AXRole"], str(said.get("AXSubrole") or ""), name if isinstance(name, str) else "", _box(said) or (0, 0, 0, 0),
                              _box(said) or (0, 0, 0, 0), enabled=bool(said.get("AXEnabled", True)), focused=bool(said.get("AXFocused"))))
            if len(chain) > 1:
                chain[-2].up = chain[-1]
                if any(self._useful(n) for n in chain[:-1] if not _may_be_a_name(n)):
                    break
            if chain[-1].role in ("AXWebArea", "AXWindow", "AXApplication") or (el := said.get("AXParent")) is None:
                break
        if not chain:
            return {}
        if chain[0].focused and chain[0].role in ("AXTextField", "AXTextArea"):     # also one in a row: it is being written in
            hit, word = chain[0], "password field" if chain[0].kind == "AXSecureTextField" else "field"
        else:
            hit, word = next(((n, u[0]) for n in chain[:climb + 1] if (u := self._useful(n))), (chain[0], ""))
        if self.sort == "terminal" and hit.role == "AXTextArea":
            return {"role": "terminal", "name": tidy(hit.name), "password": self._asks_for_password(hit.el), "editable": True}
        if not word:
            name = self._words(hit.el) if hit.role in LABELS else hit.name if hit.role not in CONTAINERS else ""
            return {"role": PLAIN.get(hit.role, "part"), "name": tidy(name), "password": False, "editable": False}
        name = hit.name or word in ITEMS and hit is not chain[0] and self._short_text(chain[0]) or self._name(hit, word, [])
        shows = False
        if word in ("field", "password field", "number field") and not name:
            name, shows = self._from_around(hit)
        name = called(word, name)
        secret = shows or sounds_secret(word, name)
        editable = word in FIELDS and hit.role != "AXPopUpButton" and bool(self._ask(self.api.settable, hit.el, "AXValue", otherwise=True))
        if word == "field" and not secret:
            count = self._ask(self.api.get, hit.el, "AXNumberOfCharacters")
            if isinstance(count, (int, float)) and count > 0:           # never ask beyond the end of a text: see ax_api.letters
                secret = bool(HIDDEN.fullmatch(str(self._ask(self.api.letters, hit.el, 0, min(3, int(count)), otherwise="")).strip()))
        return {"role": "password field" if secret else word, "name": name, "password": secret, "editable": editable}

    def _useful(self, n: Node) -> tuple[str, int] | None:
        """In a table on a web page a text field is one. The Finder calls the names of files so, and there the row counts."""
        if self.sort not in BROWSERS and is_a_name(n):
            return None
        above = n.up.role if n.up and not (n.role == "AXTextField" and self.sort in BROWSERS) else ""
        return useful(n.role, n.kind, above)

    def _from_around(self, field_: Node) -> tuple[str, bool]:
        """(the label of a field that has no name, whether a button beside it shows its text): only the window around it can
        tell. The two levels above it are enough."""
        up, before = field_.up, len(self.nodes)
        for _ in range(2):
            if up is None or up.role in ("AXWindow", "AXWebArea"):
                break
            for el in self._inside(up)[:40]:
                if el != field_.el:
                    self.look(el, up, up.seen if min(up.seen[2:]) > 0 else (-1e6, -1e6, 2e6, 2e6))
            around = self.nodes[before:]
            if any(REVEAL.search(n.name) for n in around if n.role not in LABELS):
                return "", True
            if label := beside(field_, [n for n in around if n.role == "AXStaticText"]):
                return self._words(label.el), False
            parent = self._ask(self.api.get, up.el, "AXParent")
            up = self.look(parent, None, (-1e6, -1e6, 2e6, 2e6)) if parent is not None else None
        return "", False

    def _asks_for_password(self, terminal: Any) -> bool:
        """"[sudo] password for ann:" at the very end of what stands in a terminal."""
        said = self._ask(self.api.several, terminal, ("AXNumberOfCharacters", "AXSelectedTextRange"), otherwise={})
        count, caret = said.get("AXNumberOfCharacters"), said.get("AXSelectedTextRange")
        if not isinstance(count, (int, float)) or count <= 0:
            return False
        end = int(caret[0]) if isinstance(caret, tuple) and 0 < caret[0] <= count else int(count)
        last = self._ask(self.api.letters, terminal, end - 240, min(end, 240), otherwise="")
        return bool(PROMPT.search(last.rstrip()))


# ------------------------------------------------------------------ small things


def _box(said: dict) -> Box | None:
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


def _may_be_a_name(n: Node) -> bool:
    """Not known yet: it hangs in a group, and nobody has asked what that hangs in."""
    return n.role == "AXTextField" and not n.kind and not n.focused and bool(n.up) and n.up.role == "AXGroup" and n.up.up is None


def item_of(n: Node, terminal: bool = False) -> Item | None:
    if is_a_name(n):
        return None
    found = useful(n.role, n.kind, n.up.role if n.up else "")
    if n.page and n.role == "AXStaticText":
        found = "list item", 16         # the browser says that one can use it: that is how it calls the choices of a list
    if terminal and n.role == "AXTextArea":
        found = "terminal", 34
    if found is None or n.box[2] <= 0:
        return None
    if min(n.seen[2:]) < 3 or n.seen[2] * n.seen[3] < 0.15 * n.box[2] * n.box[3]:
        return None                     # scrolled out of sight, or all but
    word, worth = found
    return Item(n.el, word, worth, n.seen, called(word, n.name), tuple(n.above()), n.popup or any(a.popup for a in n.above()), n.page,
                n.enabled, n.focused, n.selected, node=n)


def beside(field_: Node, labels: Iterable[Node]) -> Node | None:
    """The text left of a field, or else right above it."""
    x, y, w, h = field_.box
    best, nearest = None, float(NOT_LISTED)
    for n in labels:
        lx, ly, lw, lh = n.box
        if n.el == field_.el:
            continue
        if min(y + h, ly + lh) - max(y, ly) > 0.5 * min(h, lh) and lx + lw <= x + 8:
            gap = x - lx - lw
        elif ly + lh <= y + 4 and lx < x + w and lx + lw > x:
            gap = 12 * (y - ly - lh)
        else:
            continue
        if gap < nearest:
            best, nearest = n, gap
    return best
