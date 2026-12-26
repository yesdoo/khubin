"""From what a program tells about its controls to the short list the AI gets: what can be used, under which name, and which of it
counts. The same on every system. Whoever reads a tree brings `Item`s, and nodes with the fields of a11y_tree.Node.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable

from a11y_roles import DIALOGS, FIELDS, HEADERS, POPUPS, USEFUL, R, S, useful

Box = tuple[float, float, float, float]             # x, y, width, height
Ref = Any                                           # what the system calls an object
Node = Any                                          # see a11y_tree.Node: ref, up, kids, top, st, role, name, box, clip, seen, above()


NAME = 60               # letters of a name
# Not every password field says that it is one. GTK 4 calls an entry that hides its text, and libadwaita's own password
# row, a plain text box. What gives them away is their name, or a button next to them that shows the text.
SECRET = re.compile(r"pass( ?(word|phrase|code)|wd)|\bpin\b|\bcvv2?\b|รหัสผ่าน|รหัสลับ", re.I)
HIDDEN = re.compile("[•●∙⬤⚫✱✺]+")          # what programs show instead of the letters
SEARCH = re.compile(r"search|find|ค้นหา", re.I)
REVEAL = re.compile(r"(show|hide|reveal|toggle|view).{0,12}(pass ?(word|phrase|code)|text\b)|(แสดง|ซ่อน|ดู)รหัส", re.I)
# "[sudo] password for malee: ", "Enter pass phrase for key.pem:" at the very end of a terminal's text, and what has been typed after it
PROMPT = re.compile(r"(pass ?(word|phrase|code)|verification code|\bpin\b|รหัสผ่าน)[^\n]{0,120}[:：]\s*[*•●]*$", re.I)
# Chrome tells the memory use of a tab in its name.
MEMORY = re.compile(r" - [^-]+ - [\d.,]+\s?[KMG]B$")


def overlap(a: Box, b: Box) -> Box:
    x, y = max(a[0], b[0]), max(a[1], b[1])
    return x, y, max(0.0, min(a[0] + a[2], b[0] + b[2]) - x), max(0.0, min(a[1] + a[3], b[1] + b[3]) - y)


def inside(box: Box, x: float, y: float) -> bool:
    return box[0] <= x < box[0] + box[2] and box[1] <= y < box[1] + box[3]


class Item:
    """Something the AI can act on."""
    __slots__ = ("ref", "role", "st", "name", "box", "popup", "node", "page", "text", "secret")

    def __init__(self, ref: Ref, role: int, st: int, name: str, box: Box, node: Node | None = None, page: Node | None = None,
                 popup: bool = False):
        self.ref, self.role, self.st, self.name, self.box = ref, role, st, name, box
        self.node, self.page, self.popup = node, page, popup        # where it was found: in the tree, or on a web page
        self.text: str | None = None
        self.secret = role == R.PASSWORD

    @property
    def middle(self) -> tuple[float, float]:
        return self.box[0] + self.box[2] / 2, self.box[1] + self.box[3] / 2


def tidy(words: object) -> str:
    """One line, at most 60 letters, without the marks that stand for pictures and embedded objects."""
    parts = str(words or "").replace("￼", " ").split()
    half = len(parts) // 2
    if half and len(parts) == 2 * half and parts[:half] == parts[half:]:
        parts = parts[:half]            # GTK 4 reads a menu button's name twice while its menu is open
    s = " ".join(parts)
    return s if len(s) <= NAME else s[:NAME - 1].rstrip() + "…"


def called(role: int, name: object) -> str:
    """The name of a thing without what only decorates it."""
    s = tidy(name)
    return s.rstrip(" :") if role in FIELDS else MEMORY.sub("", s) if role == R.TAB else s


def sounds_secret(role: int, name: str) -> bool:
    return role == R.PASSWORD or role in FIELDS and bool(SECRET.search(name)) and not SEARCH.search(name)


def node_item(n: Node) -> Item | None:
    if n.up is None or not useful(n.role, n.st):
        return None
    box = n.seen
    if min(box[2], box[3]) < 3 or box[2] * box[3] < 0.15 * n.box[2] * n.box[3]:
        return None                     # scrolled out of sight, or all but
    if n.role == R.SPIN:                # its middle could be the minus button; keep to the part with the number
        buttons = 2 * min(box[3], 36 * n.top.scale)
        if box[2] > 1.4 * buttons:
            box = (box[0], box[1], box[2] - buttons, box[3])
    popup = n.top.popup or any(a.up and (a.role in POPUPS or a.st & S.MODAL) for a in n.above())
    return Item(n.ref, n.role, n.st, "", box, node=n, popup=popup)


def merge(items: list[Item]) -> list[Item]:
    """Many controls are reported twice: a button in a toggle button in GTK 4, a link in a list item on the web."""
    items = list({i.ref: i for i in items}.values())            # the entries of an open list in GTK 3 hang in two places
    heads = {id(i.node.up) for i in items if i.node and i.role in HEADERS}
    items = [i for i in items if id(i.node) not in heads]       # the row that only holds the headers
    by_node = {id(i.node): i for i in items if i.node}
    out: list[Item] = []
    for i in items:
        if i.node:
            twin = next((by_node[id(a)] for a in i.node.above() if id(a) in by_node), None)
        else:                           # what is inside a thing on a page follows right after it
            twin = next((t for t in reversed(out[-4:]) if t.node is None and same_place(t.box, i.box)), None)
        if twin is not None and same_place(twin.box, i.box):
            if USEFUL[i.role][1] > USEFUL[twin.role][1] and i.role != R.TOGGLE:
                twin.role, twin.ref = i.role, i.ref
            twin.st |= i.st & ~S.SENSITIVE
            twin.name = twin.name or i.name
            if i.node:
                by_node[id(i.node)] = twin
            continue
        if i.node and twin and (twin.role == R.ROW and i.role == R.CELL
                                or twin.role == R.COMBO_BOX and i.role not in FIELDS and not i.popup):
            continue                    # a cell of a row that is listed itself; what a closed combo box shows inside
        out.append(i)
    return out


def same_place(a: Box, b: Box) -> bool:
    both = overlap(a, b)
    return both[2] * both[3] >= 0.6 * max(a[2] * a[3], b[2] * b[3], 1)


def find_secrets(items: list[Item], nested: bool) -> None:
    """Mark the fields whose text nobody may read, before anything is read."""
    reveals = [i.middle for i in items if i.role not in FIELDS and REVEAL.search(i.name)]
    for i in items:
        if i.role in FIELDS:
            x, y, w, h = i.box
            i.secret = sounds_secret(i.role, i.name) or any(y < ry < y + h and x < rx < x + w + 2 * h for rx, ry in reveals)
            # GTK 4 hands out hidden text in the clear and does not say that it is hidden. A field without any name could
            # be such a one: what is in it is not read either.
            if nested and i.role in (R.ENTRY, R.TEXT) and not i.name:
                i.st &= ~S.EDITABLE


def uncovered(items: list[Item], front: Iterable[Box], windows: Iterable[Box]) -> list[Item]:
    """Leave out what an open menu or dialog of the window hides (`front`), or another window above it."""
    front, windows = list(front), list(windows)
    return [i for i in items if not any(inside(b, *i.middle) for b in windows)
            and (i.popup or not any(inside(b, *i.middle) for b in front))]


def dialogs(nodes: Iterable[Node]) -> list[Box]:
    """Dialogs that are drawn inside their window. One with a window of its own has nothing above it in the tree."""
    return [n.seen for n in nodes if n.role in DIALOGS and n.up]


def in_reading_order(items: list[Item]) -> list[Item]:
    """Line by line. Things are on one line when their middles are at about the same height."""
    lines: list[list[Item]] = []
    for i in sorted(items, key=lambda i: i.middle[1]):
        first = lines[-1][0] if lines else None
        if first and i.middle[1] - first.middle[1] < min(first.box[3], i.box[3], 60) / 2:
            lines[-1].append(i)
        else:
            lines.append([i])
    return [i for line in lines for i in sorted(line, key=lambda i: i.box[0])]


def choose(items: list[Item], limit: int, named: bool = True) -> list[Item]:
    """The most useful ones: open menus and dialogs first, then as one reads, from top to bottom."""
    ordered = in_reading_order([i for i in items if i.popup]) + in_reading_order([i for i in items if not i.popup])
    if len(ordered) > limit:
        same = Counter((i.role, i.name) for i in items if i.name)
        before: Counter = Counter()             # how many of its kind come before it
        nth: dict[int, int] = {}
        for i in ordered:
            nth[id(i)] = before[i.role]
            before[i.role] += 1

        def worth(i: Item) -> float:
            # A button that is there once for every line of a list ("Star") says less than the lines do. And the fortieth
            # checkbox says less than the first link.
            return (USEFUL[i.role][1] + 100 * i.popup + 60 * bool(i.st & S.FOCUSED) - 14 * (named and not i.name)
                    - 12 * (not i.st & S.SENSITIVE) - min(20, 4 * same[i.role, i.name]) - nth[id(i)] / 3)
        kept = {id(i) for i in sorted(ordered, key=worth, reverse=True)[:limit]}
        ordered = [i for i in ordered if id(i) in kept]
    return ordered


def as_element(i: Item) -> dict:
    words = [word for bit, word in ((S.FOCUSED, "focused"), (S.SELECTED, "selected"), (S.EXPANDED, "expanded")) if i.st & bit]
    if i.st & (S.CHECKED | S.PRESSED) and i.role != R.TAB:
        words.append("pressed" if i.role in (R.TOGGLE, R.BUTTON, R.MENU_BUTTON) else "checked")
    if i.st & S.READ_ONLY:
        words.append("read-only")
    elif not i.st & S.SENSITIVE and i.role not in (R.DOCUMENT, R.TERMINAL):
        words.append("disabled")
    if i.text is not None:
        words.append(f'"{i.text}"' if i.text else "empty")
    x, y, w, h = i.box
    return {"role": USEFUL[R.PASSWORD if i.secret else i.role][0], "name": i.name, "x": round(x), "y": round(y),
            "w": round(w), "h": round(h), "state": " ".join(words)}


def _belong_together(label: Node, field: Node) -> bool:
    """A label that is buried in a part of its own (the page of a notebook, a group) speaks of that part."""
    around = {id(a) for a in field.above()}
    return any(id(a) in around for a in list(label.above())[:2])


def labels_inside(i: Item, labels: list[Node]) -> list[Node]:
    """The texts that belong to a control, such as the words on a button."""
    if i.node is None:
        return []
    return [n for n in labels if any(a is i.node for a in n.above())][:3]


def label_beside(i: Item, free: list[Node]) -> Node | None:
    """The label left of a field, or else right above it. `free`: those that do not belong to a control."""
    if i.node is None or i.role not in FIELDS | {R.SLIDER, R.CHECK_BOX, R.SWITCH, R.TOGGLE}:
        return None
    x, y, w, h = i.box
    best, nearest = None, 220 * i.node.top.scale
    for n in free:
        lx, ly, lw, lh = n.box
        if n.top is not i.node.top:
            continue
        if min(y + h, ly + lh) - max(y, ly) > 0.5 * min(h, lh) and lx + lw <= x + 8:
            gap = x - lx - lw
        elif ly + lh <= y + 4 and lx < x + w and lx + lw > x:
            gap = 16 * (y - ly - lh)
        else:
            continue
        if gap < nearest and _belong_together(n, i.node):
            best, nearest = n, gap
    return best
