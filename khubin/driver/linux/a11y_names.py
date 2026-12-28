"""From the tree of a window to things with a name: which of its nodes can be used, and what each of them is called."""
from __future__ import annotations

from typing import Generator, Iterable

from ..a11y_items import Box, Item, called, tidy
from ..a11y_roles import DIALOGS, FIELDS, POPUPS, R, S, useful
from .a11y_bus import ACCESSIBLE, Call, Ref, as_refs, ask, prop, text
from .a11y_tree import Node

LABELLED_BY = 2         # a kind of relation between objects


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


def dialogs(nodes: Iterable[Node]) -> list[Box]:
    """Dialogs that are drawn inside their window. One with a window of its own has nothing above it in the tree."""
    return [n.seen for n in nodes if n.role in DIALOGS and n.up]


class Namer:
    """Finds a name for what has none: from its label, the text inside it, its description or the label next to it."""

    def __init__(self, nodes: list[Node]):
        self._labels = [n for n in nodes if n.role in (R.LABEL, R.STATIC)]
        self._free: list[Node] | None = None        # those that do not belong to a control

    def name(self, items: list[Item]) -> Generator[list[Call], list, None]:
        """Fill in `item.name`: what the walk has brought, else what the program says now, else what stands around it."""
        for i in items:
            if i.node and i.node.name is not None:
                # Files gives its places the text of their tooltips; what stands there is the label.
                label = self._inside(i) if i.role == R.LIST_ITEM else []
                i.name = tidy(label[0].name if len(label) == 1 and label[0].name else i.node.name)
        asked = [i for i in items if not i.name and (i.node is None or i.node.name is None)]
        for i, name in zip(asked, (yield [prop(i.ref, "Name") for i in asked])):
            i.name = tidy(name)
        yield from self._from_tool_bar([i for i in items if not i.name])
        yield from self._from_around([i for i in items if not i.name])
        for i in items:
            i.name = called(i.role, i.name)

    def _from_around(self, items: list[Item]) -> Generator[list[Call], list, None]:
        answers = yield [c for i in items for c in (ask(i.ref, ACCESSIBLE, "GetRelationSet"), prop(i.ref, "Description"),
                                                    ask(i.ref, ACCESSIBLE, "GetAttributes"))]
        labels: dict[int, list[Ref]] = {}
        for i, relations in zip(items, answers[0::3]):
            own = [r for kind, refs in relations or () if kind == LABELLED_BY for r in as_refs(refs)]
            # The number that is drawn above a slider is its value, not its name.
            labels[id(i)] = own or ([] if i.role in (R.SLIDER, R.TEXT) else [n.ref for n in self._inside(i)])
        near = {id(i): n for i in items if not labels[id(i)] and (n := self._beside(i))}
        wanted = list(dict.fromkeys([r for refs in labels.values() for r in refs] + [n.ref for n in near.values()]))
        texts = yield [c for r in wanted for c in (prop(r, "Name"), text(r))]
        said = {r: tidy(name) or tidy(words) for r, name, words in zip(wanted, texts[0::2], texts[1::2])}
        for i, description, attributes in zip(items, answers[1::3], answers[2::3]):
            i.name = (tidy(" ".join(dict.fromkeys(said[r] for r in labels[id(i)] if said[r]))) or tidy(description)
                      or tidy((attributes or {}).get("placeholder-text")) or (said[near[id(i)].ref] if id(i) in near else ""))

    def _inside(self, i: Item) -> list[Node]:
        if i.node is None:
            return []
        return [n for n in self._labels if any(a is i.node for a in n.above())][:3]

    def _beside(self, i: Item) -> Node | None:
        """The label left of a field, or else right above it."""
        if i.node is None or i.role not in FIELDS | {R.SLIDER, R.CHECK_BOX, R.SWITCH, R.TOGGLE}:
            return None
        if self._free is None:
            self._free = [n for n in self._labels if not any(useful(a.role, a.st) for a in n.above())]
        x, y, w, h = i.box
        best, nearest = None, 220 * i.node.top.scale
        for n in self._free:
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

    def _from_tool_bar(self, items: list[Item]) -> Generator[list[Call], list, None]:
        """LibreOffice names the bar around a lone button, or around the formula line, instead of these."""
        bars = [(i, a) for i in items if i.node for a in list(i.node.above())[:3]
                if a.role == R.TOOL_BAR and (len(a.kids) == 1 or i.role == R.ENTRY)]
        for (i, _), name in zip(bars, (yield [prop(a.ref, "Name") for _, a in bars])):
            i.name = tidy(name)


def _belong_together(label: Node, field: Node) -> bool:
    """A label that is buried in a part of its own (the page of a notebook, a group) speaks of that part."""
    around = {id(a) for a in field.above()}
    return any(id(a) in around for a in list(label.above())[:2])
