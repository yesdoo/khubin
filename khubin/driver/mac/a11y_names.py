"""What things are called when they do not say so themselves, and what is written, ticked and chosen in them.

These questions are only asked about what makes it into the list for the AI. The text of a password field is never asked for.
"""
from __future__ import annotations

from typing import Iterable

from ..a11y_items import HIDDEN, NAME, REVEAL, Item, called, tidy
from ..a11y_roles import FIELDS, ITEMS, TICKS, R, S
from . import a11y_api as api
from .a11y_tree import Node, Reader
from .a11y_words import HAVE_MENUS, LABELS, LEAVES, TITLE_BAR, role_of

MORE = ("AXTitleUIElement", "AXPlaceholderValue", "AXHelp")
FAR = 200                       # how far left of a field its label may be, in points
EVERYWHERE = (-1e6, -1e6, 2e6, 2e6)


class Namer:
    def __init__(self, reader: Reader):
        self.r, self.ask = reader, reader.ask

    # ---------------------------------------------------------------- names

    def name(self, items: list[Item]) -> None:
        """Find a name for what has not told one: its label, the text inside it, its tooltip, or the text next to it."""
        labels = [n for n in self.r.nodes if n.role == "AXStaticText"           # texts that do not belong to a control
                  and not any(role_of(a.role, a.kind, a.up.role if a.up else "") is not None for a in n.above())]
        for i in items:
            i.name = called(i.role, self.find(i.page, i.role, labels))

    def find(self, n: Node, role: int, labels: list[Node]) -> str:
        if n.kind in TITLE_BAR:
            return TITLE_BAR[n.kind]
        if role in ITEMS:
            return self.text_inside(n)
        said = self.ask(api.several, n.el, MORE, otherwise={})
        if (title := said.get("AXTitleUIElement")) is not None and not isinstance(title, str) and (name := self.words(title)):
            return name
        for key in ("AXPlaceholderValue", "AXHelp"):
            if isinstance(said.get(key), str) and said[key].strip():
                return said[key]
        if role not in FIELDS and (name := self.text_inside(n)):
            return name
        if (role in FIELDS or role in TICKS or role == R.SLIDER) and (label := beside(n, labels)):
            return self.words(label.el)
        return "Search" if n.kind == "AXSearchField" else ""

    def words(self, el: object) -> str:
        """What a label says. It is the only thing whose value is read without a second thought."""
        said = self.ask(api.several, el, ("AXRole", "AXValue", "AXTitle", "AXDescription"), otherwise={})
        if said.get("AXRole") not in LABELS:
            said.pop("AXValue", None)
        # One that shows "1" and is described as "Software Update Available, 1 new item" is better called the second.
        return max((v for key in ("AXValue", "AXTitle", "AXDescription") if isinstance(v := said.get(key), str)), key=lambda v: len(v.strip()), default="")

    def text_inside(self, n: Node) -> str:
        """The first texts in a row, a button or an entry of a list, as one reads them. Three levels down at most."""
        if n.role in LABELS or n.role == "AXTextField" and n.kind != "AXSecureTextField":
            return self.short_text(n)                                       # it is the text itself
        if n.role in HAVE_MENUS:
            return ""
        level = [n]
        for _ in range(3):
            below = [k for m in level for k in (m.kids if m.kids and not m.waiting else self._kids(m))]
            found: list[str] = []
            for k in below[:8]:
                if len(found) < 3 and k.role != "AXImage" and (
                        words := self.short_text(k) if k.role in (*LABELS, "AXTextField") else k.name if k.role in LEAVES else ""):
                    found.append(words)
            # What a picture shows only counts when there are no words: in the side bar of the Finder it says "clock" beside "Recents".
            if words := " ".join(dict.fromkeys(found)) or next((k.name for k in below if k.role == "AXImage" and k.name), ""):
                return words
            level = [k for k in below if k.role not in LEAVES][:4]
        return ""

    def _kids(self, n: Node) -> list[Node]:
        n.kids, n.waiting = [], 0
        found = self.ask(api.some, n.el, "AXChildren", 0, 4) or []
        return [k for el in found if (k := self.r.look(el, n, n.seen, n.popup, n.page))]

    def short_text(self, n: Node) -> str:
        if n.kind == "AXSecureTextField":
            return ""
        if n.role in LABELS:
            return self.words(n.el)
        count = self.ask(api.get, n.el, "AXNumberOfCharacters")
        if isinstance(count, (int, float)) and count > 4 * NAME:
            return self.ask(api.letters, n.el, 0, 2 * NAME, otherwise="")
        value = self.ask(api.get, n.el, "AXValue")
        return value if isinstance(value, str) and value.strip() else n.name

    def from_around(self, field: Node) -> tuple[str, bool]:
        """(the label of a field that has no name, whether a button beside it shows its text): only the window around it can
        tell. The two levels above it are enough."""
        up, before = field.up, len(self.r.nodes)
        for _ in range(2):
            if up is None or up.role in ("AXWindow", "AXWebArea"):
                break
            for el in self.r.inside(up)[:40]:
                if el != field.el:
                    self.r.look(el, up, up.seen if min(up.seen[2:]) > 0 else EVERYWHERE)
            around = self.r.nodes[before:]
            if any(REVEAL.search(n.name) for n in around if n.role not in LABELS):
                return "", True
            if label := beside(field, [n for n in around if n.role == "AXStaticText"]):
                return self.words(label.el), False
            parent = self.ask(api.get, up.el, "AXParent")
            up = self.r.look(parent, None, EVERYWHERE) if parent is not None else None
        return "", False

    # ---------------------------------------------------------------- values

    def read_values(self, items: list[Item]) -> None:
        """What is ticked, chosen and typed in. Chrome does not say what is ticked: that is a part of its mode for screen readers."""
        for i in sorted(items, key=lambda i: (i.role not in FIELDS, i.role not in TICKS)):
            if i.secret:
                continue
            if i.role in (R.ENTRY, R.TEXT):
                self._read_field(i)
            elif i.role in (R.COMBO_BOX, R.SLIDER, R.SPIN):
                value = self.ask(api.get, i.ref, "AXValue")
                if isinstance(value, str):
                    i.text = tidy(value)
                elif isinstance(value, (int, float)):
                    i.text = f"{value:g}"
            elif i.role in TICKS or i.role == R.TAB:
                if self.ask(api.get, i.ref, "AXValue") == 1:
                    i.st |= S.EXPANDED if i.page.role == "AXDisclosureTriangle" else S.SELECTED if i.role == R.TAB else S.CHECKED

    def _read_field(self, i: Item) -> None:
        count = self.ask(api.get, i.ref, "AXNumberOfCharacters")
        if isinstance(count, (int, float)) and count <= NAME:
            value = self.ask(api.get, i.ref, "AXValue") if count else ""
            if isinstance(value, str):
                if HIDDEN.fullmatch(value.strip()):
                    i.secret = True
                else:
                    i.text = tidy(value)
        if i.st & S.SENSITIVE and self.ask(api.settable, i.ref, "AXValue", otherwise=True) is False:
            i.st |= S.READ_ONLY


def beside(field: Node, labels: Iterable[Node]) -> Node | None:
    """The text left of a field, or else right above it."""
    x, y, w, h = field.box
    best, nearest = None, float(FAR)
    for n in labels:
        lx, ly, lw, lh = n.box
        if n.el == field.el:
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
