"""The first five minutes: what a new person sees, in which order, and what counts as done.

Only decisions and words, no windows and no questions to the system. welcome.py tells what is true (Facts), the page shows what
view() says, and press() names what has to happen. So the order can be tested for every system on any of them.

The order follows from four rules:
- Something works before anything is asked for: a plain command needs no AI, no permission and no internet.
- A permission is asked for right before the step that needs it, and says what that step is.
- The first permission is the small one. With pictures alone Khubin can already show where things are.
- Nothing blocks. "Not now" always leads on, and whatever is missing can be put right later.

Each page can also be shown alone: when a request needs what is missing, and in the settings the one of the AI ("ai") and the one of the speech
recognition ("hear"). That one has no place in the start: ours is there, and good enough for everybody.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from .first_words import BESIDE, HERE, HEARERS, OWN, PRIVACY, RECIPE, SENT, WORDS, Way
from .texts import lasting

AGREED = 1                              # raise it when what is sent, or to whom, changes: then everybody is asked again
MAC, WINDOWS, LINUX = "mac", "win", "linux"         # as host.NAME calls them


@dataclass(frozen=True)
class Facts:
    """What is true now. welcome.py fills this in again whenever something may have changed, at least every 2 seconds."""
    system: str = LINUX
    version: tuple[int, int] = (0, 0)   # of macOS, for the names that it has changed three times
    # the AI, as AI.facts() in ai.py tells it. For the page "hear" the same is told of the speech recognition, by Hearing.facts() in hearing.py
    ai: bool = False                    # one is connected and may be used
    ai_name: str = ""                   # who gets the pictures and the words
    local: bool = False                 # it runs on this computer: nobody gets them
    spoiled: str = ""                   # the way in use, when its key or its sign-in is no longer good
    other: dict[str, str] = field(default_factory=dict)     # the address and the model of "Another service", as they are kept: nobody types them twice
    connected: tuple[str, ...] = ()     # the ways whose key or sign-in we have, in use or not
    consent: str = ""                   # in the person's language: what they have to agree to before it sees the first picture
    fetching: float | None = None       # it is being connected: the share of a download, or -1 when nobody knows how long it takes
    ai_says: str = ""                   # in the person's language: what is going on meanwhile
    address: str = ""                   # of the page on which they sign in, should no browser open
    trouble: str = ""                   # in the person's language: what did not work, or is wrong although it is connected
    choices: tuple[str, ...] = ()       # models: one of them has to be named
    offers: tuple[tuple[str, str, str], ...] = ()       # models that run on this computer: (address, program, model)
    wants_key: bool = False             # what was wrong is that nobody has typed one
    again: bool = False                 # it was not about the key: they pay, or the internet is back, and then the same once more is enough
    # what the system allows
    screen: str = "yes"                 # yes | no | asking (macOS shows its second question)
    control: str = "all"                # all | some (macOS 27.3: "Choose Apps") | none
    mic: str = "yes"                    # yes (they have turned it on, and it works) | no | unasked | missing. Never "yes" before they pressed our button
    # and the rest
    ears: str = "here"                  # the speech recognition: here | off (put off) | fetching | failed
    share: float = 1.0                  # of it that has arrived
    ears_why: str = ""                  # why it has failed: network | no_room | something else
    hearing: dict[str, Any] = field(default_factory=dict)       # the setting: who turns speech into words, {way, of: {id: {address, ...}}}
    mic_off_s: int = 60                 # the microphone goes off after so many seconds without a voice; 0: never by itself
    hotkey: tuple[str, ...] = ()        # as the settings write it: "super", "j"
    away: bool = False                  # macOS runs us from where we were downloaded: nothing would last
    report: str = ""                    # what "Report a problem" would tell


@dataclass
class First:
    """What is kept of it in the settings: {"agreed": 1, "past": ["try"], "done": false}."""
    language: str = "en"
    agreed: int = 0
    past: list[str] = field(default_factory=list)
    done: bool = False
    ways: tuple[Way, ...] = ()          # the AIs that can be connected, best first; or those who can listen
    way: str = ""                       # the one whose page is open
    candidate: str = ""                 # of those who can listen: the one that they want to try, or have tried in vain
    begun: bool = False                 # the core is at it: what is wrong from now on is about that one,
    before: set[str] = field(default_factory=set)       # and no longer what was wrong before
    elsewhere: bool = False             # they do not agree, and want to see the others
    asked: str = ""                     # the practice request that runs now
    failed: str = ""                    # and why the last one did not work

    # ---------------------------------------------------------------- the order

    def plan(self, f: Facts) -> list[str]:
        """All steps for this computer, in their order."""
        steps = ["hello", "try", "ai"]
        if f.system == MAC:
            steps += ["see", "show", "control", "do"]
        else:
            steps += ["show", "do"]
        if f.mic != "missing":
            steps.append("voice")
        return steps + ["ready"]

    def _over(self, step: str, f: Facts) -> bool:
        """Does this step need the person no longer?"""
        if step == "hello":
            return self.agreed >= AGREED
        if step in self.past:
            return True
        if step == "ai":
            return f.ai
        if step == "see":               # without an AI nobody would look: asked for when there is one
            return f.screen == "yes" or not f.ai
        if step == "control":
            return f.control == "all" or not f.ai
        if step == "show":              # nothing to look at, or nobody to look: then there is nothing to try either
            return not f.ai or f.screen != "yes"
        if step == "do":
            return not f.ai or f.screen != "yes" or f.control != "all"
        if step == "voice":
            return False
        return self.done

    def now(self, f: Facts) -> str:
        """The step to show, "" when all is done. What stops everything comes first."""
        if f.away:
            return "move"
        return "" if self.done else next((s for s in self.plan(f) if not self._over(s, f)), "")

    @staticmethod
    def missing(step: str, f: Facts) -> bool:
        """Is what this page asks for still not there?"""
        return {"ai": not f.ai, "see": f.screen != "yes", "control": f.control != "all"}.get(step, False)

    # ---------------------------------------------------------------- what the page shows

    def view(self, f: Facts, only: str = "") -> dict[str, Any]:
        """only: this page alone, not as a part of the start."""
        step = only or self.now(f)
        if step == "hear":
            self._follow(f)
        plan = [] if only else self.plan(f)
        out: dict[str, Any] = {"step": step, "n": plan.index(step) + 1 if step in plan else 0, "of": len(plan), "language": self.language}
        if not step:
            return out
        which, way = self._which(step, f), self._way(f)
        words, hearer = WORDS[which], self._hearer(f)
        args = {"ai": f.ai_name or self._say("some_ai"), "pane": pane(f.version, self.language), "screen": self._say("pane_screen"), "who": way.who if way else "",
                "hearer": hearer, "quiet": self._say("goes_off", time=lasting(self.language, f.mic_off_s)) if f.mic_off_s else self._say("stays_on")}
        lines = [SENT if x is HERE and hearer else x for x in words.lines if not (x is BESIDE and f.local)]
        out |= {"title": self._t(words.title, args), "lines": [self._t(x, args) for x in lines],
                "steps": [self._t(x, args) for x in words.steps], "note": self._t(words.note, args) if words.note else "",
                "main": self._button(words.main, args), "other": self._button(words.other, args)}
        if step == "hello" and f.ears == "here":
            out |= {"note": "", "other": None}
        if step in ("show", "do"):
            out["request"] = self._t(words.request, args)
            if self.asked:
                out["waiting"] = self._say("watch")
            elif self.failed:
                out["trouble"] = self.failed
        if step == "try":
            out["examples"] = [self._t(x, args) for x in words.examples]
        if step in ("hello", "ai", "hear"):
            out["privacy"] = self._say("privacy")               # OpenAI asks for it beside its button, and everybody should find it here
        if step in ("ai", "hear"):
            self._view_ways(out, which, way, f)
        elif f.trouble and step in ("see", "show") and not self.asked and not self.failed:
            out["trouble"] = f.trouble                          # it is connected, but there is no credit yet, or the like
        if which == "voice_wait":
            text = self._say("fetching_ears") if f.ears == "fetching" else self._say(f"no_ears_{f.ears_why}" if f"no_ears_{f.ears_why}" in WORDS else "no_ears")
            out["progress"] = {"text": text, "share": f.share if f.ears == "fetching" else None}
        if step == "ready":
            out["keys"] = list(f.hotkey)
            out["on"] = [{"text": self._say(f"has_{name}" if ok or name == "voice_soon" else f"has_no_{name}"), "ok": ok} for name, ok in self._has(f)]
        if step == "report":
            out |= {"report": f.report, "copy": self._say("copy")} if f.report else {"progress": {"text": self._say("collecting"), "share": -1}, "main": None}
        return out

    def _view_ways(self, out: dict[str, Any], which: str, way: Way | None, f: Facts) -> None:
        """What the pages of the AI and those of the speech recognition have in common: whom to choose, a key, an address."""
        out["way"] = way.id if way else ""
        if f.trouble and which not in ("ai_wait", "hear_wait") and not (out["step"] == "hear" and way and not self._blamed(way, f)):
            out["trouble"] = f.trouble
        if which in ("ai", "hear"):
            out["ways"] = [{"id": w.id, "name": self._t(w.name, {}), "sub": self._t((w.once or WORDS["connected"].title) if w.id in f.connected else w.sub, {}),
                            "best": w.best, "more": w.more} for w in self.ways]
            out["more"] = self._say("more_ways")
        elif which == "ai_consent":
            out["lines"] = [f.consent]
        elif which == "ai_key" and way:
            note = self._t(way.note, {}) if way.note else ""
            out |= {"lines": [note if way.agree else self._t(way.sub, {})], "steps": [self._t(x, {}) for x in way.steps], "note": "" if way.agree else note,
                    "field": self._say("paste"), "send": self._say("agree" if way.agree else "connect")}        # what they agree to stands first, never below the edge
            if out["step"] == "hear" and f.again and way.id in f.connected:
                out["main"] = {"do": "again", "text": self._say("connect")}
            if out["step"] == "hear" and f.choices:             # the model that we have asked for is not to be had: the steps are done, another one is wanted
                out |= {"steps": [], "note": "", "choices": self._models(f), "choose": self._say("choose_model")}
        elif which in ("ai_other", "hear_other") and way:
            out |= {"fields": [{"id": id, "text": self._t(name, {}), "hidden": id == "key", "need": id == "address", "wanted": id == "key" and f.wants_key,
                                "value": f.other.get(id, "")} for id, name in way.fields],
                    "send": self._say("connect"), "choices": self._models(f), "choose": self._say("choose_model")}
            if which == "hear_other":
                out["recipe"] = self._say("recipe")
            if which == "hear_other" and f.choices:
                out["note"] = ""                                # they have read it, and the list needs the room
            elif which == "hear_other" and f.offers:
                out |= {"offers": self._running(f), "offered": self._say("running_here")}
        elif which == "ai_local" and f.offers:                  # it is on this computer already: one click instead of gigabytes
            out["choices"] = self._running(f)
            out["main"]["text"] = self._say("own_model")
        elif which == "ai_wait":
            out["progress"] = {"text": f.ai_says or self._say("fetching_ai", ai=f.ai_name or self._say("some_ai")), "share": f.fetching}
            if f.fetching is None or f.fetching < 0:            # a browser is open for it: nothing else to do meanwhile
                out["main"] = None
            if f.address:
                out["browser"] = {"address": f.address, "open": self._say("no_browser"), "how": self._say("no_browser_how"), "paste": self._say("paste_address"),
                                  "over": self._say("start_over"), "copy": self._say("copy")}
            if f.trouble:
                out["trouble"] = f.trouble
        elif which == "hear_wait":
            out["progress"] = {"text": f.ai_says or self._say("trying_ears"), "share": f.fetching}

    @staticmethod
    def _models(f: Facts) -> list[dict[str, str]]:
        return [{"id": m, "text": m} for m in f.choices]

    def _running(self, f: Facts) -> list[dict[str, str]]:
        """What runs on this computer already and could be used."""
        return [{"id": json.dumps({"address": address, "model": model}), "text": self._say("running", model=model, program=program)}
                for address, program, model in f.offers]

    def _follow(self, f: Facts) -> None:
        """How it goes with the one that they want to try. When all is well its page is over: what goes wrong hours later opens none."""
        if f.fetching is not None or f.choices or f.trouble and f.trouble not in self.before:
            self.begun = bool(self.candidate)
        elif not self.begun:
            self.before &= {f.trouble}                          # what is told no longer would be news
        elif not f.trouble:
            self.way, self.candidate, self.begun = "", "", False

    def _blamed(self, w: Way, f: Facts) -> bool:
        """Is the trouble about this one? It is about the one that they have just tried, or else about the one in use."""
        return w.id == (self.candidate if self.begun else f.hearing.get("way"))

    def _hearer(self, f: Facts) -> str:
        """Who gets the sound of what they say. "" as long as it stays on this computer."""
        chosen = f.hearing.get("way") or OWN
        if chosen == OWN:
            return ""
        address = str(f.hearing.get("of", {}).get(chosen, {}).get("address") or "")
        return next((w.who for w in HEARERS if w.id == chosen), "") or urlsplit(address).hostname or self._say("some_service")

    def _which(self, step: str, f: Facts) -> str:
        """The page that fits: some steps look different from system to system, and from version to version."""
        if step == "control":
            if f.control == "some":
                return "control_some"
            return "control_273" if f.version >= (27, 3) else "control_switch"
        if step == "see" and f.screen == "asking":
            return "see_again"
        if step in ("ai", "hear"):
            way = self._way(f)
            if step == "hear" and f.ears != "here":
                return "hear_first"
            if f.fetching is not None:
                return f"{step}_wait"
            if way:
                return "ai_key" if way.page else f"{step}_other" if way.fields else "ai_local"
            return "ai_consent" if step == "ai" and f.consent and not self.elsewhere else step
        if step == "voice":
            if f.ears != "here":
                return "voice_fetch" if f.ears == "off" else "voice_wait"
            return {"no": f"voice_off_{MAC if f.system == MAC else 'other'}", "yes": "voice_try"}.get(f.mic, f"voice_{MAC if f.system == MAC else 'other'}")
        return step

    def _way(self, f: Facts) -> Way | None:
        """The one whose page is open: they have opened it, or it was tried with one click and wants something more."""
        wants_more = self.begun and bool(f.trouble or f.choices)
        return next((w for w in self.ways if w.id == (self.way or wants_more and self.candidate) and w.own_page), None)

    def _has(self, f: Facts) -> list[tuple[str, bool]]:
        out = [("ai", f.ai)]
        if f.system == MAC:
            out += [("screen", f.screen == "yes"), ("control", f.control == "all")]
        if f.mic == "missing":
            return out
        return out + [("voice_soon", False) if f.ears == "fetching" else ("voice", f.mic == "yes" and f.ears == "here")]

    def _t(self, pair: tuple[str, str], args: dict[str, str]) -> str:
        return pair[0 if self.language == "th" else 1].format(**args)

    def _say(self, key: str, **args: str) -> str:
        return self._t(WORDS[key].title, args)

    def _button(self, b: tuple[str, tuple[str, str]] | None, args: dict[str, str]) -> dict[str, str] | None:
        return {"do": b[0], "text": self._t(b[1], args)} if b else None

    # ---------------------------------------------------------------- what the person does

    def press(self, do: str, f: Facts, value: str = "", only: str = "") -> list[tuple[str, str]]:
        """The orders that follow, for welcome.py: (what, with what). What is not known here is no order at all. The order "connect" may carry the
        person's key: it goes to where keys are kept, and never into a log."""
        step = only or self.now(f)
        if do == "language" and value in ("th", "en"):
            self.language = value
            return [("language", value)]
        if do in ("privacy", "recipe"):
            return [("page", PRIVACY if do == "privacy" else RECIPE)]
        if do in ("start", "start_later") and step == "hello":
            self.agreed = AGREED
            return [("fetch", "ears" if do == "start" else "eyes")]         # only now anything is fetched
        if step == "voice" and (orders := self._press_voice(do, f)) is not None:
            return orders
        if do == "skip" and step in self.plan(f) and step not in ("hello", "ready"):
            self._leave(step)
            self.way, self.elsewhere = "", False
            return []
        if do == "tried" and step == "try":
            self._leave("try")
            return []
        if step in ("ai", "hear") and (orders := self._press_ways(step, do, value, f)) is not None:
            if step == "hear" and orders and orders[0][0] in ("connect", "choose", "cancel"):
                what, of = orders[0]
                if what == "connect":
                    self.way = of = json.loads(of)["way"]       # its page is open, also if nobody has opened it
                self.candidate, self.begun = of, False
                self.before.add(f.trouble)
            return orders
        if do == "allow" and step in ("see", "control"):
            return [("ask", "screen" if step == "see" else "control")]
        if do == "ask" and step in ("show", "do") and not self.asked:
            self.asked, self.failed = step, ""
            return [("submit", self.view(f, only)["request"])]
        if do == "finish" and step == "ready":
            self.done = True
            return [("finish", "")]
        if do == "send" and step == "report" and f.report:
            return [("report", "")]
        if do == "quit" and step == "move":
            return [("quit", "")]
        return []

    def _press_voice(self, do: str, f: Facts) -> list[tuple[str, str]] | None:
        if do == "allow" and f.ears == "here":
            return [("speak", "yes"), ("ask", "mic")]
        if do == "settings":
            return [("settings", "mic")]
        if do == "fetch":
            return [("fetch", "ears")]
        if do == "later":                                       # it is still on its way: the first time the bar opens with it we listen
            self._leave("voice")
            return [("speak", "yes")]
        if do == "skip" and f.mic != "yes":
            self._leave("voice")
            return [("speak", "no")]
        return None

    def _press_ways(self, step: str, do: str, value: str, f: Facts) -> list[tuple[str, str]] | None:
        way = self._way(f)
        if step == "hear" and do not in ("way", "go", "again", "page", "key", "model", "back", "cancel"):
            return None                                         # nobody agrees to anything there, and no browser signs them in
        if do == "way" and (new := next((w for w in self.ways if w.id == value), None)):
            if step == "hear":
                return self._press_hearer(new, f)
            if new.id in f.connected and not f.trouble:         # with trouble they want to put it right
                return [("choose", new.id)]
            self.way = new.id if new.own_page else ""
            return [("cancel", "")] if new.own_page else [("connect", json.dumps({"way": new.id}))]         # what went wrong with another one is over
        if do == "again" and way and way.id in f.connected:
            return [("choose", way.id)]
        if do == "agree":
            return [("agree", "")]
        if do == "elsewhere":
            self.elsewhere = True
            return []
        if do == "go" and way and (way.asks or step == "hear" and self._offered(value, f)):
            return [("connect", json.dumps({"way": way.id, **self._offered(value, f)}))]
        if do == "page" and way and way.page:
            return [("page", way.page)]
        if do == "key" and way and way.fields:
            together = self._together(value, *(id for id, _ in way.fields))
            return [("connect", json.dumps({"way": way.id, **together}))] if together.get("address") else []
        if do == "model" and way and way.page:                  # with the key that stands in the field: it was not kept
            together = self._together(value, "key", "model")
            return [("connect", json.dumps({"way": way.id, **together}))] if together.get("model") in f.choices else []
        if do == "key" and way and way.page and value.strip():
            return [("agree", way.id)] * way.agree + [("connect", json.dumps({"way": way.id, "key": value.strip()}))]
        if do == "paste" and value.strip():
            return [("paste", value.strip())]
        if do == "over" and f.address:
            return [("over", "")]
        if do in ("back", "cancel"):                            # the attempt is forgotten, and what there was to say about it
            self.way = "" if do == "back" else self.way
            return [("cancel", "")]
        return None

    def _press_hearer(self, new: Way, f: Facts) -> list[tuple[str, str]]:
        """Ours, or one whose key we have, is one click away. So is another try with the one in use when it has trouble: they have switched that computer on, or
        paid. Without trouble its page opens, where its key or its address can be changed."""
        if new.id == OWN or new.id in f.connected and (f.trouble or new.id != f.hearing.get("way")):
            self.way = ""
            return [("choose", new.id)]
        self.way = new.id
        return [("cancel", "")]

    @staticmethod
    def _offered(value: str, f: Facts) -> dict[str, str]:
        """One of the models that run already, {} for none of them."""
        return next(({"address": a, "model": m} for a, _, m in f.offers if value == json.dumps({"address": a, "model": m})), {})

    @staticmethod
    def _together(value: str, *names: str) -> dict[str, str]:
        """What was typed into several fields, as JSON: only the fields that we know."""
        try:
            given = json.loads(value)
        except ValueError:
            return {}
        return {id: str(given.get(id, "")).strip() for id in names} if isinstance(given, dict) else {}

    def tried(self, text: str, f: Facts) -> dict[str, str] | None:
        """What they have typed or said on the page with the list: how it has to move, None when this is no plain command for that."""
        from .quick import match
        if self.now(f) != "try" or not (q := match(text)) or q.actions[0].verb != "scroll":
            return None
        return {"direction": q.actions[0].direction, "next": self._say("next")}

    def ended(self, result: str, why: str = "") -> None:
        """A practice request has ended: done | fail | stopped. Whoever has stopped it knows by now how to do that."""
        if self.asked and result in ("done", "stopped"):
            self._leave(self.asked)
        self.failed = " ".join(filter(None, [self._say("not_worked"), why and f"({why})"])) if result == "fail" else ""
        self.asked = ""

    def heard(self) -> None:
        """They have said something, and it was understood."""
        self._leave("voice")

    def _leave(self, step: str) -> None:
        if step not in self.past:
            self.past.append(step)

    def again(self) -> None:
        """"Show the start again", from the menu. What works already is passed over by itself."""
        self.past, self.done, self.way, self.elsewhere, self.asked, self.failed = [], False, "", False, "", ""

    def back_to(self, step: str) -> None:
        """They have put this step off, and now something needs it."""
        self.past = [s for s in self.past if s != step]

    def put_right(self, way: str) -> None:
        """The AI in use needs a new key: its own page opens, and not the list of all."""
        self.way = way if any(w.id == way and w.own_page for w in self.ways) else self.way

    # ---------------------------------------------------------------- the settings file

    def kept(self) -> dict[str, Any]:
        return {"agreed": self.agreed, "past": list(self.past), "done": self.done}

    @classmethod
    def from_kept(cls, v: Any, language: str, ways: tuple[Way, ...] = ()) -> First:
        """Whatever stands in the file: a wrong value only means that the start is shown again."""
        if not isinstance(v, dict):
            return cls(language, ways=ways)
        agreed, past = v.get("agreed"), v.get("past")
        return cls(language, agreed if isinstance(agreed, int) and not isinstance(agreed, bool) else 0,
                   [s for s in past if isinstance(s, str)] if isinstance(past, list) else [], v.get("done") is True, ways)


def pane(version: tuple[int, int], language: str) -> str:
    """What macOS calls the permission to click and type. It has had three names since macOS 26."""
    return WORDS["pane_273" if version >= (27, 3) else "pane_27" if version >= (27, 0) else "pane_26"].title[0 if language == "th" else 1]
