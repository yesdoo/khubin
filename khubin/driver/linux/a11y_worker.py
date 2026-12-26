"""Answers a11y.py from a process of its own: which controls a window has, what is at a point, what has the keyboard.

    a11y_bus      many questions at a time to programs that may never answer
    a11y_programs which program a window belongs to
    a11y_tree     the visible part of a window, and where everything in it really is
    a11y_pages    the same for web pages
    a11y_names    what can be used of it, and what it is called
    and for all systems, one folder up: a11y_roles, the kinds of things there are, and a11y_items, what of all that is worth telling

This process may be ended at any moment: it keeps nothing but shortcuts. The text of a password field is never asked for;
GTK 4 would hand it out in the clear.
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Any, Container, Generator

from gi.repository import GLib

from ...wire import Conn
from ..a11y_items import (HIDDEN, NAME, PROMPT, REVEAL, Box, Item, as_element, called, choose, find_secrets, merge, overlap, same_place, sounds_secret, tidy,
                          uncovered)
from ..a11y_roles import CONTAINERS, DIALOGS, FIELDS, HEADERS, MENU_ITEMS, TICKS, USEFUL, R, S, useful
from ..system import inside
from . import windows
from .a11y_bus import (ACCESSIBLE, CACHE, CACHE_PATH, COMPONENT, IN_PARENT, SOON, TEXT, VALUE, Bus, Call, Job, Pause, Ref, as_bits,
                       as_ref, as_refs, ask, extents, kids, matches, prop, role, state, text)
from .a11y_names import Namer, dialogs, node_item
from .a11y_pages import Pages
from .a11y_programs import Programs
from .a11y_tree import POPUP_LAYER, App, Node, Question, Reader, Surface, as_drawn, gap
from .windows import Window
from .x11 import Display, NoDisplay

KNOWN_WINDOWS = 20
A_MOMENT = 100          # milliseconds between a window taking the keyboard and our first look at it
PARAGRAPH = 4           # how much text around a letter one asks for
HARMLESS = {USEFUL[r][0] for r in TICKS}        # nobody is asked before a click on these, so we have to be certain


class Worker:
    def __init__(self, display: Display):
        self.display = display
        self.bus = Bus(display)
        self.bus.gone = self._forget
        self.programs, self.pages = Programs(display, self.bus), Pages()
        self._awake: set[str] = set()                   # Firefoxes that have been asked about their pages before
        self._asked: dict[Ref, list[Question]] = {}     # window -> what was asked at the last look at it
        self._met: dict[int, bool] = {}                 # windows (X ids) that have been looked at
        self._ahead: Job | None = None                  # a look that nobody waits for
        self._planned = False
        self.bus.moved = self._plan

    def _forget(self, name: str) -> None:
        self.programs.forget(name)
        self.pages.forget(name)
        self._awake.discard(name)

    # ---------------------------------------------------------------- before anybody asks

    def begin(self) -> None:
        """Programs tell us when the focus moves, but not where it is when we start."""
        job = Job(self.bus, time.monotonic() + 2, lambda value: self._look_ahead())
        job.start(self._note_focus(job))

    def _note_focus(self, job: Job) -> Generator[list[Call], list, None]:
        app, window, _ = yield from self.programs.front(set())
        if app and (ref := (yield from self._search_focus(job, app, window))):
            self.bus.focus.setdefault(app.root[0], {ref[1]: True})

    def _plan(self) -> None:
        if not self._planned:
            self._planned = True
            GLib.timeout_add(A_MOMENT, self._look_ahead)

    def _look_ahead(self) -> bool:
        """The first look at a window takes the longest, because it goes from level to level. So we have it when the window
        appears, which is long before the program has settled and somebody waits for our answer."""
        self._planned, xid = False, windows.active(self.display)
        if xid and xid not in self._met and self._ahead is None:
            self._ahead = Job(self.bus, time.monotonic() + 1, self._looked)
            self._ahead.start(self._first_look(self._ahead, xid))
        return False

    def _looked(self, value: Any) -> None:
        self._ahead = None

    def _first_look(self, job: Job, xid: int) -> Generator[list[Call], list, None]:
        self._meet(xid)
        window = windows.describe(self.display, xid)
        if app := (yield from self.programs.find(window)) if window else None:
            yield from self._items(job, app, (yield from self.programs.surfaces(app, window, [])), [])

    def _meet(self, xid: int) -> None:
        self._met[xid] = True
        while len(self._met) > KNOWN_WINDOWS:
            del self._met[next(iter(self._met))]

    # ---------------------------------------------------------------- everything useful in a window

    def snapshot(self, job: Job, xid: int, limit: int, skip: list[int]) -> Generator[list[Call], list, list[dict]]:
        popups, above = [], []
        if self._ahead:
            self._ahead.give_up()               # this one is waited for, and goes on from where that one has come to
        if xid:
            self._meet(xid)
            window = windows.describe(self.display, xid)
            app = (yield from self.programs.find(window)) if window else None
            if app is None and (frame := self.display.toplevel(xid)) not in (0, xid):
                # It tells nothing, but GNOME has drawn a title bar around it.
                window = windows.describe(self.display, frame)
                app = (yield from self.programs.find(window)) if window else None
            if app is None:
                return []
            popups, above = self.programs.popups(xid), self.programs.above(xid, set(skip))
            tops = yield from self.programs.surfaces(app, window, popups)
        else:
            app = yield from self.programs.shell()
            if app is None:
                return []
            tops = yield from self.programs.panels(app)
        nodes, items = yield from self._items(job, app, tops, popups)
        waking = app.gecko and app.root[0] not in self._awake
        self._awake.add(app.root[0])
        if waking and not any(i.page for i in items):
            yield Pause(SOON)               # it begins to describe its pages only when somebody asks
            nodes, items = yield from self._items(job, app, tops, popups)
        items = uncovered(items, [*popups, *dialogs(nodes)], above)
        # What follows costs time, so only those that may make it are looked into.
        items = choose(items, 2 * limit, named=False)
        yield from Namer(nodes).name([i for i in items if not i.name])
        if waking and any(i.page and not i.name for i in items):
            yield Pause(SOON)               # and to look up their names when somebody asks for these
            yield from Namer(nodes).name([i for i in items if not i.name])
        items = [i for i in items if i.name or i.st & S.SENSITIVE]          # neither known nor usable: a mere box of GNOME's
        find_secrets(items, app.nested)
        items = yield from self.pages.reachable(job, choose(items, limit + 10))
        items = choose(items, limit)
        yield from self._read_values(app, items)
        yield from self.pages.search_on(job)
        return [as_element(i) for i in items]

    def _items(self, job: Job, app: App, tops: list[Surface], popups: list[Box],
               menus: bool = False) -> Generator[list[Call], list, tuple[list[Node], list[Item]]]:
        window = tops[0].ref if tops else None
        reader = Reader(job, app, tops, popups, menus=menus, before=() if menus else self._asked.pop(window, ()))
        tree = yield from reader.read()
        if window and not menus:
            self._asked[window] = reader.asked
            while len(self._asked) > KNOWN_WINDOWS:
                del self._asked[next(iter(self._asked))]
        on_pages = yield from self.pages.items(job, reader)     # last: the window's own controls are safe by then
        items = [i for n in tree.nodes if (i := node_item(n))] + on_pages
        items += yield from self._cells(tree.cells)
        for i in items:                     # the entries of an open list on a web page belong to the page
            i.popup |= i.role in (*MENU_ITEMS, R.LIST_ITEM) and any(inside(p, *i.middle) for p in popups)
        items = merge(items)
        self._mark_focus(app, items)
        return tree.nodes, items

    def _cells(self, cells: list[tuple[Node, Ref]]) -> Generator[list[Call], list, list[Item]]:
        answers = yield [c for _, r in cells for c in (state(r), role(r), extents(r), prop(r, "Name"))]
        found = []
        for (table, ref), st, role_, raw, name in zip(cells, *(answers[i::4] for i in range(4))):
            if raw is not None and role_ is not None and useful(int(role_), as_bits(st)):
                x, y, w, h = raw
                box = table.top.pixels(x + table.shift[0], y + table.shift[1], w, h)
                box = overlap(box, table.up.clip if table.up else table.top.rect)
                if box[2] > 3 and box[3] > 3:
                    found.append(Item(ref, int(role_), as_bits(st), tidy(name), box, popup=table.top.popup))
        return found

    def _mark_focus(self, app: App, items: list[Item]) -> None:
        """Chrome and LibreOffice call several things focused at once; the last one that took the keyboard is right."""
        focused = {i.ref[1]: i for i in items if i.st & S.FOCUSED}
        last = next((path for path in reversed(self.bus.focus.get(app.root[0], {})) if path in focused), None)
        if last:
            for path, i in focused.items():
                if path != last:
                    i.st &= ~S.FOCUSED

    def _read_values(self, app: App, items: list[Item]) -> Generator[list[Call], list, None]:
        """What short fields contain and what is chosen in lists, but never anything of a password field."""
        texts = [i for i in items if i.role in FIELDS and i.st & (S.EDITABLE | S.READ_ONLY) and not i.secret]
        lists = [i for i in items if i.role == R.COMBO_BOX and not i.st & S.EDITABLE and i.page]
        sliders = [i for i in items if i.role == R.SLIDER]
        answers = yield ([prop(i.ref, "CharacterCount", TEXT) for i in texts]
                         + [matches(i.ref, [R.MENU_ITEM, R.LIST_ITEM], S.SELECTED, 1) for i in lists]
                         + [prop(i.ref, "CurrentValue", VALUE) for i in sliders]
                         + [as_shown(app, i.ref) for i in texts])
        short, chosen = [], []
        for i, count, seen in zip(texts, answers, answers[len(answers) - len(texts):]):
            i.secret = is_hidden(seen)
            if count is not None and count <= NAME and not i.secret and (seen is not None or not app.nested):
                i.text = ""
                if count:
                    short.append((i, int(count)))
        for i, refs in zip(lists, answers[len(texts):]):
            chosen += [(i, ref) for ref in as_refs(refs)[:1]]
        for i, value in zip(sliders, answers[len(texts) + len(lists):]):
            if value is not None:
                i.text = f"{float(value):g}"
        answers = yield [text(i.ref, 0, n) for i, n in short] + [prop(ref, "Name") for _, ref in chosen]
        for (i, _), words in zip([*short, *chosen], answers):
            i.text = tidy(words) if words is not None else None

    # ---------------------------------------------------------------- one thing: under a point, or with the keyboard

    def at(self, job: Job, x: int, y: int, skip: list[int]) -> Generator[list[Call], list, dict]:
        window, popup = self.programs.window_at(x, y, set(skip))
        if window and not windows.active(self.display) and (found := (yield from self._in_shell(job, x, y))):
            return found
        app = yield from (self.programs.find(window) if window else self.programs.shell())
        if app is None:
            return {}
        popups = [popup] if popup else []
        tops = yield from (self.programs.surfaces(app, window, popups) if window else self.programs.panels(app))
        point: tuple[int, int] | None = (x, y)
        if popup and app.nested:
            # A GTK 4 popover hangs in the tree below its button, which is somewhere else: no short cut to the point then.
            if popover := (yield from self._popover(app, tops, popup)):
                tops = popover
            else:
                point = None
        elif popup and len(tops) > 1 and (yield [prop(tops[1].ref, "ChildCount")])[0]:
            tops = tops[1:]
        elif popup:
            # The entries of LibreOffice's menus stay in the tree of the window, and so do those of a list on a web page,
            # for which Chrome shows an empty window besides.
            _, items = yield from self._items(job, app, tops, popups, menus=True)
            there = [i for i in reversed(items) if i.popup]
            lines = [(i, (popup[0], i.box[1], popup[2], i.box[3])) for i in there if i.role in (*MENU_ITEMS, R.LIST_ITEM)]
            # Chrome gives an entry only the width of its words, but the whole line can be clicked.
            hit = next((i for i, box in [*((i, i.box) for i in there), *lines] if inside(box, x, y)), None)
            return (yield from self._describe(app, window, hit.ref, name=hit.name)) if hit else {}
        tree = yield from Reader(job, app, tops, popups, point).read()
        tables = {id(table): cell for table, cell in tree.cells}
        hit = topmost(tree.nodes, x, y, popup is not None if window else None, tables)
        if hit is None:
            return {}
        if any(hit is page for page in tree.pages):         # and not the browser's own question that lies over the page
            for sure in (False, True):
                ref = yield from self.pages.at(job, hit, x, y, sure)
                found = (yield from self._describe(app, window, ref, climb=True)) if ref else {}
                if found.get("role") not in HARMLESS:
                    break
            return found
        if id(hit) in tables:
            return (yield from self._describe(app, window, tables[id(hit)]))
        item = Item(hit.ref, hit.role, hit.st, "", hit.box, node=hit)
        if hit.role not in CONTAINERS:
            named = [hit, *(n for n in tree.nodes if n.role == R.LABEL and any(a is hit for a in n.above()))]
            for n, name in zip(named, (yield [prop(n.ref, "Name") for n in named])):
                n.name = n.name or name and str(name)
            yield from Namer(tree.nodes).name([item])
        return (yield from self._describe(app, window, hit.ref, name=item.name))

    def _in_shell(self, job: Job, x: int, y: int) -> Generator[list[Call], list, dict]:
        """While no window has the keyboard, a menu or dialog of GNOME may be open. It lies above all windows, but X does not
        know that."""
        app = yield from self.programs.shell()
        if app is None:
            return {}
        tree = yield from Reader(job, app, (yield from self.programs.panels(app)), [], (x, y)).read()
        hit = topmost(tree.nodes, x, y, None)
        if hit is None or not useful(hit.role, hit.st) and not hit.top.popup and not any(n.role in DIALOGS for n in (hit, *hit.above())):
            return {}
        return (yield from self._describe(app, None, hit.ref))

    def _popover(self, app: App, tops: list[Surface], place: Box) -> Generator[list[Call], list, list[Surface]]:
        """A popover takes the keyboard when it opens, so it is found by climbing from what has that. [] when not."""
        last = next(reversed(self.bus.focus.get(app.root[0], {})), None)
        ref: Ref | None = (app.root[0], last or "")
        for _ in range(16 if last and tops else 0):
            raw, layer, above = yield [extents(ref, IN_PARENT), ask(ref, COMPONENT, "GetLayer"), prop(ref, "Parent")]
            if raw and layer == POPUP_LAYER and (space := gap(raw, tops[0].scale, place)):
                return [Surface(ref, *(place[i] + space[i] * tops[0].scale for i in (0, 1)), tops[0].scale, place, popup=True)]
            ref = as_ref(above)
            if ref is None:
                break
        return []

    def focused(self, job: Job, skip: list[int]) -> Generator[list[Call], list, dict]:
        app, window, holds = yield from self.programs.front(set(skip))
        if app is None:
            return {}
        name = app.root[0]
        # While our own bar has the keyboard, nothing in the program behind it has. It is still the same thing that gets
        # it back.
        trail = [(name, path) for path, has in self.bus.focus.get(name, {}).items() if has or not holds]
        states = [as_bits(st) for st in (yield [state(r) for r in trail])]
        there = [(bool(st & S.EDITABLE), bool(st & S.FOCUSED), n) for n, st in enumerate(states) if st & (S.FOCUSED | S.SHOWING)]
        ref: Ref | None = trail[max(there)[2]] if there else (yield from self._search_focus(job, app, window))
        if ref is None:
            return {}
        table, cell = self.bus.cell.get(name, ("", None))
        if cell and table == ref[1] and as_bits((yield [state(cell)])[0]):
            ref = cell
        found = yield from self._describe(app, window, ref)
        if found and not found["name"] and found["role"] in ("field", "number field") and window and not app.vcl:
            # Is it the one next to the words "Password:"? Only the window around it can tell.
            tree = yield from Reader(job, app, (yield from self.programs.surfaces(app, window, [])), []).read()
            if node := next((n for n in tree.nodes if n.ref == ref), None):
                item = Item(ref, node.role, node.st, "", node.box, node=node)
                yield from Namer(tree.nodes).name([item])
                found = yield from self._describe(app, window, ref, name=item.name)
        return found

    def _search_focus(self, job: Job, app: App, window: Window | None) -> Generator[list[Call], list, Ref | None]:
        if app.nested:
            for item in (yield [ask((app.root[0], CACHE_PATH), CACHE, "GetItems")])[0] or ():
                if not ~as_bits(item[9]) & (S.FOCUSED | S.SHOWING):
                    return as_ref(item[0])
        popups = self.programs.popups(window.xid) if window else []
        tops = yield from (self.programs.surfaces(app, window, popups) if window else self.programs.panels(app))
        tree = yield from Reader(job, app, tops, popups).read()
        if held := [n for n in tree.nodes if n.st & S.FOCUSED and n.up and n.role != R.WEB]:
            return held[-1].ref             # Chrome's address bar outranks what the page still calls focused
        for page in tree.pages:
            found = as_refs((yield [matches(page.ref, range(1, 131), S.FOCUSED, 1)])[0])
            if found or page.st & S.FOCUSED:
                return found[0] if found else page.ref
        return None

    def _describe(self, app: App, window: Window | None, ref: Ref, name: str = "", climb: bool = False) -> Generator[list[Call], list, dict]:
        """`climb`: when this is only the text inside a button or link, take the button."""
        first = best = None
        for _ in range(6 if climb else 1):
            st, role_, own, word, above = yield [state(ref), role(ref), prop(ref, "Name"), ask(ref, ACCESSIBLE, "GetRoleName"), prop(ref, "Parent")]
            if role_ is None:
                break
            here = (ref, as_bits(st), int(role_), called(int(role_), own), str(word or ""))
            first = first or here
            if useful(here[2], here[1]):
                best = here
                break
            up = as_ref(above)
            if here[2] == R.WEB or up is None:
                break
            ref = up
        if (best := best or first) is None:
            return {}
        ref, st, role_, own, word = best
        item = Item(ref, role_, st, name, (0, 0, 0, 0))
        if not name and role_ not in CONTAINERS:    # the title of a page is not the name of what one clicks on it
            item.name = own
            if not own:
                yield from Namer([]).name([item])
        editable = bool(st & S.EDITABLE) or role_ in (R.PASSWORD, R.TERMINAL)
        secret = sounds_secret(role_, item.name)
        if role_ in FIELDS and editable and not secret:
            secret = is_hidden((yield [as_shown(app, ref)])[0])
        if role_ in (R.TEXT, R.ENTRY) and editable and not secret:
            secret = yield from self._can_be_revealed(ref)
        if role_ == R.TERMINAL:
            secret = yield from self._asks_for_password(ref)
        kind = R.PASSWORD if secret and role_ in FIELDS else R.BUTTON if role_ in TICKS and (yield from self._is_a_button(ref)) else role_
        return {"role": USEFUL[kind][0] if kind in USEFUL else word or "part", "name": item.name,
                "app": (window.cls or window.instance if window else "") or app.name, "window": window.title if window else "",
                "password": secret, "editable": editable}

    def _is_a_button(self, tick: Ref) -> Generator[list[Call], list, bool]:
        """A page may call its button "Delete account" a switch, and boxes to tick are not asked about. A real one is an
        <input>, or has its words next to it and not on it."""
        about = (yield [ask(tick, ACCESSIBLE, "GetAttributes")])[0] or {}
        return about.get("tag", "input") != "input" and not about.get("explicit-name")

    def _asks_for_password(self, terminal: Ref) -> Generator[list[Call], list, bool]:
        caret, count = yield [prop(terminal, "CaretOffset", TEXT), prop(terminal, "CharacterCount", TEXT)]
        end = int(caret if caret and caret > 0 else count or 0)
        last = (yield [text(terminal, max(0, end - 240), end)])[0] if end else ""
        return bool(PROMPT.search(str(last or "")))

    def _can_be_revealed(self, field: Ref) -> Generator[list[Call], list, bool]:
        """Is there a button beside this field that shows its text?"""
        row = field
        for _ in range(2):
            above = as_ref((yield [prop(row, "Parent")])[0])
            if above is None:
                break
            row = above
        level = [row]
        for _ in range(3):
            answers = yield [prop(r, "ChildCount") for r in level]
            level = [r for r, count in zip(level, answers) if count and count <= 12]
            level = [k for answer in (yield [kids(r) for r in level]) for k in as_refs(answer)][:40]
            if any(REVEAL.search(str(name or "")) for name in (yield [prop(k, "Name") for k in level if k != field])):
                return True
        return False


# ------------------------------------------------------------------ small things


def topmost(nodes: list[Node], x: float, y: float, popup: bool | None, tables: Container[int] = ()) -> Node | None:
    """What a click reaches: the button rather than the label inside it, the row rather than its cell, and the list
    rather than the button that fills it. A page and a dialog hide what is drawn before them. `tables`: those (by id) that
    were too long to be listed."""
    def counts(n: Node) -> bool:
        return useful(n.role, n.st) or n.role == R.WEB or n.role in DIALOGS or id(n) in tables

    hit = None
    for n in as_drawn(nodes):
        if n.up and popup in (None, n.top.popup) and inside(n.seen, x, y):
            if hit and counts(hit):
                inner = any(a is hit for a in n.above())
                if not counts(n) and not (inner and hit.role in DIALOGS):
                    continue                    # Chrome's window has an empty panel over everything
                if inner and hit.role in USEFUL and useful(n.role, n.st) and n.role not in HEADERS and (
                        n.role == R.CELL or same_place(n.seen, hit.seen) and USEFUL[n.role][1] <= USEFUL[hit.role][1]):
                    continue
            hit = n
    return hit


def as_shown(app: App, field: Ref) -> Call:
    """The beginning of the text of a field as one sees it: dots when it is hidden. GTK 4 hands out hidden text in the clear,
    but not to this question."""
    return ask(field, TEXT, "GetStringAtOffset", "iu", 0, PARAGRAPH) if app.nested else text(field, 0, 3)


def is_hidden(shown: Any) -> bool:
    return bool(HIDDEN.fullmatch(str(shown[0] if isinstance(shown, (list, tuple)) and shown else shown or "")))


# ------------------------------------------------------------------ the process


def main() -> int:
    conn = Conn()
    try:
        display = Display()
    except NoDisplay as e:
        print(f"a11y: {e}", file=sys.stderr)
        return 1
    worker, loop, waiting = Worker(display), GLib.MainLoop(), b""
    worker.bus.lost = loop.quit             # what is known about programs is worth nothing on another bus: begin anew
    methods = {"snapshot": worker.snapshot, "at": worker.at, "focused": worker.focused}

    def request(message: dict) -> None:
        def done(value: Any) -> None:
            conn.answer(message["id"], {"value": value, "bus": connected})

        connected = worker.bus.connect()
        if not connected:
            return done(None)
        job = Job(worker.bus, message["until"], done, message["m"])
        job.start(methods[message["m"]](job, **message["p"]))

    def readable(fd: int, condition: int) -> bool:
        nonlocal waiting
        data = os.read(fd, 1 << 16)
        if not data:
            loop.quit()
            return False
        *lines, waiting = (waiting + data).split(b"\n")
        for line in lines:
            if line.strip():
                request(json.loads(line))
        return True

    GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, 0, GLib.IO_IN | GLib.IO_HUP, readable)
    connected = worker.bus.connect()
    conn.event("ready", bus=connected)
    if connected:
        worker.begin()
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
