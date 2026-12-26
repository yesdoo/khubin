"""What the AI's drawings consist of, and what they point at. Unchanged from tandem/ui/glass.py: the port should move these lines to a
file of their own, because the rest of that file is GTK."""
from __future__ import annotations

import math
import re
from typing import Any

from .places import Rect

# What each drawing needs, in css px. A path stays in the AI's own pixels and brings its scale with it.
SHAPES = {"circle": "x y r ry", "box": "x y w h", "arrow": "x y x2 y2", "text": "x y", "draw": ""}
TIP = 24                                    # css px around the tip of an arrow: there is what it points at
PATH = re.compile(r"[MmLlHhVvCcSsQqTtAaZz0-9eE\s,.+-]{1,6000}")


def shape(op: dict) -> dict | None:
    """One drawing as the page wants it, or None when it makes no sense."""
    kind = op.get("op")
    if kind not in SHAPES:
        return None
    out: dict[str, Any] = {"op": kind, "label": str(op.get("label") or op.get("text") or "")[:400]}
    try:
        for name in SHAPES[kind].split():
            out[name] = float(op.get("ry", op["r"]) if name == "ry" else op[name])      # a round one only says r
            if not math.isfinite(out[name]):
                return None
        if kind == "draw":
            out["path"], out["scale"] = op["path"], float(op.get("scale") or 1)
            if not PATH.fullmatch(out["path"]) or not 0 < out["scale"] < 100:
                return None
    except (KeyError, TypeError, ValueError):
        return None
    return out if out["label"] or kind != "text" else None


def target(op: dict) -> Rect | None:
    """The part of the screen that a drawing points at, which has to stay in sight. None for a mere note."""
    s = shape(op) or {}
    if s.get("op") == "circle":
        x, y, w, h = s["x"] - s["r"], s["y"] - s["ry"], 2 * s["r"], 2 * s["ry"]
    elif s.get("op") == "box":
        x, y, w, h = s["x"], s["y"], s["w"], s["h"]
    elif s.get("op") == "arrow":
        x, y, w, h = s["x2"] - TIP, s["y2"] - TIP, 2 * TIP, 2 * TIP
    else:
        return None
    return Rect(round(x), round(y), max(1, round(w)), max(1, round(h)))
