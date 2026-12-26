"""Builds the files that are the same on every system out of the project's own, word for word, so that nothing has to be kept in step by hand:

    a11y_choose.py     the part of driver/a11y_items.py that needs neither D-Bus nor GTK, and two functions for names from around a control
    a11y_roles.py      as it is
    apps_names.py      driver/apps_names.py with the ids of Windows' own programs, and one line that looks at them
    apps_address.py    NoApp, BadAddress and `checked` out of driver/apps.py

    python3 -I make_shared.py <folder tandem/driver of the project> <this folder>          In the package they would simply be moved.
"""
import ast
import sys
from pathlib import Path

DRIVER, HERE = Path(sys.argv[1]), Path(sys.argv[2])
items, tree = (DRIVER / "a11y_items.py").read_text(), (DRIVER / "a11y_tree.py").read_text()


def segments(source: str) -> dict[str, str]:
    lines, out = source.splitlines(), {}
    for node in ast.parse(source).body:
        names = [node.name] if hasattr(node, "name") else [t.id for t in getattr(node, "targets", []) if isinstance(t, ast.Name)]
        start = min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])
        while start > 1 and lines[start - 2].startswith("#") and not lines[start - 2].startswith("# ----"):
            start -= 1                              # the comment above it belongs to it
        for n in names:
            out[n] = "\n".join(lines[start - 1:node.end_lineno])
    return out


a, b = segments(items), segments(tree)
HEAD = '''"""From what a program tells about its controls to the short list the AI gets: what can be used, under which name, and which of it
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
'''
constants = "\n".join(a[n] for n in ("NAME", "SECRET", "HIDDEN", "SEARCH", "REVEAL", "PROMPT", "MEMORY"))
parts = [HEAD.rstrip(), constants, b["overlap"], b["inside"], *(a[n] for n in ("Item", "tidy", "called", "sounds_secret"))]
parts += [a[n] for n in ("node_item", "merge", "same_place", "find_secrets", "uncovered", "dialogs", "in_reading_order", "choose", "as_element", "_belong_together")]
TAIL = '''def labels_inside(i: Item, labels: list[Node]) -> list[Node]:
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
    return best'''
(HERE / "a11y_choose.py").write_text("\n\n\n".join([*parts, TAIL]) + "\n")
(HERE / "a11y_roles.py").write_text((DRIVER / "a11y_roles.py").read_text())


# ------------------------------------------------------------------ what people call programs


def changed(text: str, *pairs: tuple[str, str]) -> str:
    for old, new in pairs:
        assert text.count(old) == 1, (text.count(old), old)
        text = text.replace(old, new)
    return text


MORE = {                                            # an id that is there -> the keys of Windows beside it (programs_win.Program.key)
    "org.gnome.ControlCenter": "windows.immersivecontrolpanel", "org.gnome.Usage": "taskmgr", "org.gnome.Cheese": "microsoft.windowscamera",
    "org.gnome.Loupe": "microsoft.windows.photos", "org.gnome.Shotwell": "microsoft.paint, mspaint", "org.gnome.Papers": "acrobat, acrord32, foxitpdfreader",
    "org.gnome.Software": "microsoft.windowsstore", "org.libreoffice.LibreOffice": "soffice, microsoft.microsoftofficehub"}
(HERE / "apps_names.py").write_text(changed(
    (DRIVER / "apps_names.py").read_text(), ("from .apps_files import Program", "from programs_win import Program"),
    ('p.id in kind.ids.replace(" ", "").split(",")', 'not {p.id, p.key}.isdisjoint(kind.ids.replace(" ", "").split(","))'),
    ('    "firefox web browser": ', '    "command prompt": "cmd", "windows powershell": "powershell",\n    "firefox web browser": '),
    *((f'{old}"', f'{old}, {new}"') for old, new in MORE.items())))

apps, stop = segments((DRIVER / "apps.py").read_text()), segments((DRIVER / "stop.py").read_text())
(HERE / "apps_address.py").write_text("\n\n\n".join([
    '''"""Which addresses are opened, and what is said when a program is not found or an address refused. The same on every system."""
from __future__ import annotations

import re
from typing import Callable, Iterable
from urllib.parse import quote, unquote, urlsplit''', stop["Refused"], apps["NoApp"], apps["BadAddress"],
    changed(apps["checked"], ("def checked(address: str)", "def checked(address: str, own_file: Callable[[str, str], str])"), ("return _own_file(s, host)", "return own_file(s, host)"),
            ("program could take for something else. Raises BadAddress.", "program could take for something else. Raises BadAddress. `own_file` says whether a file may be opened."))]) + "\n")
