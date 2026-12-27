"""Leads a new person through the first start: connects the decisions of first_run.py with the window, the system and the session. Later it shows a single
page of it when a request needs something that only the person can give: an AI, or a permission of the system.

Everything comes as a function from the app, so that this can be tried without any of it. A key that is typed into the page passes through here once, on
its way to `Hooks.connect`. It is neither kept nor logged.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .first_run import Facts, First

log = logging.getLogger("khubin")
LOOK = 2.0                              # seconds between two looks at what the person has allowed meanwhile
TO_LOOK_AT = {"show": 6.0, "do": 2.0}   # seconds that the result of a practice request can be seen before our window covers it again
NOT_TWICE = 60                          # seconds in which the same page does not come again for a request that has gone on after it
STILL_WANTED = 600                      # seconds: a request that waited for longer does not go on by itself


class Rights:
    """What the system allows, as our own helpers know it (docs/PLATFORMS.md): the driver about screen and control, the ears about the microphone.

    driver: await call("allowed") -> {screen: bool, control: bool, why: {screen: "asking", control: "some"}}, where `why` is only there
            when the plain no does not tell the whole story. call("allow", what=): the system asks, or opens the page of its settings.
    mic:    -> "yes", "no", "unasked" or "missing", without opening it."""

    def __init__(self, driver: Callable[..., Awaitable[dict]], mic: Callable[[], str]):
        self._driver, self._mic = driver, mic
        self._asking: set[asyncio.Task] = set()

    async def now(self) -> dict[str, Any]:
        """The Facts that only the system knows. Asked every 2 seconds while the window is open."""
        told = await self._driver("allowed")
        why = told.get("why") or {}
        return {"screen": "yes" if told.get("screen", True) else why.get("screen", "no"), "control": "all" if told.get("control", True) else why.get("control", "none"),
                "mic": self._mic()}

    def ask(self, what: str) -> None:
        """Let the system ask the person: "screen" or "control"."""
        async def tell() -> None:
            try:
                await self._driver("allow", what=what)
            except Exception as e:                      # the page stays, and the person can press again
                log.warning("first start: the driver could not ask for %s (%s)", what, type(e).__name__)
        task = asyncio.create_task(tell())
        self._asking.add(task)
        task.add_done_callback(self._asking.discard)


@dataclass
class Hooks:
    """What the app has to offer."""
    tell: Callable[[str, dict], None]                   # an event for the ui: welcome, scroll, welcome_window {open, aside}
    save: Callable[[dict], None]                        # settings.set("first", ...)
    language: Callable[[str], None]                     # settings.set("language", ...), and tell everybody
    app_facts: Callable[[], dict[str, Any]]             # the Facts that we know ourselves: of the AI, of the speech recognition, hotkey, report
    ai: Callable[[dict], None]                          # to AI.do: {do: connect | agree | choose | paste | cancel, way, ...}
    browse: Callable[[str], None]                       # open a page in the browser
    fetch: Callable[[str], None]                        # "ears": the speech recognition and what else is missing; "eyes": without the speech recognition
    submit: Callable[[str], None]                       # a request, as if typed into the bar
    listen: Callable[[], None]                          # switch the microphone on
    speak: Callable[[bool], None]                       # whether to listen whenever the bar opens
    mic_settings: Callable[[], None]                    # the page of the system on which it is allowed
    granted: Callable[[str], None]                      # "screen" or "control" is allowed now: the driver has to be started anew to notice
    goes_on: Callable[[], None]                         # what a request needed is there now
    bar: Callable[[bool], None]                         # show the bar; True: ready to write
    report: Callable[[], None]                          # open the form for a problem, with the report in it
    quit: Callable[[], None]


class Welcome:
    def __init__(self, first: First, rights: Rights, hooks: Hooks, facts: Facts):
        self.first, self._rights, self._do, self.facts = first, rights, hooks, facts
        self.shown = False
        self.only = ""                                  # one page alone, because a request needs it or they asked for it
        self._since = 0.0
        self._told: dict | None = None
        self._looking: asyncio.Task | None = None
        self._coming_back: asyncio.TimerHandle | None = None
        self._gone_on = ("", 0.0)                       # the page that has just let a request go on, and when
        self._wants_mic = False                         # they have pressed our button for it

    # ---------------------------------------------------------------- opening and closing

    async def start(self) -> None:
        """When the person has started Khubin. Opens the window only for somebody who has not finished yet."""
        await self.look()
        if self.first.now(self.facts):
            self.open()

    def open(self, only: str = "") -> None:
        self.only, self.shown, self._told, self._since = only, True, None, time.monotonic()
        self._do.tell("welcome_window", {"open": True, "aside": False})
        self._tell()
        if not self._looking or self._looking.done():
            self._looking = asyncio.create_task(self._keep_looking())

    def once_more(self) -> None:
        """"Show the start again". Whoever has not finished it goes on where they were."""
        if self.first.done:
            self.first.again()
        self.open()

    def close(self) -> None:
        """Also when the person closes the window: the next start goes on at the same place. A sign-in in the browser, or a download, goes on too."""
        self.shown, self.only = False, ""
        self.first.way, self.first.elsewhere = "", False
        if self._coming_back:
            self._coming_back.cancel()
        self._do.tell("welcome_window", {"open": False, "aside": False})
        self._do.save(self.first.kept())

    def stop(self) -> None:
        if self._looking:
            self._looking.cancel()

    def lacks(self, step: str) -> bool:
        """A request has come to nothing because only the person can give what is missing: "ai", "see" or "control". Then its page opens. False when
        it has just been there and found nothing missing: macOS may allow something and refuse it all the same, while it asks its second question."""
        self.facts = dataclasses.replace(self.facts, **self._do.app_facts())        # the page has to say why it opens: this request has only just found out
        if step != "ai" and self._gone_on[0] == step and time.monotonic() - self._gone_on[1] < NOT_TWICE and not self.first.missing(step, self.facts):
            return False
        if step == "ai":
            self.first.put_right(self.facts.spoiled)
        if self.shown and not self.only:
            self.first.back_to(step)                    # they are on the way through the start: there it comes next
            self.open()
        else:
            self.open(step)
        return True

    # ---------------------------------------------------------------- what is true

    async def look(self) -> None:
        try:
            told = await self._rights.now()
        except Exception as e:                          # a question to the system went wrong: keep what we knew
            log.warning("first start: the system does not say what is allowed (%s)", type(e).__name__)
            told = {}
        if not self._wants_mic and told.get("mic") == "yes":
            told["mic"] = "unasked"                     # that the system allows it is no reason to switch it on
        old, self.facts = self.facts, dataclasses.replace(self.facts, **told, **self._do.app_facts())
        for what, good in (("screen", "yes"), ("control", "all")):
            # Not after macOS's second question: the driver that let it come sees the screen, and a new one could make macOS ask again.
            if getattr(old, what) not in (good, "asking") and getattr(self.facts, what) == good:
                self._do.granted(what)

    def news(self) -> None:
        """Something that we know ourselves has changed: the AI, a download. No question to the system."""
        self.facts = dataclasses.replace(self.facts, **self._do.app_facts())
        if self.shown:
            self._show()

    async def _keep_looking(self) -> None:
        pause = 0 if self.only else LOOK                # a request has just found out something, and which page fits may depend on it
        while self.shown:
            await asyncio.sleep(pause)
            pause = LOOK
            await self.look()
            if self.shown:
                self._show()

    def _show(self) -> None:
        if self.only in ("ai", "see", "control") and not self.first.missing(self.only, self.facts):
            self._gone_on = self.only, time.monotonic()
            self.close()                                # what was missing is there
            if time.monotonic() - self._since < STILL_WANTED:
                self._do.goes_on()
            return
        self._tell()

    def _tell(self) -> None:
        view = self.first.view(self.facts, self.only)
        if view != self._told:
            self._told = view
            self._do.tell("welcome", view)

    # ---------------------------------------------------------------- what the person does

    def on_page(self, p: dict[str, Any]) -> None:
        """An event "welcome" of the page: {do, value}."""
        do, value = str(p.get("do", "")), str(p.get("value", ""))
        if not self.shown:
            return
        if do == "try":
            self._try(value)
            return
        if do == "close":                               # they have closed the window
            left = not self.only and not self.first.done
            self.close()
            if left:
                self._do.bar(False)                     # or nothing at all would be left to be seen of us
            return
        for order in self.first.press(do, self.facts, value, self.only):
            self.carry_out(*order)
        if self.only and do == "skip":
            self.close()
        elif self.shown:
            self._do.save(self.first.kept())
            self._tell()

    def carry_out(self, what: str, which: str) -> None:
        """One order of First.press. Also for the page of the AI in the settings."""
        if what == "submit":
            self._do.tell("welcome_window", {"open": True, "aside": True})      # our own window would hide what they ask about
            self._do.bar(False)                                                 # there they see what goes on, and the button that stops it
            self._do.submit(which)
        elif what == "ask" and which == "mic":
            self._wants_mic = True
            self.facts = dataclasses.replace(self.facts, mic="yes")             # as far as anybody knows; the ears will tell otherwise
            self._do.listen()
        elif what == "ask":
            self._rights.ask(which)
        elif what == "speak":
            self._do.speak(which == "yes")
        elif what == "settings":
            self._do.mic_settings()
        elif what == "finish":
            self.close()
            self._do.bar(True)
        elif what == "connect":
            self._do.ai({"do": "connect", **json.loads(which)})
        elif what in ("choose", "agree"):
            self._do.ai({"do": what, "way": which})
        elif what == "paste":
            self._do.ai({"do": "paste", "address": which})
        elif what == "over":
            self._do.ai({"do": "connect", "way": "chatgpt", "other": "yes"})
        elif what == "cancel":
            self._do.ai({"do": "cancel"})
        elif what in ("report", "quit"):
            {"report": self._do.report, "quit": self._do.quit}[what]()
        else:
            {"language": self._do.language, "fetch": self._do.fetch, "page": self._do.browse}[what](which)

    def _try(self, text: str) -> bool:
        if move := self.first.tried(text, self.facts):
            self._do.tell("scroll", move)
        return bool(move)

    # ---------------------------------------------------------------- what happens elsewhere

    @property
    def listens(self) -> bool:
        """The page is open on which they try whether we hear them, and whatever they say is for it."""
        return self.shown and not self.only and self.first.now(self.facts) == "voice"

    def heard(self, text: str) -> bool:
        """A finished sentence from the microphone. True: it was meant for the window, and nobody else has to act on it."""
        if not self.shown or self.only or not text.strip():
            return False
        if self.listens:
            self.first.heard()
            self._do.save(self.first.kept())
            self._tell()
            return True
        return self._try(text)

    def ended(self, result: str, why: str = "") -> None:
        """A request has ended: done | fail | stopped. why: in the person's language."""
        if not (step := self.first.asked):
            return
        self.first.ended(result, why)
        if self.shown:
            self._do.save(self.first.kept())
            self._coming_back = asyncio.get_running_loop().call_later(TO_LOOK_AT[step] if result == "done" else 0, self._come_back)

    def _come_back(self) -> None:
        self._do.tell("welcome_window", {"open": True, "aside": False})
        self._tell()
