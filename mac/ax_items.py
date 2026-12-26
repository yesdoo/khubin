"""From everything that was found to the short list the AI gets: which of it counts, in which order, and in which words.

There is nothing of macOS in here. These are the rules of khubin/driver/a11y_items.py, on items that say in words what they are
instead of in numbers of the Linux system, so that all three systems can share them.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator

Box = tuple[float, float, float, float]         # x, y, width, height

NAME = 60               # letters of a name
FIELDS = {"field", "password field", "combo box", "number field"}
BUTTON_LIKE = {"toggle button", "button"}

# The same patterns as in a11y_items.py: not every password field says that it is one.
SECRET = re.compile(r"pass( ?(word|phrase|code)|wd)|\bpin\b|\bcvv2?\b|รหัสผ่าน|รหัสลับ", re.I)
HIDDEN = re.compile("[•●∙⬤⚫✱✺]+")
SEARCH = re.compile(r"search|find|ค้นหา", re.I)
REVEAL = re.compile(r"(show|hide|reveal|toggle|view).{0,12}(pass ?(word|phrase|code)|text\b)|(แสดง|ซ่อน|ดู)รหัส", re.I)
PROMPT = re.compile(r"(pass ?(word|phrase|code)|verification code|\bpin\b|รหัสผ่าน)[^\n]{0,120}[:：]\s*[*•●]*$", re.I)


@dataclass(slots=True, eq=False)
class Item:
    """Something the AI can act on."""
    el: Any
    word: str                           # "button"
    worth: int
    box: Box                            # the part of it that can be seen
    name: str = ""
    above: tuple[Any, ...] = ()         # what it hangs in (any objects), the nearest first
    popup: bool = False                 # it belongs to an open menu, popover or question
    page: bool = False                  # it stands on a web page
    enabled: bool = True
    focused: bool = False
    selected: bool = False
    expanded: bool = False
    on: bool = False                    # ticked, or pressed in
    fixed: bool = False                 # a field one can only read
    text: str | None = None
    node: Any = field(default=None, repr=False)

    @property
    def middle(self) -> tuple[float, float]:
        return self.box[0] + self.box[2] / 2, self.box[1] + self.box[3] / 2


def inside(b: Box, x: float, y: float) -> bool:
    return b[0] <= x < b[0] + b[2] and b[1] <= y < b[1] + b[3]


def overlap(a: Box, b: Box) -> Box:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    return x0, y0, max(0.0, min(a[0] + a[2], b[0] + b[2]) - x0), max(0.0, min(a[1] + a[3], b[1] + b[3]) - y0)


def same_place(a: Box, b: Box) -> bool:
    both = overlap(a, b)
    return both[2] * both[3] >= 0.6 * max(a[2] * a[3], b[2] * b[3], 1)


def tidy(words: object) -> str:
    """One line, at most 60 letters, without the marks that stand for pictures and embedded objects."""
    s = " ".join(str(words if words is not None else "").replace("￼", " ").split())
    return s if len(s) <= NAME else s[:NAME - 1].rstrip() + "…"


def called(word: str, name: object) -> str:
    return tidy(name).rstrip(" :") if word in FIELDS else tidy(name)


def sounds_secret(word: str, name: str) -> bool:
    return word == "password field" or word in FIELDS and bool(SECRET.search(name)) and not SEARCH.search(name)


def find_secrets(items: list[Item]) -> None:
    """Mark the fields whose text nobody may read, before anything is read: by their name, or by a button beside them that
    shows the text."""
    reveals = [i.middle for i in items if i.word not in FIELDS and REVEAL.search(i.name)]
    for i in items:
        x, y, w, h = i.box
        if i.word in FIELDS and (sounds_secret(i.word, i.name) or any(y < ry < y + h and x < rx < x + w + 2 * h for rx, ry in reveals)):
            i.word = "password field"


def merge(items: list[Item]) -> list[Item]:
    """Some controls are reported twice, one inside the other in the same place. The more useful one stays."""
    by_node = {id(i.node): i for i in items if i.node is not None}
    out: list[Item] = []
    for i in items:
        twin = next((by_node[id(a)] for a in i.above if id(a) in by_node), None)
        if twin is not None and twin is not i and same_place(twin.box, i.box):
            if i.worth > twin.worth:
                twin.word, twin.worth, twin.el = i.word, i.worth, i.el
            twin.name, twin.focused, twin.selected, twin.on = twin.name or i.name, twin.focused or i.focused, twin.selected or i.selected, twin.on or i.on
            by_node[id(i.node)] = twin
            continue
        out.append(i)
    return out


def uncovered(items: list[Item], front: Iterable[Box], windows: Iterable[Box]) -> list[Item]:
    """Leave out what an open menu or question hides (`front`), or another window above it."""
    front, windows = list(front), list(windows)
    return [i for i in items if not any(inside(b, *i.middle) for b in windows)
            and (i.popup or not any(inside(b, *i.middle) for b in front))]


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
    """The most useful ones: open menus and questions first, then as one reads, from top to bottom."""
    ordered = in_reading_order([i for i in items if i.popup]) + in_reading_order([i for i in items if not i.popup])
    if len(ordered) <= limit:
        return ordered
    same = Counter((i.word, i.name) for i in items if i.name)
    before: Counter = Counter()
    nth: dict[int, int] = {}
    for i in ordered:
        nth[id(i)] = before[i.word]
        before[i.word] += 1

    def worth(i: Item) -> float:
        # A button that is there once for every line of a list says less than the lines do, and the fortieth checkbox less
        # than the first link.
        return (i.worth + 100 * i.popup + 60 * i.focused - 14 * (named and not i.name) - 12 * (not i.enabled)
                - min(20, 4 * same[i.word, i.name]) - nth[id(i)] / 3)
    kept = {id(i) for i in sorted(ordered, key=worth, reverse=True)[:limit]}
    return [i for i in ordered if id(i) in kept]


def states(i: Item) -> Iterator[str]:
    if i.focused:
        yield "focused"
    if i.selected:
        yield "selected"
    if i.expanded:
        yield "expanded"
    if i.on and i.word != "tab":
        yield "pressed" if i.word in BUTTON_LIKE else "checked"
    if i.fixed:
        yield "read-only"
    elif not i.enabled:
        yield "disabled"
    if i.text is not None and i.word != "password field":
        yield f'"{i.text}"' if i.text else "empty"


def as_element(i: Item) -> dict:
    x, y, w, h = i.box
    return {"role": i.word, "name": i.name, "x": round(x), "y": round(y), "w": round(w), "h": round(h), "state": " ".join(states(i))}
