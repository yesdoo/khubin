"""One thing: what is under a point, or what has the keyboard."""
from __future__ import annotations

import itertools
import time
from typing import Any

from ..a11y_items import HIDDEN, PROMPT, called, sounds_secret, tidy
from ..a11y_roles import FIELDS, ITEMS, TICKS, USEFUL, R
from . import a11y_api as api
from .a11y_names import Namer
from .a11y_tree import WALK, Node, Reader, box_of, is_a_name, node_of
from .a11y_words import CONTAINERS, LABELS, PLAIN, role_of

IN_CACHE = 0.008                # seconds until a browser that answered from memory has looked itself
CLIMB = 6                       # levels from the text on a button to the button
SMALL_TICK = 40                 # points; a real box to tick is smaller, a button that only calls itself one is not
BROWSERS = {"chromium", "gecko", "webkit"}
CHOSEN = {"AXTable": "AXSelectedRows", "AXOutline": "AXSelectedRows", "AXList": "AXSelectedChildren"}


def at(r: Reader, x: float, y: float) -> dict:
    found: dict = {}
    for again in (False, True):
        el = r.ask(api.at, r.app, x, y)
        found = describe(r, el, CLIMB) if el is not None else {}
        # Chrome answers from memory first and looks itself afterwards. Nobody is asked before a click on something to
        # tick, so there the second answer counts.
        if again or r.sort != "chromium" or found.get("role") not in {USEFUL[t][0] for t in TICKS} or r.clock.left() < 3 * IN_CACHE:
            break
        time.sleep(IN_CACHE)
    return found


def focused(r: Reader) -> dict:
    el = r.ask(api.get, r.app, "AXFocusedUIElement")
    if el is None:
        return {}
    chosen = CHOSEN.get(r.ask(api.get, el, "AXRole"))
    if chosen and (rows := r.ask(api.some, el, chosen, 0, 1)):
        el = rows[0]                        # the list has the keyboard, and in it this is what Return acts on
    return describe(r, el, 0)


def describe(r: Reader, el: Any, climb: int = CLIMB) -> dict:
    """`climb`: how far it may be from the text on a button to the button."""
    chain = _chain(r, el, climb)
    if not chain:
        return {}
    if chain[0].focused and chain[0].role in ("AXTextField", "AXTextArea"):     # also one in a row: it is being written in
        hit, role = chain[0], R.PASSWORD if chain[0].kind == "AXSecureTextField" else R.ENTRY
    else:
        hit, role = next(((n, role) for n in chain[:climb + 1] if (role := _role(r, n)) is not None), (chain[0], None))
    namer = Namer(r)
    if r.sort == "terminal" and hit.role == "AXTextArea":
        return _told(USEFUL[R.TERMINAL][0], hit.name, _asks_for_password(r, hit.el), True)
    if role is None:
        name = namer.words(hit.el) if hit.role in LABELS else hit.name if hit.role not in CONTAINERS else ""
        return _told(PLAIN.get(hit.role, "part"), name)
    if role == R.COLUMN_HEADER:
        return _told(USEFUL[role][0], hit.name or namer.find(hit, role, []))
    name = hit.name or role in ITEMS and hit is not chain[0] and namer.text_inside(chain[0]) or namer.find(hit, role, [])
    secret, editable = role == R.PASSWORD, False
    if role in FIELDS:
        if not name and role != R.COMBO_BOX:
            name, secret_ = namer.from_around(hit)
            secret |= secret_
        name = called(role, name)
        secret |= sounds_secret(role, name)
        editable = hit.role != "AXPopUpButton" and bool(r.ask(api.settable, hit.el, "AXValue", otherwise=True))
        if not secret and hit.role in ("AXTextField", "AXTextArea"):
            count = r.ask(api.get, hit.el, "AXNumberOfCharacters")
            if isinstance(count, (int, float)) and count > 0:           # never ask beyond the end of a text: see a11y_api.letters
                secret = bool(HIDDEN.fullmatch(str(r.ask(api.letters, hit.el, 0, min(3, int(count)), otherwise="")).strip()))
    if role in TICKS and r.sort in BROWSERS and hit.name and hit.box[2] > SMALL_TICK:
        role = R.BUTTON     # a page may call its button "Delete account" a switch, and nobody is asked before a click on something to tick
    return _told(USEFUL[R.PASSWORD if secret else role][0], called(role, name), secret, editable)


def _told(role: str, name: str, password: bool = False, editable: bool = False) -> dict:
    return {"role": role, "name": tidy(name), "password": password, "editable": editable}


def _chain(r: Reader, el: Any, climb: int) -> list[Node]:
    """It and what it hangs in, as far as that is of interest."""
    chain: list[Node] = []
    for _ in range(climb + 2):
        said = r.ask(api.several, el, (*WALK, "AXParent"), otherwise={})
        if "AXRole" not in said:
            break
        chain.append(node_of(el, said, box_of(said) or (0, 0, 0, 0)))
        if len(chain) > 1:
            chain[-2].up = chain[-1]
            if any(_role(r, n) is not None for n in chain[:-1] if not _may_be_a_name(n)):
                break
        if chain[-1].role in ("AXWebArea", "AXWindow", "AXApplication") or (el := said.get("AXParent")) is None:
            break
    return chain


def _role(r: Reader, n: Node) -> int | None:
    """In a table on a web page a text field is one. The Finder calls the names of files so, and there the row counts."""
    if r.sort not in BROWSERS and is_a_name(n):
        return None
    return role_of(n.role, n.kind, n.up.role if n.up and not (n.role == "AXTextField" and r.sort in BROWSERS) else "")


def _may_be_a_name(n: Node) -> bool:
    """Not known yet: it hangs in a group, and nobody has asked what that hangs in."""
    return n.role == "AXTextField" and not n.kind and not n.focused and bool(n.up) and n.up.role == "AXGroup" and n.up.up is None


def _asks_for_password(r: Reader, terminal: Any) -> bool:
    """"[sudo] password for ann:" at the very end of what stands in a terminal."""
    said = r.ask(api.several, terminal, ("AXNumberOfCharacters", "AXSelectedTextRange"), otherwise={})
    count, caret = said.get("AXNumberOfCharacters"), said.get("AXSelectedTextRange")
    if not isinstance(count, (int, float)) or count <= 0:
        return False
    end = int(caret[0]) if isinstance(caret, tuple) and 0 < caret[0] <= count else int(count)
    last = r.ask(api.letters, terminal, end - 240, min(end, 240), otherwise="")
    return bool(PROMPT.search(last.rstrip()))
