"""What the settings window can see and do about the AI: which ways there are, connecting and leaving them, the budget, and what the person
agrees to. The ways themselves are in ways/, and know nothing of windows.

From the window comes `ai {do, way, ...}`:
    look                                        tell me everything (also what runs on this computer already, which takes up to 2.5 s)
    connect {way, key, address, model, other}   as far as the way takes them; a second one gives up the first
    paste {address}                             ChatGPT, when the browser was on another device: the address on which it has ended
    cancel                                      give up connecting
    choose {way}                                one that is connected already
    disconnect {way}
    agree {consent}                             the id of what they agree to
    budget {way, usd}                           a month; 0 for none
To the window goes `ai`, whole every time and in the person's language: see `AI.told`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import traceback
from typing import Any, Callable, Coroutine

from . import brain, ways
from .brain import Both, BrainError
from .settings import Settings
from .ways.way import Step, Taken, Way

log = logging.getLogger("khubin")
TEXTS_OF_A_STEP = 0.2                           # seconds: a download says how far it is more often than anybody can read


class AI:
    def __init__(self, settings: Settings, tell: Callable[..., Any], change: Callable[[str, Any], None], later: Callable[[Coroutine], asyncio.Task]):
        """tell(**what): to the window. change(key, value): one setting, which also makes new conversations. later(work): in the background."""
        self.settings, self._tell, self._change, self._later = settings, tell, change, later
        self._connected: dict[str, bool] = {}   # as we last looked: the store of keys may take seconds
        self._offers: dict[str, list[dict]] = {}
        self._job: asyncio.Task | None = None
        self._busy: tuple[str, Step] | None = None
        self._said: tuple[str, Taken] | None = None     # how the last attempt ended

    # ---------------------------------------------------------------- what the window is told

    def told(self) -> dict[str, Any]:
        """
        chosen  the way in use, "" for none
        own     the person has a brain.py of their own: that one is used, whatever is chosen here
        ways    [{id, name, maker, takes: key | sign_in | address | nothing, costs, privacy, page (where a key is made), connected, address, model,
                spent {today, month, guessed, budget} in dollars or None, consent {id, says, agreed} or None, offers [{address, name, models}]}]
        busy    {way, says, share (0..1) or None, address (to open in a browser, "" for none)} while one is being connected, else None
        said    {way, ok, says, fix, code, choices (models)}: how the last attempt ended, else None
        """
        ai = self.settings["ai"]
        busy, said = self._busy, self._said
        return {"chosen": ai["way"], "own": brain.own_file().is_file(), "ways": [self._way(w, ai) for w in ways.ways().values()],
                "busy": {"way": busy[0], "says": self._in_words(busy[1].says), "share": busy[1].share, "address": busy[1].address} if busy else None,
                "said": {"way": said[0], "ok": said[1].kept, "says": self._in_words(said[1].says), "fix": self._in_words(said[1].fix), "code": said[1].code,
                         "choices": said[1].choices} if said else None}

    def _way(self, w: Way, ai: dict) -> dict[str, Any]:
        about, purse = ai["of"].get(w.id, {}), w.purse
        c = w.consent(about, self.settings["model"])
        return {"id": w.id, "name": self._in_words(w.name), "maker": w.maker, "takes": w.takes, "costs": self._in_words(w.costs), "privacy": self._in_words(w.privacy),
                "page": w.page, "connected": self._connected.get(w.id, False), "address": about.get("address", ""), "model": about.get("model", ""),
                "spent": {"today": round(purse.today, 4), "month": round(purse.month, 4), "guessed": purse.guessed, "budget": about.get("budget", 0)} if purse else None,
                "consent": {"id": c.id, "says": self._in_words(c.says), "agreed": c.id in ai["agreed"]} if c else None, "offers": self._offers.get(w.id, [])}

    def _in_words(self, both: Both | str) -> str:
        return both if isinstance(both, str) else both[0 if self.settings["language"] == "th" else 1]

    @property
    def connecting(self) -> str:
        return self._busy[0] if self._busy else ""

    def tell(self) -> None:
        self._tell(**self.told())

    async def look(self) -> None:
        """Ask again what is connected, and what runs on this computer."""
        all_, of = list(ways.ways().values()), self.settings["ai"]["of"]
        there = await asyncio.gather(*(asyncio.to_thread(w.connected, of.get(w.id, {})) for w in all_), return_exceptions=True)
        self._connected = {w.id: c is True for w, c in zip(all_, there)}
        self.tell()
        self._offers = dict(zip((w.id for w in all_), await asyncio.gather(*(w.offers() for w in all_))))
        self.tell()

    # ---------------------------------------------------------------- what the window wants

    def do(self, p: dict) -> None:
        """One wish of the window."""
        what, way = p.get("do"), ways.ways().get(p.get("way", ""))
        if what == "look":
            self._later(self.look())
        elif what == "cancel":
            self._give_up()
            self.tell()
        elif what == "connect" and way:
            self._give_up()
            self._job = self._later(self._connect(way, {k: v for k in ("key", "address", "model", "other") if isinstance(v := p.get(k), str)}))
        elif what == "paste":
            for w in ways.ways().values():
                if paste := getattr(w, "paste", None):
                    paste(str(p.get("address", "")))
        elif what == "choose" and way:
            self._set(way=way.id)
        elif what == "disconnect" and way:
            self._give_up()
            self._later(self._disconnect(way))
        elif what == "agree" and isinstance(p.get("consent"), str):
            self._set(agreed=[*dict.fromkeys([*self.settings["ai"]["agreed"], p["consent"]])])
        elif what == "budget" and way and way.paid:
            self._allow(way, p.get("usd"))
        else:
            log.warning("the window wants something unknown of the AI: %s", what)

    def _give_up(self) -> None:
        if self._job:
            self._job.cancel()
        self._job = self._busy = self._said = None

    def _set(self, way: str | None = None, of: dict[str, dict] | None = None, agreed: list[str] | None = None) -> None:
        """Into the settings, and from there to whoever is asked next. of: what is new about a way."""
        ai = json.loads(json.dumps(self.settings["ai"]))
        for id_, about in (of or {}).items():
            ai["of"][id_] = {**ai["of"].get(id_, {}), **about}
        self._change("ai", ai | ({} if way is None else {"way": way}) | ({} if agreed is None else {"agreed": agreed}))
        self.tell()

    def _allow(self, w: Way, usd: Any) -> None:
        """Counts at once, also for the conversation that goes on: no reason to begin a new one."""
        ai = json.loads(json.dumps(self.settings["ai"]))
        ai["of"].setdefault(w.id, {})["budget"] = usd
        try:
            self.settings.set("ai", ai)
        except ValueError as e:
            log.warning("setting refused: %s", e)
        else:
            w.purse.budget = usd
        self.tell()

    async def _connect(self, w: Way, given: dict[str, str]) -> None:
        me, last = asyncio.current_task(), 0.0

        def step(s: Step) -> None:
            nonlocal last
            now = asyncio.get_running_loop().time()
            if self._job is me and (s.share is None or now - last > TEXTS_OF_A_STEP):
                last, self._busy = now, (w.id, s)
                self.tell()

        try:
            taken = await w.connect(given, step)
        except BrainError as e:                 # what a way has not turned into words itself
            taken = Taken(False, e.says or ("เชื่อมต่อไม่สำเร็จ", "It could not be connected"), e.fix or "", e.code)
        except Exception as e:                  # never leave the window waiting. Not the text: a key may stand in it
            at = traceback.extract_tb(e.__traceback__)[-1]
            log.error("connecting %s failed: %s in %s:%s", w.id, type(e).__name__, at.filename, at.lineno)
            taken = Taken(False, ("เชื่อมต่อไม่สำเร็จ", "It could not be connected"), code="unknown")
        if self._job is not me:
            return
        self._job, self._busy, self._said = None, None, (w.id, taken)
        log.info("connecting %s: %s", w.id, taken.code or "good")
        if taken.kept:
            self._connected[w.id] = True
            self._set(way=w.id, of={w.id: taken.about})
        else:
            self.tell()

    async def _disconnect(self, w: Way) -> None:
        ai = self.settings["ai"]
        taken = await w.disconnect(ai["of"].get(w.id, {}))
        self._said, self._connected[w.id] = (w.id, taken), False
        of = {k: v for k, v in ai["of"].items() if k != w.id} | ({w.id: {"budget": b}} if (b := ai["of"].get(w.id, {}).get("budget")) else {})
        self._change("ai", {**ai, "of": of, "way": "" if ai["way"] == w.id else ai["way"]})
        self.tell()
