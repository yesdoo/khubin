"""From the tree of a window to things with a name: which of its nodes can be used, and what stands in or beside one that has no name of its own."""
from __future__ import annotations

from typing import Iterable

from ..a11y_items import Box, Item, called
from ..a11y_roles import DIALOGS, FIELDS, POPUPS, R, useful
from .names_tree import Node, words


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
    popup = n.top.popup or any(a.up and a.role in POPUPS for a in n.above())
    return Item(n.ref, n.role, n.st, "", box, node=n, popup=popup)


def dialogs(nodes: Iterable[Node]) -> list[Box]:
    """Dialogs that are drawn inside their window. One with a window of its own has nothing above it in the tree."""
    return [n.seen for n in nodes if n.role in DIALOGS and n.up]


def once(items: list[Item]) -> list[Item]:
    """A menu, or a dialog with a window of its own, also stands in the tree of the window that it belongs to. The first of two counts."""
    seen, out = set(), []
    for i in items:
        if (key := (i.role, i.node.name, i.box)) not in seen:
            seen.add(key)
            out.append(i)
    return out


def name(items: list[Item], nodes: list[Node]) -> None:
    """For those that have no name of their own: the text in them, else the label beside them."""
    labels = [n for n in nodes if n.role == R.LABEL and n.name]
    free = [n for n in labels if not any(useful(a.role, a.st) for a in n.above())]
    for i in items:
        if not i.name:
            inside = [n.name for n in labels if any(a is i.node for a in n.above())][:3]
            beside = _beside(i, free) if not inside else None
            i.name = words(" ".join(dict.fromkeys(inside)) or (beside.name if beside else ""))
        i.name = called(i.role, i.name)


def _beside(i: Item, free: list[Node]) -> Node | None:
    """The label left of a field, or else right above it. `free`: those that do not belong to a control."""
    if i.role not in FIELDS | {R.SLIDER, R.CHECK_BOX, R.SWITCH, R.TOGGLE}:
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


def _belong_together(label: Node, field: Node) -> bool:
    """A label that is buried in a part of its own (the page of a notebook, a group) speaks of that part."""
    around = {id(a) for a in field.above()}
    return any(id(a) in around for a in list(label.above())[:2])
