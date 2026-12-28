"""How steps and drawings look to the person: captions for the bar, shapes for the screen, colours by name."""
from __future__ import annotations

from typing import Any

from .actions import Action
from .state import Frame
from .texts import tr

NAMED = {"black": "#000000", "white": "#ffffff", "red": "#e5484d", "green": "#2f9e5b", "blue": "#2f6feb", "yellow": "#ffd43b", "orange": "#ff7a1a",
         "purple": "#7c4dff", "pink": "#ff6fae", "gray": "#6b7280", "grey": "#6b7280", "brown": "#8d5a3b", "navy": "#14213d", "teal": "#12908e",
         "cyan": "#22b8cf"}


def caption(lang: str, a: Action) -> str:
    """What a step is called in the bar."""
    name = a.label or a.text
    if a.verb == "type":
        name = "“" + a.text.replace("\n", " ⏎ ")[:40] + ("…" if len(a.text) > 40 else "") + "”"
    elif a.verb == "url":
        name = a.text.split("://", 1)[-1].split("/", 1)[0]
    elif a.verb in ("key", "hold"):
        name = "+".join(p.capitalize() for p in a.text.split("+")) + (f" ({a.label})" if a.label else "")
    key = {"triple": "do_click", "middle": "do_click", "focus": "do_open", "hold": "do_key"}.get(a.verb, "do_" + a.verb)
    return tr(lang, key, name[:60]).strip()


def shape(a: Action, frame: Frame) -> dict[str, Any]:
    """A drawing line of the AI in css px, as the bar's process wants it."""
    f = frame.factor
    op: dict[str, Any] = {"op": a.verb, "label": a.label}
    if a.verb == "draw":
        return op | {"path": a.text, "scale": f}
    op["x"], op["y"] = frame.css(a.x, a.y)
    if a.verb in ("circle", "guide"):
        op |= {"op": "circle", "r": round(a.n * f), "ry": round(a.y2 * f)}
    elif a.verb == "box":
        op["w"], op["h"] = round(a.x2 * f), round(a.y2 * f)
    elif a.verb == "arrow":
        op["x2"], op["y2"] = frame.css(a.x2, a.y2)
    elif a.verb == "text":
        op["label"] = a.text
    return op


def recoloured(theme: dict[str, str], pairs: str) -> dict[str, str]:
    """The theme after a line such as: style background #102030 text white."""
    out = dict(theme)
    for pair in pairs.split():
        key, _, colour = pair.partition("=")
        if len(colour) == 4 and colour.startswith("#"):
            colour = "#" + "".join(c * 2 for c in colour[1:])
        out[key] = NAMED.get(colour, colour)
    return out
