"""What the core asks of the driver and of the reader of pixels, in the terms of a request.

Every step carries the generation of the turn it belongs to; the driver refuses it once a newer one has begun.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from .. import host
from ..wire import WireError
from .actions import Action
from .guard import Focus, Spot, is_terminal
from .prompt import Screen
from .state import Frame

if TYPE_CHECKING:
    from .session import Session

# Seconds that one character may take. The driver waits for the program to show what it was sent (PACES in driver/keys.py):
# 4,000 characters at normal speed take 9 s in Chrome, up to 21 s in Writer, and 28 s where nothing is shown.
TYPING = {"slow": 0.04, "normal": 0.01, "fast": 0.0025}
SLOWEST_PROGRAM = 0.02          # seconds for each character, however fast we type: Safari on a slow Mac took 0.017
READING_TIME = 250              # ms for the text around a click. Most take 50; a busy machine needs more
AROUND = (1000, 400)            # css px around a click that are read: enough for the question of a wide dialog
READING_ON = 1500               # ms when the person would have to be asked for no other reason than that this was too little:
ALL = (8000, 8000)              # then the whole screen is read. A large window with settings has only empty space above its OK
CLICKS = ("click", "double", "triple", "right", "middle", "drag")
# The driver only knows how long the screen takes to react to the commonest steps. The others take as long as one of these.
LIKE = {**dict.fromkeys(CLICKS, "click"), "move": "click", "hold": "key", "focus": "open"}


class Hands:
    def __init__(self, session: Session):
        self._s = session
        self._typed: dict[int, int] = {}                # window -> keys that the person had pressed there when we last asked

    async def look(self) -> Frame:
        r = await self._s.driver.call("look", max=list(self._s.picture), q=80, elements=True, elements_max=60, timeout=8)
        self._s.screen_is(r.get("where"))
        return Frame(r["frame"], r["k"], self._s.scale, r.data or b"", Screen(
            tuple(r["size"]), r.get("active"), r.get("windows") or [], tuple(r["pointer"]) if r.get("pointer") else None,
            r.get("elements") or []))

    # ---------------------------------------------------------------- acting

    async def act(self, a: Action, frame: Frame | None, gen: int, aimed: bool = False) -> None:
        """aimed: the mouse has just been taken to this very place, and it was compared with the picture then."""
        s = self._s
        if frame and a.x is not None:
            at = (a.x2, a.y2) if a.verb == "drag" else (a.x, a.y)
            self._point(frame, *at, {"scroll": "scroll", "move": "move"}.get(a.verb, "click"), a.label)
        longest = 12 + a.n / 1000 + len(a.text) * max(TYPING[s.settings["speed"]], SLOWEST_PROGRAM)           # whoever hangs longer than that is ended, see Proxy
        await self._send(gen, frame, {"verb": a.verb, "x": a.x, "y": a.y, "x2": a.x2, "y2": a.y2, "n": a.n, "text": a.text,
                                      "direction": a.direction, "mods": a.mods}, longest, aimed=aimed)

    async def aim(self, x: int, y: int, frame: Frame, gen: int, check: bool = True) -> tuple[int, int]:
        """Go to the place of a click that follows, while its button is being read or the AI is still writing its name.
        Fails with "stale" when that place has changed since the picture. Returns where the mouse is now: the driver follows
        what moves."""
        self._point(frame, x, y, "move", "")
        r = await self._send(gen, frame, {"verb": "aim", "x": x, "y": y, "x2": None, "y2": None, "n": 1, "text": "", "direction": "", "mods": []}, 12, check)
        return tuple(r.get("at") or (x, y))

    async def remember(self, a: Action, frame: Frame, gen: int) -> None:
        """Before the person is asked about a click: how the button looks now that the mouse is on it. After their yes it may
        look like this or as in the picture, and both are fine."""
        await self.settle(a, gen)
        await self._s.driver.call("remember", frame=frame.n, x=a.x, y=a.y, timeout=5)

    async def _send(self, gen: int, frame: Frame | None, a: dict, timeout: float, check: bool = True, aimed: bool = False) -> dict:
        return await self._s.driver.call("act", gen=gen, frame=frame.n if frame else None, speed=self._s.settings["speed"], check=check, aimed=aimed, a=a, timeout=timeout)

    def _point(self, frame: Frame, x: int, y: int, kind: str, label: str) -> None:
        cx, cy = frame.css(x, y)
        self._s.ui.cast("pointer", x=cx, y=cy, kind=kind, label=label)

    async def settle(self, after: Action, gen: int, final: bool = False, **more: Any) -> dict:
        """Let the screen react. Between two steps only briefly; before the next picture until it is really quiet."""
        kind = LIKE.get(after.verb, after.verb)
        if after.verb == "key" and (after.text in ("return", host.KEYS["reload"]) or "enter" in after.text) or kind == "type" and final and after.text.endswith("\n"):
            kind = "enter"
        try:
            return await self._s.driver.call("settle", gen=gen, after=kind, final=final, timeout=15, **more)
        except WireError as e:
            if e.code in ("gone", "timeout"):
                raise
            return {}                                   # cancelled or taken over: the turn is being ended elsewhere

    # ---------------------------------------------------------------- knowing where we are

    async def spot(self, x: int, y: int, frame: Frame, question: bool = False) -> tuple[Spot, str]:
        """What is really at the place of a click: its name according to the program, and the text on its pixels.
        Also the title of the window. question: read what stands around it even when the button speaks for itself."""
        named, (at, near, unread) = await asyncio.gather(self._name_at(x, y, frame), self._read_at(x, y, frame, question))
        app, title = _window_at(frame, x, y)
        # A page may lay an unseen field over its button "Pay". As long as nobody can read the pixels, what the AI has seen there counts.
        unread = unread or not self._s.eyes and named.get("role") == "field"
        return (Spot(named.get("name", ""), at, near, named.get("role", ""), bool(named.get("password")), unread, named.get("app") or app, named.get("file", "")),
                named.get("window") or title)

    async def read_on(self, spot: Spot, x: int, y: int, frame: Frame) -> Spot:
        """The same place once more, with all that stands around the button, however far away, and with time enough for it."""
        at, near, unread = await self._read_at(x, y, frame, True, ALL, READING_ON)
        return replace(spot, text=at or spot.text, near=near or spot.near, unread=unread)

    async def around(self, x: int, y: int, frame: Frame) -> str:
        """The text around a button, for the card that asks about it."""
        return (await self._read_at(x, y, frame, True))[1]

    async def _name_at(self, x: int, y: int, frame: Frame) -> dict:
        try:
            return await self._s.driver.call("point", frame=frame.n, x=x, y=y, timeout=0.5)
        except WireError:
            return {}

    async def _read_at(self, x: int, y: int, frame: Frame, question: bool, around: tuple[int, int] = AROUND, budget: int = READING_TIME) -> tuple[str, str, bool]:
        eyes = self._s.eyes
        if not eyes:
            return "", "", False
        w, h = frame.screen.size
        cw, ch = min(w, round(around[0] / frame.factor)), min(h, round(around[1] / frame.factor))
        x0, y0 = max(0, min(w - cw, x - cw // 2)), max(0, min(h - ch, y - ch * 3 // 5))
        try:
            r = await self._s.driver.call("zoom", frame=frame.n, rect=[x0, y0, cw, ch], max=[2 * around[0], 2 * around[1]],
                                           timeout=max(0.6, budget / 1000))
            k = r["size"][0] / cw
            got = await eyes.read(r.data, (round((x - x0) * k), round((y - y0) * k)), max(1, round(frame.scale)), budget_ms=budget, question=question)
        except WireError:
            return "", "", True
        return got.at, got.near, not got.complete

    async def focus(self, frame: Frame) -> Focus:
        """Who has the keyboard. Without an answer in time it is the window that was in front in the picture."""
        try:
            f = await self._s.driver.call("focused", timeout=0.5)
        except WireError as e:
            if e.code == "gone":
                raise
            front = frame.screen.active or {}
            return Focus(front.get("app") or "", front.get("title") or "")
        focus = Focus(f.get("app", ""), f.get("window", ""), f.get("role", ""), f.get("name", ""), bool(f.get("password")), bool(f.get("editable")), f.get("runs"),
                      f.get("file", ""), f.get("default", ""), bool(f.get("commands")))
        window, typed = f.get("xid", 0), f.get("typed", 0)
        if is_terminal(focus) and typed != self._typed.get(window, 0):
            self._typed[window] = typed
            self._s.guard.person_typed()                # their "rm -rf " may still stand on the command line
        return focus

    def blocked(self, app: str, title: str = "") -> bool:
        """Whether this is one of the programs that the person has forbidden. What runs in a browser only shows its name in
        the title: "LINE - Google Chrome"."""
        name, parts = _plain(app), {_plain(p) for p in re.split(r"\s[-–—|·]\s|\\", title)}            # \: the Explorer may show the whole path
        return any(b and (b in name or b in parts) for b in map(_plain, self._s.settings["blocked_apps"]))

    async def opens_blocked(self, name: str) -> bool:
        """The same for a program that is to be started. The AI may call it something else than the person's list does, so
        the driver is asked which one it would be."""
        if not self._s.settings["blocked_apps"]:
            return False
        try:
            found = (await self._s.driver.call("apps", query=name, limit=1, timeout=1)).get("apps") or []
        except WireError as e:
            if e.code == "gone":
                raise
            found = []
        return any(self.blocked(n) for n in (name, *(p.get(k, "") for p in found for k in ("name", "id", "exec"))))


def _plain(name: str) -> str:
    return "".join(c for c in name.lower() if c.isalnum())


def _window_at(frame: Frame, x: int, y: int) -> tuple[str, str]:
    for w in frame.screen.windows:                      # front to back
        r = w.get("rect")
        if r and r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]:
            return w.get("app", ""), w.get("title", "")
    return "", ""
