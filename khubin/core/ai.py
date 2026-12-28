"""What the settings window can see and do about the AI: which ways there are, connecting and leaving them, the budget, and what the person
agrees to. The ways themselves are in ways/, and know nothing of windows.

From the window comes `ai {do, way, ...}`:
    look                                        tell me everything (also what runs on this computer already, which takes up to 2.5 s)
    connect {way, key, address, model, other}   as far as the way takes them; a second one gives up the first
    paste {address}                             ChatGPT, when the browser was on another device: the address on which it has ended
    cancel                                      give up connecting
    choose {way}                                one that is connected already
    disconnect {way}
    agree {way}                                 to what this way asks for, or without `way` the one in use
    budget {way, usd}                           a month; 0 for none
To the window goes `ai`, whole every time and in the person's language: see `AI.told`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import traceback
from typing import Any, Callable, Coroutine
from urllib.parse import urlsplit

from . import brain, ways
from .brain import Both, BrainError
from .first_words import WORDS
from .settings import Settings
from .texts import TEXTS
from .ways.way import Step, Taken, Way

log = logging.getLogger("khubin")
WANTS_THEM = {"no_key", "bad_key", "signed_out", "not_allowed", "consent"}      # the person has to do something about the AI itself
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
        self._wrong = False                     # the address that they have pasted belongs to no sign-in of ours
        self.broken: Both | None = None         # why the one in use does not work: its key or its sign-in is no longer good

    # ---------------------------------------------------------------- for the pages of the first start, see first_run.Facts

    def works(self) -> bool:
        """May it be asked? Whether it answers only a request can tell; then somebody calls spoiled()."""
        if self.broken:
            return False
        try:
            brain.load()
        except BrainError:
            return False
        return True

    def spoiled(self, e: BrainError) -> bool:
        """A request has shown that the person has to do something about the AI. False: nothing that a page of ours could put right."""
        if brain.own_file().is_file() or ways.keys.given() or e.code not in WANTS_THEM:
            return False
        if e.code != "consent" and self.settings["ai"]["way"]:
            self.broken = e.says or TEXTS.get(e.code, TEXTS["unknown"])
        return True

    def facts(self) -> dict[str, Any]:
        ai, busy, said = self.settings["ai"], self._busy, self._said
        w = ways.ways().get(ai["way"])
        c = w.consent(ai["of"].get(w.id, {}), self.settings["model"]) if w else None
        who = (w.maker or urlsplit(ai["of"].get(w.id, {}).get("address", "")).hostname or "") if w else ""
        if busy and not w:
            who = ways.ways()[busy[0]].maker
        trouble = ""
        if self._wrong:
            trouble = WORDS["wrong_address"].title
        elif said and said[1].code not in ("", "model"):
            trouble = self._on_a_page(ways.ways()[said[0]], said[1])
        elif self.broken:
            trouble = self.broken
        return {"ai": self.works(), "ai_name": who, "local": ai["way"] == "local", "spoiled": ai["way"] if self.broken else "",
                "other": {k: v for k, v in ai["of"].get("other", {}).items() if k in ("address", "model")}, "connected": tuple(k for k, there in self._connected.items() if there),
                "consent": self._in_words(c.says) if c and c.id not in ai["agreed"] else "",
                "fetching": None if not busy else -1 if busy[1].share is None else busy[1].share, "ai_says": self._in_words(busy[1].says) if busy else "",
                "address": busy[1].address if busy else "", "trouble": self._in_words(trouble), "choices": tuple(said[1].choices) if said else (),
                "offers": tuple((o["address"], o["name"], m) for o in self._offers.get("local", []) for m in o["models"]),
                "wants_key": bool(said) and said[1].code == "no_key"}

    @staticmethod
    def _on_a_page(w: Way, t: Taken) -> Both:
        """The ways speak to somebody who reads it in the bar, and send them to the settings. Here they are where it can be put right."""
        fix = t.fix if isinstance(t.fix, tuple) else (t.fix, t.fix)
        if "Settings" in fix[1] and " > " not in fix[1]:
            fix = WORDS["copy_again"].title if w.takes == "key" else ("", "")
        return tuple(s.join(filter(None, (t.says[i], fix[i]))) for i, s in enumerate((" ", ". ")))        # type: ignore[return-value]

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
            self._wrong = not any([paste(str(p.get("address", ""))) for w in ways.ways().values() if (paste := getattr(w, "paste", None))])
            self.tell()
        elif what == "choose" and way:
            self._said = None
            self._set(way=way.id)
        elif what == "disconnect" and way:
            self._give_up()
            self._later(self._disconnect(way))
        elif what == "agree" and (w := way or ways.ways().get(self.settings["ai"]["way"])):
            if c := w.consent(self.settings["ai"]["of"].get(w.id, {}), self.settings["model"]):
                self._set(agreed=[*dict.fromkeys([*self.settings["ai"]["agreed"], c.id])])
        elif what == "budget" and way and way.paid:
            self._allow(way, p.get("usd"))
        else:
            log.warning("the window wants something unknown of the AI: %s", what)

    def _give_up(self) -> None:
        if self._job:
            self._job.cancel()
        self._job = self._busy = self._said = None
        self._wrong = False

    def _set(self, way: str | None = None, of: dict[str, dict] | None = None, agreed: list[str] | None = None) -> None:
        """Into the settings, and from there to whoever is asked next. of: what is new about a way."""
        ai = json.loads(json.dumps(self.settings["ai"]))
        for id_, about in (of or {}).items():
            ai["of"][id_] = {**ai["of"].get(id_, {}), **about}
        if way is not None:
            self.broken = None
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
        self._job, self._busy, self._said, self._wrong = None, None, (w.id, taken), False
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
