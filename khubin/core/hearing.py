"""Who turns speech into words: our own recogniser (khubin/ears), or besides it a service that the person has chosen, on the internet or on a computer of
theirs. That one hears every whole sentence once more, and when it answers in time its words count. second.py asks here and keeps the order; whom one can
choose, and how one is connected, is in ways/hearers.py.

From the window comes `hearing {do, way, ...}`:
    look                                tell me everything, also what runs on this computer already. Whoever has been given up gets another chance
    choose {way}                        "own", or somebody whose key we have
    connect {way, key, address, model}  as far as they have typed it; a second one gives up the first
    model {way, model}                  another model of somebody who is connected
    cancel                              give up connecting
    disconnect {way}
Nobody is taken before the test sentence has come back from them, whatever the order was called. To the window goes `hearing`, whole every time and in the
person's language: see `Hearing.told`.
"""
from __future__ import annotations

import asyncio
import logging
import time
import traceback
from dataclasses import dataclass
from typing import Any, Callable, Coroutine
from urllib.parse import urlsplit

from .. import host
from . import ways
from .brain import Both
from .settings import Settings
from .ways import hearers, keys
from .ways.hearers import LEAST, WHO, Who, key_for, patience
from .ways.net import at_home
from .ways.openai_protocol import LIST, ServiceError
from .ways.purse import Purse
from .ways.transcribe import THAI, UNKNOWN, WORDS, Line, believed, length, service_at
from .ways.way import GONE, NOT_GONE, Step, Taken

log = logging.getLogger("khubin")
# Seconds in which nobody asks a service that has failed: from the second time on, longer each time; or at once the long one, when only the person can help.
REST, LONG_REST = 30, 600
ASLEEP = 240                    # seconds without a question after which a server at home may have put its model away. Most do so after 5 minutes
NOT_TWICE = 3600                # seconds in which the same trouble is not told again
PASSES = {"line", "slow", "loading", "server", "rate", "not_running", "lan", "name", "request", "size", "policy"}      # the next sentence may work all the same
MEANWHILE = ("ตอนนี้คู่บินฟังเองแทน", "Khubin listens by itself for now")
NOT_CONNECTED = ("เชื่อมต่อไม่สำเร็จ", "It could not be connected")


@dataclass(eq=False)
class InUse:
    """How it goes with the service that is chosen."""
    chosen: tuple                       # as the settings have it: way, address, model, seconds for the test sentence
    line: Line
    trouble: ServiceError | None = None
    failed: int = 0                     # sentences in a row
    resting: asyncio.TimerHandle | None = None
    doubted: bool = False               # nobody waits for it before it has answered once
    told: bool = False                  # they know that it does not answer at the moment
    waking: asyncio.Task | None = None
    tried_at: float = 0                 # when it last answered or was woken, by the clock on the wall: the other one stands still while a laptop sleeps


class Hearing:
    def __init__(self, settings: Settings, tell: Callable[..., Any], change: Callable[[str, Any], None], later: Callable[[Coroutine], asyncio.Task],
                 say: Callable[[str], Any]):
        """The first four as in ai.py. say(text): a sentence in the bar."""
        self.settings, self._tell, self._change, self._later, self._say = settings, tell, change, later, say
        self._use: InUse | None = None
        self._keys: dict[str, bool] = {}                # for whom there is a key, or none is needed, as we last looked: the store of keys may take seconds
        self._models: list[str] = []                    # of "other", as it last told them
        self._offers: list[tuple[str, str, str]] = []
        self._job: asyncio.Task | None = None
        self._busy: tuple[str, Step] | None = None
        self._said: tuple[str, Taken] | None = None     # how the last attempt ended
        self._told_at: dict[str, float] = {}            # which trouble the person has heard of, and when
        self._purses: dict[str, Purse] = {}

    # ---------------------------------------------------------------- a sentence

    @property
    def elsewhere(self) -> bool:
        """Somebody else is chosen, and worth asking. tell() is called whenever this changes."""
        use = self._in_use()
        return use is not None and use.resting is None

    async def ask(self, sound: bytes, own: str) -> str | None:
        """What the service has heard in this piece (16 kHz mono s16le), of which ours has made `own`. None when ours count: it is silent, it refuses, or its
        answer is not to be believed. Never raises, and never takes longer than patience()."""
        use = self._in_use()
        if not sound or not use or use.resting or use.waking:
            return None
        if use.doubted:
            self._rouse(use)
            return None
        words, cost, purses, seconds = None, 0.0, [], length(sound)
        try:
            async with asyncio.timeout(patience(seconds, use.chosen[3])):
                key, purses = await self._key_and_purses(use)
                cost = use.line.price * seconds         # also when it is broken off: it has been asked
                text, cost = await use.line.transcribe(sound, key, bool(THAI.search(own)))
            use.failed = 0
            self._works(use)
            words = believed(text, own, seconds) or None
        except TimeoutError:
            self._fails(use, ServiceError("network", "", "slow"))
        except ServiceError as e:
            cost = 0.0
            self._fails(use, e)
        except Exception as e:
            _mistake("asking", e)
        finally:
            for purse in purses if cost else ():
                purse.add(cost)
                purse.guessed = purse.guessed or use.line.price == UNKNOWN
        return words

    def wake(self) -> None:
        """For the moment when the microphone opens, or a voice begins. A server at home puts its model away when nobody has asked for a while, and to load it
        takes longer than anybody waits for a sentence: so it hears two words of the test sentence now. If it was switched off it may be back; and if this
        laptop was carried into another network, whoever has that address there hears nothing of the person."""
        if (use := self._in_use()) and use.line.at_home and time.time() - use.tried_at > ASLEEP:
            self._rouse(use)

    def _rouse(self, use: InUse) -> None:
        """Does it answer at all? While we find out nobody waits for it."""
        async def work() -> None:
            try:
                await hearers.awake(use.line, (await self._key_and_purses(use))[0])
                self._works(use)
            except ServiceError as e:
                use.doubted = True
                self._fails(use, e)
            except Exception as e:
                _mistake("waking", e)
            finally:
                use.waking = None
        if not use.waking:
            use.tried_at, use.waking = time.time(), self._later(work())

    def _works(self, use: InUse) -> None:
        use.tried_at, use.doubted = time.time(), False
        if use.trouble and use is self._use:
            log.info("hearing %s: good", use.chosen[0])
            use.trouble = None
            self._rested(use)

    def _fails(self, use: InUse, e: ServiceError) -> None:
        """Ours count. Nobody shall wait at every sentence for somebody who does not come: after the second time, or at once when only the person can put it
        right, it is not asked for a while."""
        if use is not self._use:
            return                                      # they have chosen somebody else meanwhile
        e.worded(use.line.service, use.line.model, WORDS)
        use.trouble, use.failed = e, use.failed + 1
        log.warning("hearing %s: %s", use.chosen[0], e.about)
        if rest := _rest(e, use.failed):
            if use.resting:                             # two were asked at the same time
                use.resting.cancel()
            use.doubted, use.resting = True, asyncio.get_running_loop().call_later(rest, self._rested, use)
        elif e.about in ("slow", "loading") and use.line.at_home:
            self._rouse(use)                            # it may only have to load its model, and goes on with that when somebody waits for it
        use.told = use.told and use.failed > 1          # whoever dies in the middle of a sentence is a broken line now, and nobody at the next one
        if not (use.told and e.about in PASSES) and time.monotonic() - self._told_at.get(e.about, float("-inf")) > NOT_TWICE:
            self._told_at[e.about], use.told = time.monotonic(), True
            self._say(self._in_words(_both(e.says, MEANWHILE)))
        self.tell()

    def _rested(self, use: InUse) -> None:
        if use.resting:
            use.resting.cancel()
        use.resting = None
        self.tell()

    def _in_use(self) -> InUse | None:
        """None: ours. Or no address, which only somebody can have entered who has written into the settings file."""
        h = self.settings["hearing"]
        way, about = h["way"], h["of"].get(h["way"], {})
        chosen = way, about.get("address", ""), about.get("model", ""), about.get("seconds", 1)
        if not self._use or self._use.chosen != chosen:
            self._change_over()
            try:
                if way != "own":
                    self._use = InUse(chosen, Line(WHO[way].service or service_at(chosen[1]), chosen[2] or next(iter(WHO[way].models), ""), LEAST))
            except ServiceError:
                pass
        return self._use

    def _change_over(self) -> None:
        """Whatever was wrong with the one in use is over, and so is the line to it."""
        if use := self._let_go():
            self._later(use.line.close())

    def _let_go(self) -> InUse | None:
        use, self._use = self._use, None
        for job in filter(None, (use.waking, use.resting) if use else ()):
            job.cancel()
        return use

    async def _key_and_purses(self, use: InUse) -> tuple[str, list[Purse]]:
        """The key, read anew every time because they may have taken it away. And who counts what it costs: with the key of an AI also the purse of that one,
        because its budget is for the key."""
        way, base = use.chosen[0], use.line.service.base
        key, ai = await asyncio.to_thread(key_for, base)
        if not key and use.line.service.needs_key:
            raise ServiceError("no_key", "", "no_key")
        purses, of = [self._purse(way)], self.settings["ai"]["of"].get(ai, {})
        if ai and (ai != "other" or of.get("address") == base) and (purse := ways.ways()[ai].purse):
            if 0 < of.get("budget", 0) <= purse.month:
                raise ServiceError("limit", "", "own_budget")
            purses.append(purse)
            if of.get("budget", 0) and use.line.service.needs_key:
                use.line.price = use.line.price or UNKNOWN
        return key, purses

    def _purse(self, way: str) -> Purse:
        path = host.state_dir() / f"spent-hearing-{way}.json"
        if way not in self._purses or self._purses[way].path != path:
            self._purses[way] = Purse(path)
        return self._purses[way]

    # ---------------------------------------------------------------- what the window is told

    def told(self) -> dict[str, Any]:
        """
        chosen   own | openrouter | openai | other
        ways     [{id, name, privacy, costs, connected (one click is enough), kept (there is something to forget: a key may lack credit), address, model,
                 models (that can be chosen), seconds (for the test sentence) or None, spent {today, month} in dollars or None}]
        said     {way, ok, says, fix, code}: how the last attempt ended, else None
        trouble  why the chosen one does not work at the moment, "" when it does
        app.py puts `here` and `page` beside it.
        """
        way, t = self._said or ("", None)
        return {"chosen": self.settings["hearing"]["way"], "ways": [self._way(id_, w) for id_, w in WHO.items()], "trouble": self._in_words(self._trouble()),
                "said": {"way": way, "ok": t.kept, "says": self._in_words(t.says), "fix": self._in_words(t.fix), "code": t.code} if t else None}

    def status(self) -> dict[str, str]:
        """For the command line and a report: who is chosen, and what is wrong with them at the moment, as a code of ours and in words for the person."""
        use, says = self._in_use(), self._in_words(self._trouble())
        return {"way": self.settings["hearing"]["way"], "trouble": use.trouble.about if use and use.trouble else "address" if says else "", "says": says}

    def _way(self, id_: str, w: Who) -> dict[str, Any]:
        about = self.settings["hearing"]["of"].get(id_, {})
        address, model = about.get("address", ""), about.get("model", "") or next(iter(w.models), "")
        home = bool(address) and at_home(urlsplit(address).hostname or "")
        costs, privacy = hearers.AT_HOME if home else (w.costs, w.privacy)
        purse = None if id_ == "own" or home else self._purse(id_)
        return {"id": id_, "name": self._in_words(w.name), "costs": self._in_words(costs), "connected": self._connected(id_), "kept": bool(about),
                "address": address, "model": model, "privacy": self._in_words(privacy).replace("{maker}", hearers.MAKERS.get(model.partition("/")[0], model)),
                "models": list(w.models) or sorted({*self._models, model} - {""}) if id_ != "own" else [], "seconds": about.get("seconds"),
                "spent": {"today": round(purse.today, 4), "month": round(purse.month, 4)} if purse and (w.service or purse.month) else None}

    def facts(self) -> dict[str, Any]:
        """For the page on which they choose: the same fields as AI.facts(), because what that says of the AI must not stand there."""
        busy, t, of = self._busy, self._said[1] if self._said else None, self.settings["hearing"]["of"].get("other", {})
        trouble = _both(t.says, t.fix) if t and t.code not in ("", "model") else self._trouble()
        return {"consent": "", "address": "", "connected": tuple(filter(self._connected, WHO)), "other": {k: v for k, v in of.items() if k in ("address", "model")},
                "fetching": -1 if busy else None, "ai_says": self._in_words(busy[1].says) if busy else "", "trouble": "" if busy else self._in_words(trouble),
                "choices": tuple(t.choices) if t else (), "offers": tuple(self._offers), "wants_key": bool(t) and t.code == "no_key",
                "again": bool(t) and t.code in ("limit", "overloaded", "network")}

    def _connected(self, way: str) -> bool:
        return way == "own" or self._keys.get(way, False)

    def _trouble(self) -> Both | str:
        """Why the one that is chosen does not work at the moment."""
        if use := self._in_use():
            return _both(use.trouble.says, use.trouble.fix) if use.trouble else ""
        return "" if self.settings["hearing"]["way"] == "own" else _both(*hearers.NO_ADDRESS)

    def _in_words(self, both: Both | str) -> str:
        return both if isinstance(both, str) else both[0 if self.settings["language"] == "th" else 1]

    def tell(self) -> None:
        self._tell(**self.told())

    async def look(self) -> None:
        """They are in the settings: whoever had been given up gets another chance. And what may have changed: keys, and what runs on this computer."""
        self._told_at.clear()
        if use := self._in_use():
            use.failed, use.doubted = 0, use.doubted and use.line.at_home
            self._rested(use)
            if use.doubted:                             # somebody else may have that address by now: two words first, as in wake()
                self._rouse(use)
        await self._look_for_keys()
        self.tell()
        self._offers, self._models = await asyncio.gather(hearers.nearby(), self._models_of_other())
        self.tell()

    async def _look_for_keys(self) -> None:
        for way, w in list(WHO.items())[1:]:            # ours needs none
            try:
                s = w.service or service_at(self.settings["hearing"]["of"].get(way, {}).get("address", ""))
                self._keys[way] = not s.needs_key or bool((await asyncio.to_thread(key_for, s.base))[0])
            except ServiceError:                        # nobody has entered an address
                self._keys[way] = False

    async def _models_of_other(self) -> list[str]:
        if self.settings["hearing"]["way"] != "other" or not self._keys.get("other"):         # only shown for the one in use, and nobody else is to hear of us
            return []
        line = Line(service_at(self.settings["hearing"]["of"]["other"]["address"]), hurry=LEAST)
        try:
            return await hearers.within(LIST, line.models((await asyncio.to_thread(key_for, line.service.base))[0]), line)
        except ServiceError:
            return []
        finally:
            await line.close()

    # ---------------------------------------------------------------- what the window wants

    def do(self, p: dict) -> None:
        """One wish of the window."""
        what, way = p.get("do"), str(p.get("way", ""))
        if what == "look":
            self._later(self.look())
        elif what == "cancel":
            self._give_up()
            self.tell()
        elif what == "choose" and way == "own":
            self._give_up()
            self._set("own", self.settings["hearing"]["of"])
        elif what in ("choose", "connect", "model") and way in WHO and way != "own":
            self._give_up()
            self._job = self._later(self._connect(way, {k: v for k in ("key", "address", "model") if isinstance(v := p.get(k), str)}))
        elif what == "disconnect" and way in WHO and way != "own":
            self._give_up()
            self._later(self._disconnect(way))
        else:
            log.warning("the window wants something unknown of the hearing: %s", what)

    def _give_up(self) -> None:
        if self._job:
            self._job.cancel()
        self._job = self._busy = self._said = None

    def _set(self, way: str, of: dict[str, dict]) -> None:
        """Into the settings, and from there to the next sentence."""
        self._change("hearing", {"way": way, "of": of})
        self.tell()

    async def _connect(self, way: str, given: dict[str, str]) -> None:
        def step(s: Step) -> None:
            self._busy = way, s
            self.tell()

        try:
            taken = await hearers.connect(WHO[way], given, self.settings["hearing"]["of"].get(way, {}), self.settings["language"] == "th", step)
        except Exception as e:                          # never leave the window waiting
            _mistake("connecting", e)
            taken = Taken(False, NOT_CONNECTED, code="unknown")
        self._job, self._busy, self._said = None, None, (way, taken)
        log.info("hearing %s: %s", way, taken.code or "good")
        h = self.settings["hearing"]
        if taken.kept:
            self._change_over()                         # also when nothing but the key is new
            self._told_at.clear()
        before = h["of"].get(way, {})
        # Also when it only lacks credit: then nobody has to type it again. But it does not take the place of one that is in use, or has worked before.
        if taken.kept or taken.about and way != h["way"] and "seconds" not in before:
            self._set(way if taken.kept else h["way"], {**h["of"], way: {**before, **taken.about}})
        # An address that stands nowhere any more takes its key along: nobody could ask us to forget it. OpenRouter and OpenAI have an entry of their own.
        stays = {self.settings["hearing"]["of"].get(way, {}).get("address"), *(w.service.base for w in WHO.values() if w.service), None}
        for left in {before.get("address"), taken.about.get("address")} - stays:
            await asyncio.to_thread(keys.forget, hearers.key_name(left))
        await self._look_for_keys()
        self.tell()
        if way == "other" and taken.kept:
            self._models = await self._models_of_other()
            self.tell()

    async def _disconnect(self, way: str) -> None:
        """Forgets the key for speech, but never the one with which an AI is asked at the same service. First nobody is sent there any more: the store of keys
        may take its time, or refuse."""
        s, h, self._said = WHO[way].service, self.settings["hearing"], (way, Taken(False, GONE))
        self._set("own" if h["way"] == way else h["way"], {k: v for k, v in h["of"].items() if k != way})
        base = s.base if s else h["of"].get(way, {}).get("address")
        if base and not await asyncio.to_thread(keys.forget, hearers.key_name(base)):
            self._said = way, Taken(False, NOT_GONE, code="unknown")
        await self._look_for_keys()
        self.tell()

    async def close(self) -> None:
        """Hang up."""
        self._give_up()
        if use := self._let_go():
            await use.line.close()


def _rest(e: ServiceError, failed: int) -> float:
    """Seconds in which it is not asked again, after so many failures in a row."""
    if e.about not in PASSES:
        return LONG_REST
    times = failed if e.about == "rate" else failed - 1
    return min(LONG_REST, max(e.wait or 0, REST * 2 ** (times - 1))) if times else 0


def _both(*parts: Both | str | None) -> Both:
    """Several sentences for the person in a row."""
    th, en = ([p if isinstance(p, str) else p[i] for p in parts if p] for i in (0, 1))
    return " ".join(th), ". ".join(en)


def _mistake(what: str, e: Exception) -> None:
    """Without its text: a key or somebody's words may stand in it."""
    at = traceback.extract_tb(e.__traceback__)[-1]
    log.error("%s somebody who hears failed: %s in %s:%s", what, type(e).__name__, at.filename, at.lineno)
