"""Tandem itself: starts the helpers, connects them with the session, and answers the `tandem` command."""
from __future__ import annotations

import asyncio
import json
import logging
import logging.handlers
import os
import re
import signal
import socket
import subprocess
import sys
import time
from typing import Any, Coroutine

from .. import __version__
from ..paths import runtime_dir, socket_path, state_dir
from ..wire import MAX_LINE, Child, WireError, encode
from . import brain
from .brain import ClaudeBrain, Usage
from .eyes import Eyes
from .mind import Mind
from .prompt import system_prompt
from .session import PICTURE, Session
from .settings import Settings
from .texts import tr

log = logging.getLogger("tandem")
SIGN_IN_WARNING = 3 * 86400     # seconds before the end of the Claude sign-in
HUNG = 5.0                      # a helper that leaves a question open for this long will not answer the next one either
RESTARTS = 3                    # a helper may die this often in a minute before we give up on it
PULSE = 10                      # seconds between two questions whether the helpers are still alive
STUCK = 1_000_000               # bytes that wait for somebody who watches but does not read


def start_log() -> None:
    """States and timings. What was asked and done is only in it while the person wants that, see App.emit."""
    state_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
    h = logging.handlers.RotatingFileHandler(state_dir() / "tandem.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    os.chmod(state_dir() / "tandem.log", 0o600)
    log.handlers[:] = [h]
    logging.getLogger("asyncio").handlers[:] = [h]      # it reports the mistakes in tasks that nobody waits for
    if sys.stderr.isatty():
        log.addHandler(logging.StreamHandler())
    log.setLevel(logging.INFO)
    log.propagate = False


def picture_size() -> tuple[int, int]:
    """The size of the pictures for the AI; TANDEM_PICTURE=1920x1080 is there to compare sizes with the test bench."""
    m = re.fullmatch(r"(\d{3,4})x(\d{3,4})", os.environ.get("TANDEM_PICTURE", ""))
    return (int(m[1]), int(m[2])) if m else PICTURE


def desktop_is_gone() -> bool:
    """Has the X server ended? After a logout the systemd of the person may go on for ever, and we with it: we would stand in the
    way of the Tandem that starts with the next login."""
    here = re.fullmatch(r"(?:unix)?:(\d+)(?:\.\d+)?", os.environ.get("DISPLAY", ""))
    if not here:
        return False                                    # it runs on another computer: nobody can tell
    for address in (f"/tmp/.X11-unix/X{here[1]}", f"\0/tmp/.X11-unix/X{here[1]}"):
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1)
            try:
                s.connect(address)
                return False
            except (FileNotFoundError, ConnectionRefusedError):
                pass                                    # nobody waits there
            except OSError:
                return False                            # it is there, but busy
    return True


def our_age() -> float:
    """Seconds since somebody started this program."""
    with open("/proc/self/stat", encoding="utf-8") as f:
        ticks = int(f.read().rpartition(")")[2].split()[19])
    return round(time.clock_gettime(time.CLOCK_BOOTTIME) - ticks / os.sysconf("SC_CLK_TCK"), 2)


def tell_desktop(text: str) -> None:
    """A notification of the desktop: for when there is no bar to say it with, and perhaps nobody looks at a terminal."""
    try:
        subprocess.run(["notify-send", "--app-name=Tandem", "--icon=tandem", "Tandem", text], stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("no notification: %s", e)


class App:
    def __init__(self) -> None:
        self.settings = Settings()
        self.children: dict[str, Child] = {}
        self.deaths: dict[str, list[float]] = {}
        self.given_up: set[str] = set()                 # helpers that died too often; tried again when somebody needs them
        self.starting: set[str] = set()                 # helpers that have not said hello yet
        self.eyes = Eyes()
        self.scale = 0.0                                # screen px per css px of our own windows, once the bar has told us
        self.watchers: set[asyncio.StreamWriter] = set()
        self.usage: Usage | None = None                 # what Claude last said about the limits of the plan
        self.usage_told: dict[str, float] = {}          # limit -> until when they know that it is near
        self.remote = None
        self.remote_note: dict[str, Any] = {}
        self.visible = False
        self._recording = False                         # a new shortcut is being chosen in the settings window
        self._awake = False                             # we have asked the desktop not to lock the screen
        self._greet = False                             # the person has just started us: show the bar as soon as there is one
        self.windows: dict[str, Any] = {}               # ids of our own windows, for the driver
        self.mics: list[dict] = []
        self.ears_ready = False
        self.ears_error = ""
        self.mic_source = "mic"                         # or "remote": the microphone of the phone
        self._switching = asyncio.Lock()
        self.ready = asyncio.Event()                    # every part has answered once, or has failed to
        self.quitting = asyncio.Event()
        self._chores: set[asyncio.Task] = set()
        self.server: asyncio.AbstractServer | None = None
        self.driver = Proxy(self, "driver")
        self.ui = Proxy(self, "ui")
        self.ears = Proxy(self, "ears")
        self.picture = picture_size()
        self.mind = self._new_mind()
        self.session = Session(self.driver, self.ui, self.ears, self.mind, self.settings, picture=self.picture, emit=self.emit, log=log.warning)

    # ================================================================ starting and ending

    async def run(self, show: bool = False) -> int:
        self._greet = show
        brain.clean_environment()
        start_log()
        log.info("tandem %s starting", __version__)
        if self.settings.problem:
            log.warning("settings: %s", self.settings.problem)
        try:
            await self._listen()
        except AlreadyRunning:
            print(self.tr("already_running"), file=sys.stderr)
            return 1
        loop = asyncio.get_running_loop()
        for s in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(s, self.quitting.set)
        quitting = asyncio.create_task(self.quitting.wait())
        try:
            starting = asyncio.gather(self._start("driver"), self._start("ui"), self._start("ears"), self._start_eyes())
            await asyncio.wait({starting, quitting}, return_when=asyncio.FIRST_COMPLETED)
            if not starting.done():                     # one of them does not come up, and nobody waits for it any more
                starting.cancel()
                return 0
            starting.result()
            self.ready.set()
            if not self.children["driver"].alive:
                print(self.tr("no_start"), file=sys.stderr)
                await asyncio.to_thread(tell_desktop, self.tr("no_start"))
                return 2
            for work in (self._tick(), self._watch_sign_in(), self._warm()):
                self.later(work)
            if self.settings["remote"]["on"]:
                self.later(self.remote_switch(True))
            await quitting
        finally:
            for job in (quitting, *self._chores):
                job.cancel()
            await self._end()
        return 0

    async def _end(self) -> None:
        log.info("leaving")
        self.session.stop()
        if self.remote:
            await self.remote.stop()
        if self.server:
            self.server.close()
        socket_path().unlink(missing_ok=True)
        await asyncio.gather(self.mind.close(), self.eyes.close(), *(c.stop() for c in self.children.values()), return_exceptions=True)

    async def _tick(self) -> None:
        felt = time.monotonic()
        while True:
            await asyncio.sleep(1)
            self.session.tick()
            # Somebody is at work, perhaps without touching anything here: then the screen must not lock itself.
            at_work = self.session.busy or self.session.mic_on or bool(self.remote and self.remote.connected)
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

    async def _watch_sign_in(self) -> None:
        """A sign-in has a fixed end. Say so a few days before instead of failing on the day."""
        while True:
            try:
                ok, ends = await asyncio.to_thread(lambda: brain.sign_in(brain.find_program()))
            except brain.BrainError as e:
                self.session.report(e.code, str(e))
                return
            if not ok:
                self.session.report("signed_out")
            elif ends and ends - time.time() < SIGN_IN_WARNING:
                self.ui.cast("say", text=self.tr("sign_in_ends", time.strftime("%d/%m %H:%M", time.localtime(ends))))
            await asyncio.sleep(12 * 3600)

    def _new_mind(self) -> Mind:
        return Mind(self._new_brain, on_slow=lambda: self.session.slow(), on_log=log.info)

    def _new_brain(self) -> ClaudeBrain:
        return ClaudeBrain(system_prompt(self.picture, self.settings["instructions"]), self.settings["model"], on_usage=self._on_usage)

    def later(self, work: Coroutine[Any, Any, None]) -> None:
        """Do something in the background. asyncio itself would not keep hold of it."""
        t = asyncio.create_task(work)
        self._chores.add(t)
        t.add_done_callback(self._chores.discard)

    # ---------------------------------------------------------------- helpers

    def helper_command(self, name: str) -> list[str]:
        return [sys.executable, "-m", f"tandem.{name}"]

    async def _start(self, name: str) -> None:
        if self.quitting.is_set():                      # it died just before the end: nobody needs another one
            return
        c = Child(name, self.helper_command(name), on_event=getattr(self, f"_on_{name}"),
                  on_exit=lambda code: self._died(name, code), on_log=lambda t: log.info("[%s] %s", name, t))
        self.children[name] = c
        self.starting.add(name)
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
        elif name == "ears":
            self.mics = r.get("mics") or []
            # While the model still loads they can listen already, and keep the sound until then.
            self._ears_state(not r.get("error"), r.get("error") or ("" if self.mics else "no_mic"))
            if self.session.mic_on:                     # they came back after a crash: the new ones have to be told to listen
                self.session.mic(True, source=self.mic_source)
            elif self.visible:
                self._listen_if_wanted()

    def _died(self, name: str, code: int | None) -> None:
        if self.quitting.is_set():
            return
        if name != "ears" and desktop_is_gone():
            log.info("%s ended with the desktop", name)
            self.quitting.set()
            return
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
                self.later(asyncio.to_thread(tell_desktop, self.tr("no_bar")))
            elif name == "ears":
                if self.session.mic_on:
                    self.session.mic(False, broken=True)
                    self.ui.cast("say", text=self.tr("ears_dead"))
                self._ears_state(False, "engine")
            return
        asyncio.get_running_loop().call_later(0.3 * len(seen), lambda: self.later(self._start(name)))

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
        try:
            await self.driver.call("hotkey", open=self.settings["hotkey"])
        except WireError as e:
            log.warning("shortcut %s: %s", self.settings["hotkey"], e.code)
            self.ui.cast("say", text=self.tr("hotkey_taken"))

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
            if not self._recording:
                self.toggle()
        elif event == "person_click":
            s.person_click(p["x"], p["y"])
        elif event == "changed":
            s.screen_changed(p.get("share", 0))
        elif event == "frame":
            if self.remote and data:
                self.remote.frame(data, tuple(p["size"]))
        elif event == "trouble":
            log.warning("driver: %s %s", p.get("code"), p.get("msg"))

    def _on_ears(self, event: str, p: dict, data: bytes | None) -> None:
        s = self.session
        if event == "level":
            self.ui.cast("level", v=p.get("v", 0))
        elif event == "speech_start":
            s.speech("start")
        elif event in ("partial", "pause", "final"):
            s.speech(event, p.get("text", ""), cut=bool(p.get("cut")))
        elif event == "trouble":
            log.warning("ears: %s %s", p.get("code"), p.get("msg"))
            s.mic(False, broken=True)                   # first: with the state of the ears everybody hears that nobody listens
            self._ears_state(p.get("code") != "engine", p.get("code", "engine"))
            self.ui.cast("say", text=self.tr({"no_mic": "no_mic", "mic_lost": "mic_lost"}.get(p.get("code", ""), "ears_dead")))
        elif event == "mic" and p.get("missing"):
            self.ui.cast("say", text=self.tr("mic_other", p.get("name", "")))
        elif event == "ready":
            self._ears_state(True, "" if self.mics else "no_mic")
            if self.visible:
                self._listen_if_wanted()

    def _ears_state(self, ready: bool, error: str) -> None:
        self.ears_ready, self.ears_error = ready, error
        self.session.mic_here = ready and bool(self.mics)
        self.session.tell_mic()

    def _on_ui(self, event: str, p: dict, data: bytes | None) -> None:
        s = self.session
        if event == "ready":
            self.windows, self._recording = {n: p[n] for n in ("bar", "overlay", "settings") if n in p}, False
            self._scaled(p.get("scale", 0))
            self._tell_ui_everything()
            if self._greet:
                self._greet = False
                self.show(age=our_age())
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
        elif event == "close":
            self.hide()
        elif event == "set":
            self.change(p.get("key", ""), p.get("value"))
        elif event == "recording":
            self._recording = bool(p.get("on"))
        elif event == "open_settings":
            self._tell_settings(open=True)
            self.later(self._count_mics())
        elif event == "want_history":
            self.ui.cast("history", items=s.log[::-1])
        elif event == "remote_on":
            self.later(self.remote_switch(bool(p.get("on"))))
        elif event == "remote_code":
            self._tell_remote(new_code=True)
        elif event == "revoke" and self.remote:
            self.remote.revoke(p.get("device", ""))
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
            self.driver.cast("own", windows=list(w.values()), bar=[w.get("bar")], overlay=w.get("overlay"), scale=self.scale)

    def _tell_ui_everything(self) -> None:
        self.ui.cast("language", code=self.settings["language"])
        self.ui.cast("theme", **self.settings["theme"])
        self._tell_settings()
        self._tell_usage()
        self.session.refresh()
        if self.visible:
            self.ui.cast("show", focus=False)

    def _tell_settings(self, open: bool = False) -> None:
        self.ui.cast("settings", values=self.settings.all(), options={"mics": self.mics}, open=open)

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
        self.ui.cast("show", focus=focus, age=age)
        self.later(self._warm())
        self.later(self._open_ears())

    async def _open_ears(self) -> None:
        await self._count_mics()
        if self.visible:
            self._listen_if_wanted()

    def _listen_if_wanted(self) -> None:
        if self.settings["listen_on_open"] and self.ears_ready and self.mics and not self.session.mic_on and not self.session.muted:
            self.listen_here(True)

    async def _count_mics(self) -> None:
        """A headset may have been plugged in, or taken away, since we last looked."""
        try:
            mics = (await self.ears.call("hello", timeout=3)).get("mics") or []
        except WireError:
            return
        if mics != self.mics:
            self.mics = mics
            self._ears_state(self.ears_ready, self.ears_error if self.ears_error not in ("", "no_mic") else "" if mics else "no_mic")
            self._tell_settings()

    async def _warm(self) -> None:
        """Have an AI session ready by the time the person has said what they want."""
        try:
            await self.mind.start()
        except brain.BrainError as e:
            if not self.session.busy:
                self.session.report(e.code, str(e), e.resets_at)

    def hide(self) -> None:
        self.visible = False
        if self.session.mic_on and self.mic_source == "mic":       # that of a phone has nothing to do with the bar here
            self.listen_here(False)
        self.ui.cast("hide")

    def listen_here(self, on: bool) -> None:
        if on and "ears" in self.given_up:
            self.session.muted = False
            self.later(self._listen_after_all())
            return
        if on and not (self.ears_ready and self.mics):
            self.ui.cast("say", text=self.tr("no_mic" if self.ears_ready else "ears_dead"))
            self.session.tell_mic()                     # it stays off, and the button has to show that
            return
        self.mic_source = "mic"
        self.session.mic(on)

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
            self.ui.cast("language", code=value)
            self.session.refresh()
        elif key == "theme":
            self.ui.cast("theme", **value)
        elif key == "hotkey":
            self.later(self._grab_hotkey())
        elif key in ("model", "instructions"):
            self.later(self._renew_mind())
        elif key == "mic" and self.session.mic_on:
            self.session.mic(True, source=self.mic_source)

    async def _renew_mind(self) -> None:
        """The AI has to be told new standing instructions, or be another model: that needs new sessions."""
        old, self.mind = self.mind, self._new_mind()
        self.session.mind = self.mind
        await old.close()
        if self.visible:
            await self._warm()

    def _on_usage(self, u: Usage) -> None:
        self.usage = u
        self._tell_usage()
        if u.warning and time.time() >= self.usage_told.get(u.limit, 0):
            self.usage_told[u.limit] = u.resets_at or time.time() + 86400
            self.ui.cast("say", text=self.tr("limit_near"))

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
        if event in ("action", "turn", "task"):
            safe = {k: v for k, v in p.items() if k not in ("label", "text", "asked") or self.settings["debug_log"]}
            log.info("%s %s", event, json.dumps(safe, ensure_ascii=False))
        if self.remote and event in ("action", "task", "guide"):
            self.remote.event(event, **p)               # the rest reaches it together with the bar, see Proxy
        if self.watchers:
            buf = encode({"e": event, "p": p})
            for w in list(self.watchers):
                if w.transport.get_write_buffer_size() > STUCK:
                    w.transport.abort()                 # somebody pressed Ctrl+Z in `tandem watch`
                if w.is_closing():
                    self.watchers.discard(w)
                else:
                    w.write(buf)

    # ================================================================ the control socket

    async def _listen(self) -> None:
        d = runtime_dir()
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(d, 0o700)
        path = socket_path()
        if path.exists():
            try:
                _, w = await asyncio.open_unix_connection(str(path))
                w.close()
                raise AlreadyRunning
            except (ConnectionRefusedError, FileNotFoundError):
                path.unlink(missing_ok=True)            # left behind by a crash
        old = os.umask(0o177)
        try:
            self.server = await asyncio.start_unix_server(self._serve, str(path), limit=MAX_LINE)
        finally:
            os.umask(old)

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
            s.speech(p["kind"], p.get("text", ""))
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
        elif method == "watch":
            self.watchers.add(w)
        elif method == "history":
            return {"items": s.log[::-1]}
        elif method == "status":
            return {"ready": self.ready.is_set(), "state": s.state, "text": s.text, "task": s.task.n if s.busy else None, "gen": s.gen, "model": self.mind_model(), "pid": os.getpid(),
                    "version": __version__, "parts": {n: c.alive for n, c in self.children.items()}, "trouble": s.trouble_code, "ears": self.ears_error,
                    "mics": len(self.mics), "remote": self.remote is not None}
        else:
            raise KeyError(method)
        return {}

    def mind_model(self) -> str:
        return brain.PROFILES[self.settings["model"]].model


class AlreadyRunning(Exception):
    pass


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

    def listen(self, on: bool, dropped: bool = False) -> None:
        """dropped: nobody has pressed the button. The line is gone, the page is hidden, or another device talks now."""
        if on and not self.app.ears_ready:
            self.app.ui.cast("say", text=self.app.tr("ears_dead"))
            if "ears" in self.app.given_up:
                self.app.later(self.app.revive("ears"))      # for the next press of the button
            return
        self.app.mic_source = "remote"
        self.app.session.mic(on, source="remote", dropped=dropped)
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
        return {"state": s.state, "text": s.text, "sub": s.sub, "mic": s.mic_on, "card": s.card_info, "language": self.app.settings["language"]}

    def changed(self) -> None:
        a = self.app
        if a.remote:
            a.settings.set("remote", {"on": True, "devices": a.remote.devices})
        a._tell_remote()
