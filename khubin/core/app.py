"""Khubin itself: starts the helpers, connects them with the session, and answers the `khubin` command."""
from __future__ import annotations

import asyncio
import json
import logging
import logging.handlers
import os
import re
import sys
import time
from dataclasses import replace
from typing import Any, Coroutine

from .. import __version__, host, report, update
from ..host import AlreadyRunning
from ..wire import MAX_LINE, Child, WireError, encode
from . import brain, ways
from .ai import AI
from .brain import Brain, BrainError, Usage
from .eyes import Eyes
from .first_run import AGREED, Facts, First
from .first_words import HEARERS, WAYS
from .hearing import Hearing
from .mind import Mind
from .models import Models
from .prompt import system_prompt
from .second import USUAL
from .session import PICTURE, Session
from .settings import Settings
from .texts import tr
from .updates import Updates
from .welcome import Hooks, Rights, Welcome

log = logging.getLogger("khubin")
HUNG = 5.0                      # a helper that leaves a question open for this long will not answer the next one either
RESTARTS = 3                    # a helper may die this often in a minute before we give up on it
PULSE = 10                      # seconds between two questions whether the helpers are still alive
STUCK = 1_000_000               # bytes that wait for somebody who watches but does not read
AT_ONCE = 0.3                   # seconds that the bar waits to hear on which monitor it is wanted. It takes a few thousandths
LOCK = 3                        # seconds between two questions whether the screen is locked, while the microphone is open or waits for that


def start_log() -> None:
    """States and timings. What was asked and done is only in it while the person wants that, see App.emit."""
    folder = host.state_dir()
    folder.mkdir(parents=True, exist_ok=True, mode=host.PRIVATE)
    os.chmod(folder, 0o700)                             # the update may have made it, and the log begins a new file now and then
    h = logging.handlers.RotatingFileHandler(folder / "khubin.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    os.chmod(folder / "khubin.log", 0o600)
    log.handlers[:] = [h]
    logging.getLogger("asyncio").handlers[:] = [h]      # it reports the mistakes in tasks that nobody waits for
    if sys.stderr and sys.stderr.isatty():              # a program without a terminal may have none at all
        log.addHandler(logging.StreamHandler())
    log.setLevel(logging.INFO)
    log.propagate = False


def picture_size() -> tuple[int, int]:
    """The size of the pictures for the AI; KHUBIN_PICTURE=1920x1080 is there to compare sizes with the test bench."""
    m = re.fullmatch(r"(\d{3,4})x(\d{3,4})", os.environ.get("KHUBIN_PICTURE", ""))
    return (int(m[1]), int(m[2])) if m else PICTURE


class App:
    def __init__(self) -> None:
        self.settings = Settings()
        ways.follow(self.settings)
        self.children: dict[str, Child] = {}
        self.deaths: dict[str, list[float]] = {}
        self.given_up: set[str] = set()                 # helpers that died too often; tried again when somebody needs them
        self.starting: set[str] = set()                 # helpers that have not said hello yet
        self._one = {name: asyncio.Lock() for name in ("driver", "ui", "ears")}         # of each there is never more than one
        self.eyes = Eyes()
        self.scale = 0.0                                # screen px per css px of our own windows, once the bar has told us
        self.watchers: set[asyncio.StreamWriter] = set()
        self.usage: Usage | None = None                 # what the AI last said about its limits
        self.usage_told: dict[str, float] = {}          # limit -> until when they know that it is near
        self.remote = None
        self.remote_note: dict[str, Any] = {}
        self.visible = False
        self._opening: asyncio.Task | None = None       # the bar is about to be shown
        self._recording = False                         # a new shortcut is being chosen in the settings window
        self._awake = False                             # we have asked the desktop not to lock the screen
        self._greet = False                             # the person has just started us: show the bar as soon as there is one
        self.windows: dict[str, Any] = {}               # ids of our own windows, for the driver
        self.other_windows: list[int] = []              # and of further ones that some systems need
        self._writing = False                           # the bar has the keyboard, as far as it says so
        self.mics: list[dict] = []
        self.ears_ready = False
        self.ears_error = ""
        self.mic_denied = False                         # the system does not let us use the microphone
        self.mic_source, self.mic_device = "mic", ""    # or "remote": the microphone of a paired device, and its name
        self._switching = asyncio.Lock()
        self._one_question = asyncio.Lock()             # about the locked screen: an older answer must not come after a newer one
        self.ready = asyncio.Event()                    # every part has answered once, or has failed to
        self.quitting = asyncio.Event()
        self._chores: set[asyncio.Task] = set()
        self.server: Any = None                         # the channel for the `khubin` command, see host.serve
        self.driver = Proxy(self, "driver")
        self.ui = Proxy(self, "ui")
        self.ears = Proxy(self, "ears")
        self.picture = picture_size()
        self.updates = Updates(self)
        self.mind = self._new_mind()
        self.models = Models(self.later, self._on_models, lambda kind: self.later(self._model_is_here(kind)))
        self.ai = AI(self.settings, self._tell_ai, self.change, self.later)
        self.choosing = First(self.settings["language"], AGREED, ways=WAYS)         # the page of the AI in the settings
        self.hearing = Hearing(self.settings, self._tell_hearing, self.change, self.later, lambda text: self.ui.cast("say", text=text))
        self.choosing_hearing = First(self.settings["language"], AGREED, ways=HEARERS)     # and that of the speech recognition
        self._tuned: dict[str, Any] = {}                # how the ears were told to listen
        self.welcome = self._new_welcome()
        self._fetching_ai = False                       # a model for this computer is on its way
        self._report = ("", "")                         # what "Report a problem" would tell, and of which system
        self._watching: asyncio.Task | None = None      # the AI keeps an eye on its own way, see _watch_brain
        self.session = Session(self.driver, self.ui, self.ears, self.mind, self.settings, hearing=self.hearing, picture=self.picture, emit=self.emit,
                               log=log.warning)
        self.session.lacks, self.second = self._lacks, self.session.second

    # ================================================================ starting and ending

    async def run(self, show: bool = False) -> int:
        self._greet = show
        if show and not self.settings.path.exists():    # the very first time: the language of this computer
            self.change("language", host.language())
        start_log()
        log.info("khubin %s starting on %s", __version__, host.NAME)
        if self.settings.problem:
            log.warning("settings: %s", self.settings.problem)
        try:
            log.info("the AI is reached through %s", brain.load().__module__)       # before any helper starts: it may change our environment
        except BrainError as e:
            log.warning("there is no AI: %s", e)
        try:
            await self._listen()
        except AlreadyRunning:
            print(self.tr("already_running"), file=sys.stderr)
            return 1
        host.on_end(asyncio.get_running_loop(), self.quitting.set)
        quitting = asyncio.create_task(self.quitting.wait())
        try:
            starting = asyncio.gather(self._start("driver"), self._start("ui"), self._start("ears"), self._start_eyes())
            if host.check_in(asyncio.get_running_loop(), self.arrive, self.quitting.set):
                self._greet = False
            await asyncio.wait({starting, quitting}, return_when=asyncio.FIRST_COMPLETED)
            if not starting.done():                     # one of them does not come up, and nobody waits for it any more
                starting.cancel()
                return 0
            starting.result()
            self.ready.set()
            if not self.children["driver"].alive:
                print(self.tr("no_start"), file=sys.stderr)
                await asyncio.to_thread(host.notify, self.tr("no_start"))
                return 2
            self.later(self._tick())                    # no _warm: that comes with the bar. Until then nobody needs an AI, and to wake one costs something
            self._watching = self.later(self._watch_brain())
            if self.settings["remote"]["on"]:
                self.later(self.remote_switch(True))
            if self.settings.older:
                self.later(self._take_over())
            if self.welcome.first.agreed >= AGREED:
                self.models.fetch(ears=self.settings["fetch_speech"])
            self.later(self.updates.watch())
            await quitting
        finally:
            self.welcome.stop()
            for job in (quitting, *self._chores):
                job.cancel()
            await self._end()
        return 0

    async def _take_over(self) -> None:
        """An older Khubin knew only Claude. Whoever had connected it finds it connected."""
        if await asyncio.to_thread(ways.ways()["claude"].connected, {}) and not self.settings["ai"]["way"]:
            self.change("ai", {**self.settings["ai"], "way": "claude"})

    async def _end(self) -> None:
        log.info("leaving")
        self.session.stop()
        if self.remote:
            await self.remote.stop()
        if self.server:
            self.server.close()
        await asyncio.gather(self.mind.close(), self.eyes.close(), self.hearing.close(), *(c.stop() for c in self.children.values()), return_exceptions=True)
        await ways.close()                              # after the conversations

    async def _tick(self) -> None:
        felt = asked = time.monotonic()
        while True:
            await asyncio.sleep(1)
            self.session.tick()
            if time.monotonic() - asked >= LOCK and (self._listens_here or self.session.mic_waits):
                asked = time.monotonic()
                self.later(self._ask_about_lock())
            at_work = self.session.at_work or bool(self.remote and self.remote.connected)
            if at_work != self._awake:
                self._awake = at_work
                self.driver.cast("awake", on=at_work)
            if time.monotonic() - felt >= PULSE:
                felt = time.monotonic()
                for helper in (self.driver, self.ui, self.ears):
                    self.later(self._feel_pulse(helper))

    async def _feel_pulse(self, helper: Proxy) -> None:
        """Of the bar and the ears nothing else is ever asked. One that hangs is ended by Proxy, and started again."""
        if helper.name in self.given_up:
            return
        try:
            await helper.call("alive", timeout=HUNG)
        except WireError:                               # they do not know this question, and say so at once
            pass

    async def _watch_brain(self) -> None:
        """Some ways to the AI end by themselves, like a sign-in. A brain that has such a way keeps an eye on it."""
        try:
            watch = getattr(brain.load(), "watch", None)
        except BrainError:
            return                                      # _warm says so
        if watch:
            await watch(self.session.report, lambda both: self.ui.cast("say", text=both[0 if self.settings["language"] == "th" else 1]))

    def _new_mind(self) -> Mind:
        return Mind(self._new_brain, on_slow=lambda: self.session.slow(), on_log=log.info)

    def _new_brain(self) -> Brain:
        make = brain.load()
        return make(system_prompt(self.picture, self.settings["instructions"]), brain.chosen(make, self.settings["model"]), on_usage=self._on_usage)

    def later(self, work: Coroutine[Any, Any, None]) -> asyncio.Task:
        """Do something in the background. asyncio itself would not keep hold of it."""
        t = asyncio.create_task(work)
        self._chores.add(t)
        t.add_done_callback(self._chores.discard)
        return t

    # ---------------------------------------------------------------- helpers

    def helper_command(self, name: str) -> list[str]:
        return [host.python(), "-m", f"khubin.{name}"]

    async def _start(self, name: str, old: Child | None = None) -> None:
        """old: the one that has to go first. Any other that lives is good enough: a permission, a crash and somebody who needs it may come together."""
        async with self._one[name]:
            now = self.children.get(name)
            if self.quitting.is_set() or now and now.alive and now is not old:          # when it died just before the end, nobody needs another one
                self.starting.discard(name)
                return
            self.starting.add(name)
            if now:
                await now.stop()
            c = Child(name, self.helper_command(name), on_event=getattr(self, f"_on_{name}"),
                      on_exit=lambda code: self._died(name, code), on_log=lambda t: log.info("[%s] %s", name, t))
            self.children[name] = c
            try:
                await c.start()
                r = await c.call("hello", timeout=25)
            except (WireError, OSError) as e:
                log.error("%s did not start: %s", name, e)
                c.kill()
                if name == "ears":
                    self._ears_state(False, "engine")
                return
            finally:
                self.starting.discard(name)
        log.info("%s is ready", name)
        if name == "driver":
            self.session.scale = self.scale or r.get("scale", 1)
            self._awake = False                         # a new driver has not asked for anything yet
            self.session.driver_is_new()
            await self._grab_hotkey()
            if (ui := self.children.get("ui")) and ui.alive:
                self._tell_driver_about_windows()
                if self._writing:
                    self.driver.cast("keyboard", on=True)
            await self._find_screen()
        elif name == "ears":
            self.second.flush()
            self._tuned = {}
            self._tune()
            self.mics, self.mic_denied = r.get("mics") or [], bool(r.get("denied"))
            # While the model still loads they can listen already, and keep the sound until then.
            self._ears_state(not r.get("error"), r.get("error") or self._without_mics(r))
            if self.session.mic_on:                     # they came back after a crash: the new ones have to be told to listen
                self.session.mic(True, source=self.mic_source, device=self.mic_device)
            elif self.visible:
                self._listen_if_wanted()

    def _died(self, name: str, code: int | None) -> None:
        if self.quitting.is_set():
            return
        if name != "ears" and host.desktop_is_gone():
            log.info("%s ended with the desktop", name)
            self.quitting.set()
            return
        if name == "ears":
            self.second.flush()
        if name == "ui":                                # nobody else would say that these are over
            self._recording = False
            if self._writing:
                self._writing = False
                self.driver.cast("keyboard", on=False)
        now = time.monotonic()
        seen = [t for t in self.deaths.get(name, []) if now - t < 60] + [now]
        self.deaths[name] = seen
        log.error("%s ended with %s (%d times in the last minute)", name, code, len(seen))
        if len(seen) > RESTARTS:
            self.given_up.add(name)
            if name == "driver":
                self.session.report("driver_dead", f"ended {len(seen)} times")
            elif name == "ui":
                self.hide()                             # the next press of the shortcut opens it, and until then nobody listens
                self.later(asyncio.to_thread(host.notify, self.tr("no_bar")))
            elif name == "ears":
                if self.session.mic_on:
                    self.session.mic(False, broken=True)
                    self.ui.cast("say", text=self.tr("ears_dead"))
                self._ears_state(False, "engine")
            return
        asyncio.get_running_loop().call_later(0.3 * len(seen), lambda: self.later(self._start(name)))

    async def restart(self, name: str) -> None:
        """There is something new that it only notices when it starts: a permission, a model."""
        self.starting.add(name)                         # whoever asks it something now waits for the new one
        self.given_up.discard(name)
        self.deaths.pop(name, None)
        await self._start(name, self.children.get(name))

    async def revive(self, name: str) -> None:
        """Somebody needs the helper that we have given up on, so it gets another chance."""
        self.given_up.discard(name)
        self.deaths.pop(name, None)
        await self._start(name)

    async def _start_eyes(self) -> None:
        if await self.eyes.start():
            self.session.eyes = self.eyes
        else:
            log.warning("the button reader is not installed; relying on accessibility and the AI's own words")

    async def _grab_hotkey(self) -> None:
        """Another program may have the shortcut that everybody starts with. Then it is the second one of this system, for good: a shortcut that
        changes from day to day is none. Whoever has chosen one themselves is only told."""
        wanted, second = self.settings["hotkey"], host.DEFAULTS.get("second_hotkey", "")
        problem = await self._grab(wanted)
        if problem == "taken" and second and wanted == host.DEFAULTS["hotkey"]:
            await asyncio.sleep(1)                      # a driver that has just died may still hold it
            problem = await self._grab(wanted)
            if problem == "taken" and self.settings["hotkey"] == wanted and not (problem := await self._grab(second)):
                self.settings.set("hotkey", second)
                self._tell_settings()
        if problem:
            self.ui.cast("say", text=self.tr("hotkey_taken"))

    async def _grab(self, keys: str) -> str:
        """"" or what is wrong with this shortcut."""
        try:
            await self.driver.call("hotkey", open=keys)
            return ""
        except WireError as e:
            log.warning("shortcut %s: %s", keys, e.code)
            return e.code

    def tr(self, key: str, *args) -> str:
        return tr(self.settings["language"], key, *args)

    # ================================================================ events from the helpers

    def _on_driver(self, event: str, p: dict, data: bytes | None) -> None:
        s = self.session
        if event == "takeover":
            s.takeover(p.get("kind", "move"))
        elif event == "person":
            s.hand(p.get("kind", "move"))
        elif event == "esc2":
            s.stop()
        elif event == "hotkey":
            self._hotkey()
        elif event == "person_click":
            s.person_click(p["x"], p["y"])
        elif event == "changed":
            s.screen_changed(p.get("share", 0))
        elif event == "aside":                          # a click will go to what lies below our bar, and here only the bar itself can let it through
            if not self.ui.cast("aside", n=p["n"], on=p["on"]):
                self.driver.cast("aside_done", n=p["n"])        # there is no bar
        elif event == "frame":
            if self.remote and data:
                self.remote.frame(data, tuple(p["size"]))
        elif event == "trouble":
            log.warning("driver: %s %s", p.get("code"), p.get("msg"))

    def _hotkey(self) -> None:
        """Our shortcut was pressed. The driver hears it, or the ui: one of them, see docs/PLATFORMS.md."""
        if not self._recording:
            self.toggle()

    def _on_ears(self, event: str, p: dict, data: bytes | None) -> None:
        here = self.mic_source == "mic"                 # who speaks into a phone does not see the window of the start
        if event == "final" and here and self.welcome.heard(p.get("text", "")):
            self.ui.cast("transcript", text=p.get("text", ""), final=True)
            self.second.hear("final")                   # for the session that sentence is over too, and there was nothing in it
        elif event == "level":
            self.ui.cast("level", v=p.get("v", 0))
        elif event == "speech_start":
            self.hearing.wake()                         # the microphone may have been open for hours, and the laptop have been carried elsewhere
            self.second.hear("start")
        elif event in ("partial", "pause", "final"):
            if event == "pause" and here and self.welcome.listens:           # those words are for the window: nothing may begin with them
                event = "partial"
            if self.session.mic_waits:                  # the end of what was being said when the screen was locked: no service gets that any more
                data = None
            self.second.hear(event, data, text=p.get("text", ""), cut=bool(p.get("cut")), n=p.get("n", 0))
        elif event == "trouble":
            log.warning("ears: %s %s", p.get("code"), p.get("msg"))
            self.mic_denied = p.get("code") == "mic_denied"
            self.second.flush()
            self.session.mic(False, broken=True)        # first: with the state of the ears everybody hears that nobody listens
            self._ears_state(p.get("code") != "engine", p.get("code", "engine"))
            self.ui.cast("say", text=self.tr(p["code"] if p.get("code") in ("no_mic", "mic_lost", "mic_denied") else "ears_dead"), until="mic")
        elif event == "mic" and p.get("missing"):
            self.ui.cast("say", text=self.tr("mic_other", p.get("name", "")))
        elif event == "ready":
            self._ears_state(True, "" if self.mics else "no_mic")
            if self.visible:
                self._listen_if_wanted()

    def _tune(self) -> None:
        """How the ears listen, and whether the sound is wanted too: only a service needs that. A later end of a sentence is waited for in second.py."""
        s = self.settings
        tune = {"end_ms": round(1000 * min(s["sentence_end_s"], USUAL)), "sense": s["sensitivity"], "sound": self.hearing.elsewhere}
        if tune != self._tuned and self.ears.cast("tune", **tune):
            self._tuned = tune

    def _without_mics(self, hello: dict) -> str:
        """What is wrong, as far as the ears can tell from their list: nothing, or there is none, or the system does not let us use them."""
        return "" if self.mics else "mic_denied" if hello.get("denied") else "no_mic"

    def _ears_state(self, ready: bool, error: str) -> None:
        self.ears_ready, self.ears_error = ready, error
        self.session.mic_here = ready and bool(self.mics)
        self.session.tell_mic()
        self.welcome.news()

    def _on_ui(self, event: str, p: dict, data: bytes | None) -> None:
        s = self.session
        if event == "ready":
            self.windows, self._recording = {n: p[n] for n in ("bar", "overlay", "settings", "start") if n in p}, False
            self.other_windows = p.get("others") or []
            self._scaled(p.get("scale", 0))
            self._tell_ui_everything()
            if self._greet:
                self._greet = False
                self.arrive(host.our_age())
        elif event == "hotkey":                         # on a Mac only a program with windows can have one
            self._hotkey()
        elif event == "aside_done":
            self.driver.cast("aside_done", n=p.get("n"))
        elif event == "keyboard":                       # not every system lets the driver see that the person writes into our bar
            self._writing = bool(p.get("on"))
            self.driver.cast("keyboard", on=self._writing)
        elif event == "scale":
            self._scaled(p.get("scale", 0))
        elif event == "submit":
            s.submit(p.get("text", ""))
        elif event == "stop":
            s.stop()
        elif event == "resume":
            self.resume()
        elif event == "mic":
            self.listen_here(bool(p.get("on")))
        elif event == "answer":
            s.answer(p.get("id", ""), bool(p.get("yes")), bool(p.get("all")))
        elif event == "reply":
            s.reply(p.get("id", ""), p.get("text", ""))
        elif event == "drafting":
            s.drafting(bool(p.get("on")))
        elif event == "open":
            self.visible = True
        elif event == "wanted":                         # from our icon: more than the bar belongs to that, see show()
            self.show()
        elif event == "close":
            self.hide()
        elif event == "set":
            self.change(p.get("key", ""), p.get("value"))
        elif event == "recording":
            self._recording = bool(p.get("on"))
        elif event == "open_settings":
            self._tell_settings(open=True)
            self.ai.do({"do": "look"})
            self.hearing.do({"do": "look"})
            self.later(self._count_mics())
        elif event == "ai":
            self._press_ai(p["press"], str(p.get("value", ""))) if "press" in p else self.ai.do(p)
        elif event == "hearing":
            self._press_hearing(p["press"], str(p.get("value", ""))) if "press" in p else self.hearing.do(p)
        elif event == "welcome":
            self.welcome.on_page(p)
        elif event == "start_again":
            self.welcome.once_more()
        elif event == "report":
            self.later(self._make_report())
        elif event == "speech":
            self.fetch_speech(bool(p.get("fetch")))
        elif event == "want_history":
            self.ui.cast("history", items=s.log[::-1])
        elif event == "remote_on":
            self.later(self.remote_switch(bool(p.get("on"))))
        elif event == "remote_code":
            self._tell_remote(new_code=True)
        elif event == "revoke" and self.remote:
            self.remote.revoke(p.get("device", ""))
        elif event == "update":
            self.updates.wish(p.get("do", ""))
        elif event == "quit":
            self.quitting.set()

    def _scaled(self, scale: float) -> None:
        """The bar's process knows the scale exactly, and at once when it changes; the driver can only guess it."""
        self.scale = scale
        self.session.scale = scale or self.session.scale
        self._tell_driver_about_windows()

    def _tell_driver_about_windows(self) -> None:
        w = self.windows
        if w:
            self.driver.cast("own", windows=[*w.values(), *self.other_windows], bar=[w.get("bar")], overlay=w.get("overlay"), scale=self.scale)

    def _tell_ui_everything(self) -> None:
        self.ui.cast("language", code=self.settings["language"])
        self.ui.cast("theme", **self.settings["theme"])
        self._tell_settings()
        self._tell_usage()
        self.updates.tell()
        self.session.refresh()
        self._on_models()
        if self.welcome.shown and not self.welcome.first.asked:
            self.welcome.open(self.welcome.only)
        if self.visible:
            self.ui.cast("show", focus=False)

    def _tell_settings(self, open: bool = False) -> None:
        try:
            models = list(brain.load().models)
        except BrainError:
            models = []
        self.ui.cast("settings", values=self.settings.all(), options={"mics": self.mics, "models": models}, open=open)

    # ================================================================ the first five minutes, and what only the person can give

    def _new_welcome(self) -> Welcome:
        hooks = Hooks(tell=lambda event, p: self.ui.cast(event, **p), save=lambda kept: self.settings.set("first", kept), language=lambda code: self.change("language", code),
                      app_facts=self._facts, ai=lambda p: self.ai.do(p), browse=self._browse, fetch=lambda what: self.fetch_speech(what == "ears"),
                      submit=lambda text: self.session.submit(text), listen=lambda: self.listen_here(True), speak=lambda on: self.change("listen_on_open", on),
                      mic_settings=lambda: self._browse(host.MIC_SETTINGS), granted=lambda _what: self.later(self.restart("driver")), goes_on=self.resume,
                      bar=lambda write: self.show(focus=write), report=self._open_report, quit=self.quitting.set)
        first = First.from_kept(self.settings["first"], self.settings["language"], WAYS)
        return Welcome(first, Rights(self.driver.call, lambda: "no" if self.mic_denied else "yes" if self.mics else "missing"), hooks,
                       Facts(host.NAME, host.version(), away=host.away()))

    def _browse(self, address: str) -> None:
        self.later(asyncio.to_thread(host.open_page, address))

    def _facts(self) -> dict[str, Any]:
        m = self.models
        return {**self.ai.facts(), "ears": m.state, "share": round(m.share, 2), "ears_why": m.why, "hearing": self.settings["hearing"], "mic_off_s": self.settings["mic_off_s"],
                "hotkey": tuple(self.settings["hotkey"].split("+")), "report": self._report[0]}

    def arrive(self, age: float = 0) -> None:
        """The person has started Khubin."""
        if self.welcome.first.done:
            self.show(age=age)
        else:
            self.later(self._begin())

    async def _begin(self) -> None:
        await self.ready.wait()                         # what the system allows, and whether there is a microphone, the helpers have to say
        await self.ai.look()
        await self.welcome.start()

    def _lacks(self, what: BrainError | str) -> bool:
        """A request has come to nothing. Is that something that only the person can put right, on a page of ours?"""
        if isinstance(what, BrainError):
            return self.ai.spoiled(what) and self.welcome.lacks("ai")
        return what in ("screen", "control") and self.welcome.lacks("see" if what == "screen" else "control")

    def _ai_facts(self) -> Facts:
        return replace(self.welcome.facts, **self.ai.facts())

    def _tell_ai(self, **told: Any) -> None:
        if told["said"] and told["said"]["ok"]:
            self.choosing.way, self.choosing.elsewhere = "", False
            if self._fetching_ai and not self.welcome.shown:
                self.ui.cast("say", text=self.tr("ai_ready"))           # gigabytes take a while, and they have long gone on with something else
        self._fetching_ai = bool(told["busy"] and told["busy"]["share"] is not None or told["busy"] and self._fetching_ai)
        self.ui.cast("ai", **told, page=self.choosing.view(self._ai_facts(), "ai"))
        self.welcome.news()

    def _press_ai(self, do: str, value: str) -> None:
        for order in self.choosing.press(do, self._ai_facts(), value, "ai"):
            self.welcome.carry_out(*order)
        self.ai.tell()

    def _hearing_facts(self) -> Facts:
        return replace(self.welcome.facts, **{**self._facts(), **self.hearing.facts()})

    def _tell_hearing(self, **told: Any) -> None:
        self._tune()                                    # a service that rests after it has failed needs no sound
        self.ui.cast("hearing", **told, here=self.models.state == "here", page=self.choosing_hearing.view(self._hearing_facts(), "hear"))

    def _press_hearing(self, do: str, value: str) -> None:
        for what, which in self.choosing_hearing.press(do, self._hearing_facts(), value, "hear"):
            if what == "page":
                self._browse(which)
            else:
                self.hearing.do({"do": what, **(json.loads(which) if what == "connect" else {"way": which})})
        self._tell_hearing(**self.hearing.told())

    def fetch_speech(self, on: bool) -> None:
        """Now, or later."""
        self.change("fetch_speech", on)
        self.models.fetch(ears=on)

    def _on_models(self) -> None:
        self.ui.cast("speech", **self.models.told())
        self.welcome.news()

    async def _model_is_here(self, kind: str) -> None:
        if kind == "eyes":
            await self._start_eyes()
            return
        await self.restart("ears")
        self._tell_hearing(**self.hearing.told())
        if not self.welcome.shown and self.ears_ready and self.mics:
            self.ui.cast("say", text=self.tr("ears_ready"))

    async def _make_report(self) -> None:
        self._report = ("", "")
        self.welcome.open("report")
        self._report = await asyncio.to_thread(report.collect, self._command("status", {}, None))
        self.welcome.news()

    def _open_report(self) -> None:
        text, system = self._report
        self._browse(report.address(text, system))
        self.welcome.close()

    # ================================================================ what can be asked of us

    def resume(self) -> None:
        """"Go on" or "try again", here or on the phone."""
        self.session.resume()
        if "driver" in self.given_up and not self.session.busy:
            self.later(self.revive("driver"))           # no request is there to wake it, and without it there is no shortcut either

    def toggle(self) -> None:
        if self.visible:
            self.hide()
        else:
            self.show()

    def show(self, focus: bool = True, age: float = 0) -> None:
        """age: they wanted this so many seconds ago, when they started us."""
        self.visible, self.session.muted = True, False
        if "ui" in self.given_up:
            self.later(self.revive("ui"))
        if age:                                         # the bar has come this moment, and was told everything
            self.ui.cast("show", focus=focus, age=age)
        else:
            self._opening = self.later(self._open_bar(focus))
        self.later(self._warm())
        self.later(self._open_ears())

    async def _open_bar(self, focus: bool) -> None:
        await self._find_screen()                       # they may have gone to another monitor since we last worked
        if self.visible:
            self.ui.cast("show", focus=focus, age=0)

    async def _find_screen(self) -> None:
        """On which monitor is the work now? The bar does not wait for that for long."""
        self.session.screen_is(await self._ask_driver("where", AT_ONCE))

    async def _ask_driver(self, what: str, seconds: float) -> dict:
        """The answer of the driver, {} from one that is starting, slow or gone: nobody brings it back for this, or waits for it."""
        driver = self.children.get("driver")
        if driver and driver.alive and "driver" not in self.starting:
            try:
                return await driver.call(what, timeout=seconds)
            except WireError:
                pass
        return {}

    @property
    def _listens_here(self) -> bool:
        """The microphone of this computer is open, and not that of a phone."""
        return self.session.mic_on and self.mic_source == "mic"

    async def _ask_about_lock(self) -> None:
        """Behind a locked screen nobody sees that we listen, so this microphone closes, and opens again with the screen, unless it would be closed by then all
        the same: `mic_waits` ends with whatever closes one. Without an answer, or while Windows only asks for a permission ("uac"), all stays as it is."""
        async with self._one_question:
            by = (await self._ask_driver("locked", 2)).get("by")
        if by == "lock" and self._listens_here:
            self.second.flush()
            self.session.mic(False, locked=True)
        elif by == "" and self.session.mic_waits:
            self.session.mic_waits = False
            self.listen_here(True)

    async def _open_ears(self) -> None:
        if self._opening:
            await asyncio.wait([self._opening])         # first the bar, then what it shows
        await self._count_mics()
        if self.visible:
            self._listen_if_wanted()

    def _listen_if_wanted(self) -> None:
        first, s = self.welcome.first, self.session     # a microphone that nobody has asked for would be a bad first meeting
        wanted = (first.done or "voice" in first.past) and self.settings["listen_on_open"] and not (s.mic_on or s.muted or s.mic_waits)
        if wanted and self.ears_ready and self.mics:
            self.listen_here(True)

    async def _count_mics(self) -> None:
        """A headset may have been plugged in, or taken away, since we last looked."""
        try:
            r = await self.ears.call("hello", timeout=3)
        except WireError:
            return
        mics, before, self.mic_denied = r.get("mics") or [], self.ears_error, bool(r.get("denied"))
        if mics != self.mics or (before == "mic_denied") is not bool(r.get("denied")):
            self.mics = mics
            self._ears_state(self.ears_ready, before if before not in ("", "no_mic", "mic_denied") else self._without_mics(r))
            self._tell_settings()

    async def _warm(self) -> None:
        """Have an AI session ready by the time the person has said what they want, and whoever listens."""
        self.hearing.wake()
        try:
            await self.mind.start()
            await self.mind.wake()
        except BrainError as e:
            if not self.session.busy and e.code not in ("no_key", "consent"):      # they know, and plain commands work: the first request that needs it says so
                self.session.report(e)

    def hide(self) -> None:
        self.visible = False
        if self._listens_here or self.session.mic_waits:           # that of a phone has nothing to do with the bar here
            self.listen_here(False)
        self.ui.cast("hide")

    def listen_here(self, on: bool) -> None:
        if on and "ears" in self.given_up:
            self.session.muted = False
            self.later(self._listen_after_all())
            return
        if on and not (self.ears_ready and self.mics):
            self.ui.cast("say", text=self._why_deaf(), until="mic")
            self.session.tell_mic()                     # it stays off, and the button has to show that
            return
        self.mic_source, self.mic_device = "mic", ""
        self.session.mic(on)
        if on:
            self.hearing.wake()
            self.later(self._ask_about_lock())          # it may have been a terminal, or new ears, that opened it behind a locked screen

    def _why_deaf(self) -> str:
        if self.models.state != "here":
            return self.tr({"fetching": "ears_coming", "off": "ears_off"}.get(self.models.state, "ears_failed"), round(100 * self.models.share))
        return self.tr("ears_dead" if not self.ears_ready else "mic_denied" if self.ears_error == "mic_denied" else "no_mic")

    async def _listen_after_all(self) -> None:
        """The ears had died too often, and now somebody wants to speak."""
        await self.revive("ears")
        if not self.session.mic_on and not self.session.muted:      # they may have changed their mind meanwhile
            self.listen_here(True)

    def change(self, key: str, value: Any) -> None:
        """One setting, from the settings window."""
        try:
            self.settings.set(key, value)
        except ValueError as e:
            log.warning("setting refused: %s", e)
            self._tell_settings()
            return
        if key == "language":
            self.choosing.language = self.choosing_hearing.language = self.welcome.first.language = value
            self.ui.cast("language", code=value)
            self.session.refresh()
            self.ai.tell()
            self._tell_hearing(**self.hearing.told())
        elif key == "theme":
            self.ui.cast("theme", **value)
        elif key in ("hearing", "sentence_end_s", "sensitivity"):
            if key == "hearing":
                self.second.flush()                     # whoever has left a service waits for it no longer
            self._tune()
        elif key == "hotkey":
            self.later(self._grab_hotkey())
        elif key in ("ai", "model", "instructions"):
            self.later(self._renew_mind(other=key == "ai"))
            if key == "ai":
                self._tell_settings()                   # which models there are
            elif key == "model":
                self.ai.tell()                          # one may ask for a consent that the other does not
        elif key == "mic" and self.session.mic_on:
            self.session.mic(True, source=self.mic_source, device=self.mic_device)

    async def _renew_mind(self, other: bool = False) -> None:
        """The AI has to be told new standing instructions, or be another model or, with `other`, another AI: that needs new sessions."""
        old, self.mind = self.mind, self._new_mind()
        self.session.mind = self.mind
        await old.close()
        if other:
            self.usage, self.usage_told = None, {}      # the limits of the one before
            self.ui.cast("usage", limit="", used=None, resets_at=None, warning=False)
            await ways.close(but={ways.chosen(), self.ai.connecting})
            if self._watching:
                self._watching.cancel()
                self._watching = self.later(self._watch_brain())
        if self.visible:
            await self._warm()

    def _on_usage(self, u: Usage) -> None:
        self.usage = u
        self._tell_usage()
        if u.warning and time.time() >= self.usage_told.get(u.limit, 0):
            self.usage_told[u.limit] = u.resets_at or time.time() + 86400
            self.ui.cast("say", text=self.tr("budget_near" if u.limit == "budget" else "limit_near"))

    def _tell_usage(self) -> None:
        if u := self.usage:
            self.ui.cast("usage", limit=u.limit, used=u.used, resets_at=u.resets_at, warning=u.warning)

    # ================================================================ the page for phone and Mac

    async def remote_switch(self, on: bool) -> None:
        self.settings.set("remote", {**self.settings["remote"], "on": on})
        async with self._switching:                     # they may switch faster than it can happen: the last wish counts
            if self.settings["remote"]["on"] == on:
                await self._switch_remote(on)

    async def _switch_remote(self, on: bool) -> None:
        from ..remote import address, server

        if not on:
            if self.remote:
                r, self.remote = self.remote, None
                await r.stop()
            self._tell_remote()
            return
        if self.remote:
            return
        where = await address.find_address(server.PORT)
        self.remote_note = where
        r = server.Remote(RemoteHub(self), origin=where["origin"], owner=where["owner"], devices=self.settings["remote"]["devices"],
                          language=self.settings["language"])
        try:
            await r.start()
        except OSError as e:
            log.error("the page for phone and Mac could not start: %s", e)
            self.remote_note = {**where, "error": str(e)}
        else:
            self.remote = r
        self._tell_remote(new_code=self.remote is not None)

    def _tell_remote(self, new_code: bool = False) -> None:
        r = self.remote
        info: dict[str, Any] = {"on": r is not None, "url": self.remote_note.get("origin", ""), "published": self.remote_note.get("published", False),
                                "command": self.remote_note.get("command", ""), "error": self.remote_note.get("error", ""), "problem": self.remote_note.get("problem", ""),
                                "devices": [], "connected": []}
        if r:
            info["devices"] = [{"id": d["id"], "name": d["name"], "seen_at": d.get("seen_at")} for d in r.devices]
            info["connected"] = list(r.connected)
            if new_code:
                info |= r.new_code()
        self.ui.cast("remote", **info)

    # ================================================================ telling everyone who listens

    def emit(self, event: str, /, **p: Any) -> None:
        if event == "task":
            self.welcome.ended(p["result"], p.get("text", ""))
        if event in ("action", "turn", "task"):
            safe = {k: v for k, v in p.items() if k not in ("label", "text", "asked") or self.settings["debug_log"]}
            log.info("%s %s", event, json.dumps(safe, ensure_ascii=False))
        if self.remote and event in ("action", "task", "guide"):
            self.remote.event(event, **p)               # the rest reaches it together with the bar, see Proxy
        if self.watchers:
            buf = encode({"e": event, "p": p})
            for w in list(self.watchers):
                if w.transport.get_write_buffer_size() > STUCK:
                    w.transport.abort()                 # somebody pressed Ctrl+Z in `khubin watch`
                if w.is_closing():
                    self.watchers.discard(w)
                else:
                    w.write(buf)

    # ================================================================ the `khubin` command

    async def _listen(self) -> None:
        self.server = await host.serve(self._serve, MAX_LINE)

    async def _serve(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            while line := await r.readline():
                try:
                    m = json.loads(line)
                    id_, method, p = m["id"], m["m"], m.get("p") or {}
                except (ValueError, KeyError, TypeError):
                    break
                try:
                    out = {"id": id_, "ok": True, "r": self._command(method, p, w)}
                    if method in ("show", "toggle") and self._opening:
                        await asyncio.wait([self._opening])     # whoever goes on with a request finds the bar open
                except KeyError as e:
                    out = {"id": id_, "ok": False, "err": "bad", "msg": f"unknown or incomplete: {e}"}
                w.write(encode(out))
                await w.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            self.watchers.discard(w)
            w.close()

    def _command(self, method: str, p: dict, w: asyncio.StreamWriter) -> dict:
        s = self.session
        if method == "submit":
            s.submit(p["text"])
        elif method == "stop":
            s.stop()
        elif method == "resume":
            self.resume()
        elif method == "answer":
            if card := s.card_info:
                s.answer(card["id"], bool(p["yes"]), bool(p.get("all")))
        elif method == "reply":
            if card := s.card_info:
                s.reply(card["id"], p["text"])
        elif method == "speech":
            self.second.hear(p["kind"], text=p.get("text", ""))
        elif method == "toggle":
            self.toggle()
        elif method == "show":
            self.show(focus=bool(p.get("focus", True)))
        elif method == "hide":
            self.hide()
        elif method == "set":
            self.change(p["key"], p["value"])
        elif method == "quit":
            self.quitting.set()
        elif method == "update":
            self.updates.wish("install")
            return {"possible": update.possible()}
        elif method == "watch":
            self.watchers.add(w)
        elif method == "history":
            return {"items": s.log[::-1]}
        elif method == "status":
            return {"ready": self.ready.is_set(), "state": s.state, "text": s.text, "task": s.task.n if s.busy else None, "gen": s.gen, "model": self.model_name(), "pid": os.getpid(),
                    "version": __version__, "parts": {n: c.alive for n, c in self.children.items()}, "trouble": s.trouble_code, "ears": self.ears_error,
                    "hearing": self.hearing.status(), "mics": len(self.mics), "remote": self.remote is not None, "update": self.updates.now}
        else:
            raise KeyError(method)
        return {}

    def model_name(self) -> str:
        try:
            make = brain.load()
        except BrainError:
            return ""
        return make.models[brain.chosen(make, self.settings["model"])]


class Proxy:
    """Stands for a helper that may be restarted: always talks to the one that runs now."""

    def __init__(self, app: App, name: str):
        self._app, self.name = app, name

    def cast(self, event: str, data: bytes | None = None, /, **p: Any) -> bool:
        if self.name == "ui" and self._app.remote and event in REMOTE_EVENTS:
            self._app.remote.event(event, **p)
        c = self._app.children.get(self.name)
        return c.cast(event, data, **p) if c else False

    async def call(self, method: str, data: bytes | None = None, *, timeout: float = 10.0, **p: Any):
        if self.name in self._app.given_up:
            await self._app.revive(self.name)
        while self.name in self._app.starting:          # it has 25 s for that on a busy computer, which is not to be taken for hanging
            await asyncio.sleep(0.05)
        c = self._app.children.get(self.name)
        if not c:
            raise WireError("gone", f"{self.name} is not running")
        try:
            return await c.call(method, data, timeout=timeout, **p)
        except WireError as e:
            if e.code == "timeout" and timeout >= HUNG:
                log.error("%s hangs in %s; starting it again", self.name, method)
                c.kill()
            raise


# What the page for phone and Mac is told, word for word what the bar is told.
REMOTE_EVENTS = {"state", "transcript", "level", "say", "confirm", "ask", "close_card", "mic", "usage"}


class RemoteHub:
    """What the page for phone and Mac may ask of us; see Hub in docs/DESIGN.md."""

    def __init__(self, app: App):
        self.app = app

    def submit(self, text: str, spoken: bool = False) -> None:
        self.app.session.submit(text, spoken)

    def stop(self) -> None:
        self.app.session.stop()

    def resume(self) -> None:
        self.app.resume()

    def answer(self, id: str, yes: bool | None, all_: bool = False) -> None:
        self.app.session.answer(id, yes, all_)

    def reply(self, id: str, text: str) -> None:
        self.app.session.reply(id, text)

    def drafting(self, on: bool) -> None:
        self.app.session.drafting(on)

    def shown(self, id: str) -> None:
        self.app.session.shown(id)

    def listen(self, on: bool, dropped: bool = False, device: str = "") -> None:
        """dropped: nobody has pressed the button. The line is gone, the page is hidden, or another device talks now. device: its name."""
        if on and not self.app.ears_ready:
            self.app.ui.cast("say", text=self.app.tr("ears_dead"))
            if "ears" in self.app.given_up:
                self.app.later(self.app.revive("ears"))      # for the next press of the button
            return
        self.app.mic_source, self.app.mic_device = "remote", device
        self.app.session.mic(on, source="remote", dropped=dropped, device=device)
        if on:
            self.app.later(self.app._warm())

    def pcm(self, data: bytes) -> None:
        self.app.ears.cast("pcm", data)

    def watch_screen(self, on: bool, fps: int = 10) -> None:
        async def go() -> None:
            try:
                await self.app.driver.call("stream", on=on, fps=fps, max=[1920, 1080], q=80)
            except WireError as e:
                log.warning("live picture: %s", e)

        self.app.later(go())

    def now(self) -> dict:
        s = self.app.session
        return {"state": s.state, "text": s.text, "sub": s.sub, "mic": s.mic_on, "card": s.card_info, "language": self.app.settings["language"],
                "answer_wait_s": self.app.settings["answer_wait_s"]}

    def changed(self) -> None:
        a = self.app
        if a.remote:
            a.settings.set("remote", {"on": True, "devices": a.remote.devices})
        a._tell_remote()
