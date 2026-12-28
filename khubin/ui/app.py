"""Connects the core with the windows: what comes in from one side goes to the other."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import __version__, wire
from ..core.settings import DEFAULTS
from ..host import state_dir
from .bar import Bar, when_screen_changes
from .glass import Glass, target
from .panel import Panel
from .start import Start
from .story import told
from .system import Kit, Rect, System, Timer, log
from .words import say, words

MOVING = {"thinking", "acting"}             # the AI has its hands on the mouse
BUSY = MOVING | {"confirm", "ask"}          # its drawings are still part of the work
# What the pages say that the core has to know, unchanged.
FROM_BAR = {"submit", "mic", "stop", "resume", "close", "open", "quit", "answer", "reply", "drafting", "open_settings", "start_again", "report", "update"}
FROM_PANEL = {"set", "ai", "hearing", "want_history", "remote_on", "remote_code", "revoke", "recording", "speech", "update"}
ASIDE = 10_000                              # ms: no click of the AI, and no drag, takes longer


class App:
    def __init__(self, conn: wire.Conn, kit: Kit, system: System):
        self.conn, self.kit = conn, kit
        self.keys = system.Keys
        self.language = "th"
        self.values: dict[str, Any] = {}    # the settings, as far as the core has told us
        self.options: dict[str, Any] = {}
        self.last: dict[str, dict] = {}     # the newest message of each kind, for a page that comes later
        self.hotkey = ""                    # the shortcut that we have last asked the system for
        self.opened = False                 # the person wants to see the bar
        self.opening = 0                    # how often it was opened, to tell an old "gone" of the page from a new one
        self.bar = Bar(kit, system, self.from_bar, self._tell_bar_everything, self._on_place, self._on_keyboard)
        self.glass = Glass(kit, system, self._nothing_drawn)
        self.pointed: list[Rect] = []       # what the drawings point at
        self.covered: list[dict] = []       # what the bar may cover while something is drawn
        self.panel = Panel(kit, system, self.from_panel, self._tell_panel_everything)
        self.start = Start(kit, system, lambda name, p: self.conn.event(name, **p))
        self.screen: dict[str, Any] = {}    # the monitor in use, once the core has named one
        self.scale = kit.scale()
        self._aside: Timer | None = None    # runs while the clicks of the AI go through our windows
        self._asked: int | None = None      # which `aside` has no answer yet, because the keyboard is still on its way out of the bar
        when_screen_changes(kit, self._scaled)
        self._tell_bar_everything()
        self._words()

    def ids(self) -> dict[str, Any]:
        return {"bar": self.bar.host.id, "overlay": self.glass.host.id, "settings": self.panel.host.id, "start": self.start.host.id, "others": self.kit.others,
                "version": __version__, "scale": self.kit.scale()}

    # ---------------------------------------------------------------- from the core

    def from_core(self, m: dict) -> None:
        """One message of the core, on the main thread."""
        name, p = m.get("e") or m.get("m"), m.get("p") or {}
        try:
            if "id" in m:
                if name == "hello":
                    self.conn.answer(m["id"], {"ready": True, **self.ids()})
                else:
                    self.conn.fail(m["id"], "bad", f"the ui knows no request {name!r}")
                return
            act = getattr(self, "on_" + str(name), None)
            if act:
                act(p)
            else:
                log(f"the core sent {name!r}, which the ui does not know")
        except (KeyError, TypeError, ValueError) as e:
            log(f"{name!r} came with something unexpected: {e!r}")

    def on_state(self, p: dict) -> None:
        state = p["state"]
        self._keep("state", p)
        self.glass.mode(moving=state in MOVING, removable=state not in BUSY)
        self.panel.send("state", state=state)

    def on_transcript(self, p: dict) -> None:
        self.bar.page.send("transcript", **p)

    def on_level(self, p: dict) -> None:
        self.bar.page.send("level", **p)

    def on_mic(self, p: dict) -> None:
        self._keep("mic", p)

    def on_say(self, p: dict) -> None:
        self.bar.page.send("say", **p)
        if p["text"] == self._say("hotkey_taken"):
            self.panel.send("refused", key="hotkey")            # also say it where the shortcut was chosen

    def on_confirm(self, p: dict) -> None:
        self._keep("confirm", p)
        self.bar.host.asks(True)

    def on_ask(self, p: dict) -> None:
        self._keep("ask", p)

    def on_close_card(self, p: dict) -> None:
        for kind in ("confirm", "ask"):
            if self.last.get(kind, {}).get("id") == p.get("id"):
                del self.last[kind]
        self.bar.host.asks("confirm" in self.last)
        self.bar.page.send("close_card", **p)

    def on_show(self, p: dict) -> None:
        self.opened = True
        self.opening += 1
        focus, age = bool(p.get("focus")), float(p.get("age") or 0)
        if focus and not age:               # GNOME leaves it by itself when a program is started there
            self.kit.leave_overview()
        self.bar.show()
        self.bar.page.send("open", focus=focus, age=age, opening=self.opening)

    def on_hide(self, _p: dict) -> None:
        self.opened = False
        self.bar.page.send("shut")

    def on_mark(self, p: dict) -> None:
        self.pointed += [spot for op in p["ops"] if (spot := target(op))]
        room = self.bar.make_room(self.pointed, card=self.last.get("state", {}).get("state") == "confirm")
        self.covered = [room._asdict()]
        self._tell_covered()
        if senseless := self.glass.mark(p["ops"]):
            log(f"{senseless} drawings made no sense and were left out")

    def on_unmark(self, _p: dict) -> None:
        self.glass.unmark()
        self._nothing_drawn()

    def _nothing_drawn(self) -> None:
        self.pointed, self.covered = [], []
        self.bar.come_back()
        self._tell_covered()

    def _tell_covered(self) -> None:
        """The notes beside a drawing keep clear of the bar, and of the sentence that will soon open below it."""
        self.glass.avoid(self.covered or self.bar.covered())

    def on_pointer(self, p: dict) -> None:
        self.glass.pointer(float(p["x"]), float(p["y"]), str(p.get("kind") or "move"), str(p.get("label") or ""))

    def on_theme(self, p: dict) -> None:
        self.last["theme"] = p
        self.values["theme"] = p
        self.bar.page.send("colours", **p)
        self.glass.colours(p)
        self.start.send("theme", **p)
        self._tell_panel_settings()

    def on_language(self, p: dict) -> None:
        self._speak(p["code"])

    def on_usage(self, p: dict) -> None:
        self._keep("usage", p)
        self.panel.send("usage", **p)

    def on_update(self, p: dict) -> None:
        self._keep("update", p)
        self.panel.send("update", **p)

    def on_settings(self, p: dict) -> None:
        self.values = dict(p["values"])
        self.options = p.get("options") or self.options
        self._speak(self.values.get("language", self.language))
        self._hotkey(self.values.get("hotkey", ""))
        self.bar.put(self.values.get("position", "center"))
        if p.get("open"):
            self.panel.open(self._say("settings"))
        self._tell_panel_settings()

    def on_ai(self, p: dict) -> None:
        self.last["ai"] = p
        self.panel.send("ai", **p)

    def on_hearing(self, p: dict) -> None:
        """Who turns speech into words, and whom one could choose for it."""
        self.last["hearing"] = p
        self.panel.send("hearing", **p)

    def on_welcome(self, p: dict) -> None:
        self.start.send("welcome", **p)

    def on_scroll(self, p: dict) -> None:
        self.start.send("scroll", **p)

    def on_welcome_window(self, p: dict) -> None:
        self.start.window(bool(p["open"]), bool(p["aside"]), self._say("app"))
        if p["open"] and not p["aside"] and self.last.get("state", {}).get("state") == "error":
            rest = "listening" if self.last.get("mic", {}).get("on") else "idle"
            self._keep("state", {"state": rest, "text": "", "sub": ""})         # the window says what is missing, and what to do: no second card about it

    def on_speech(self, p: dict) -> None:
        """How far the download of the speech recognition is."""
        self._keep("speech", p)
        self.panel.send("speech", **p)

    def on_history(self, p: dict) -> None:
        self.panel.send("history", items=[told(item, self.language) for item in p["items"]])

    def on_remote(self, p: dict) -> None:
        self.last["remote"] = p
        self.panel.send("remote", **p)

    def on_screen(self, p: dict) -> None:
        """The monitor in use: the AI sees this one, so the bar and the drawings belong there."""
        if p == self.screen:
            return
        self.kit.use(p)
        self.screen = p
        self.bar.fit()
        self.glass.fit()
        self._scaled()

    def on_aside(self, p: dict) -> None:
        """The AI is about to click on what lies below our windows, or to write there, or has done so. It waits for our answer. So the keyboard
        has to go too: on a Mac the bar takes it from a program that stays in front, and nobody but us can give it back."""
        n, on = p["n"], bool(p["on"])
        self._let_through(on)
        leaving = self._asked is not None and self.bar.host.focused
        self._asked = n
        if on and self.bar.host.focused:
            self.bar.host.drop_focus()      # see _on_keyboard
        elif not leaving:                   # else the end of a wish has overtaken it: whoever is answered now begins to write
            self._out_of_the_way()

    def _out_of_the_way(self) -> None:
        if self._asked is not None:
            n, self._asked = self._asked, None
            self.conn.event("aside_done", n=n)

    def _let_through(self, on: bool) -> None:
        """Should nobody tell us that the click is over, because the driver has died in the middle of it, the bar must not stay
        dead to every click: one of its buttons is Stop."""
        if self._aside:
            self._aside.cancel()
        self._aside = self.kit.after(ASIDE, lambda: self._let_through(False)) if on else None
        self.bar.host.let_through(on)
        self.glass.let_through(on)

    def _scaled(self) -> None:
        if (scale := self.kit.scale()) != self.scale:
            self.scale = scale
            self.conn.event("scale", scale=scale)

    # ---------------------------------------------------------------- telling the pages

    def _keep(self, name: str, p: dict) -> None:
        self.last[name] = p
        self.bar.page.send(name, **p)

    def _speak(self, language: str) -> None:
        if language != self.language:
            self.language = language
            self._words()

    def _say(self, key: str) -> str:
        return say(self.language, key)

    def _all_words(self) -> dict[str, Any]:
        """keys: what stands on them here. Some sentences speak of keys, and the pages draw them."""
        return {"words": words(self.language, self.keys.NAMES, self.keys.FREE, self.keys.HOLD), "language": self.language, "keys": self.keys.NAMES}

    def _words(self) -> None:
        w = self._all_words()
        for page in (self.bar.page, self.panel, self.start):
            page.send("words", **w)
        self.glass.words(w["words"], self.language)
        self.panel.host.title(self._say("settings"))
        self.kit.icon({"open": self._say("show_bar"), "open_settings": self._say("settings"), "quit": self._say("quit")}, self._from_icon)

    def _tell_bar_everything(self) -> None:
        self.bar.page.send("words", **self._all_words())
        self.bar.page.send("hotkey", text=self.values.get("hotkey", ""))
        for name in ("theme", "usage", "update", "speech", "state", "mic", "confirm", "ask"):
            if name in self.last:
                self.bar.page.send("colours" if name == "theme" else name, **self.last[name])
        if self.opened:
            self.bar.page.send("open", focus=False, opening=self.opening)
        self.bar.page.send("focused", on=self.bar.host.focused)
        self.bar.place()

    def _tell_panel_settings(self) -> None:
        file = str(state_dir() / "khubin.log").replace(str(Path.home()), "~", 1)
        self.panel.send("settings", values=self.values, options={**self.options, "log": file, "version": __version__, "usual": DEFAULTS})

    def _tell_panel_everything(self) -> None:
        self.panel.send("words", **self._all_words())
        self._tell_panel_settings()
        for name in ("usage", "remote", "ai", "hearing", "speech"):
            if name in self.last:
                self.panel.send(name, **self.last[name])
        if "update" in self.last:
            self.panel.send("update", **self.last["update"])

    # ---------------------------------------------------------------- from the pages

    def from_bar(self, name: str, p: dict) -> None:
        if name in FROM_BAR:
            self.conn.event(name, **p)
            if name in ("open", "close"):
                self.opened = name == "open"
        elif name == "shape":
            self.bar.take_input(p["rects"])
            self._tell_covered()
        elif name == "want_focus":
            self.bar.host.take_focus(float(p.get("age") or 0))
        elif name == "drop_focus":
            self.bar.host.drop_focus()
        elif name == "drag":
            self.bar.drag(p["grip"], p["width"])
        elif name == "copy":
            self.kit.copy(p["text"])
        elif name == "here":
            self.bar.show()
        elif name == "gone" and p["opening"] == self.opening:
            self.bar.host.drop_focus()
            self.bar.host.hide()
        elif name == "ready":
            self.conn.event("ready", **self.ids())

    def from_panel(self, name: str, p: dict) -> None:
        if name in FROM_PANEL:
            self.conn.event(name, **p)
            if name == "set":
                self._changed(p["key"], p["value"])
        elif name == "record":
            self.panel.record(p["on"])
        elif name == "programs":
            self.kit.programs(lambda items: self.panel.send("programs", items=items))
        elif name == "copy":
            self.kit.copy(p["text"])
        elif name == "close":
            self.panel.close()

    def _changed(self, key: str, value: Any) -> None:
        """The core does not repeat a setting that it accepted, so the bar follows at once."""
        self.values[key] = value
        if key == "position":
            self.bar.put(value)
        elif key == "hotkey":
            self.hotkey = ""                # one that was refused may be free by now
            self._hotkey(value)

    def _hotkey(self, text: str) -> None:
        self.panel.own = text
        self.bar.page.send("hotkey", text=text)
        if not text or text == self.hotkey:
            return                          # the core says all settings again whenever one of them has changed
        self.hotkey = text
        if why := self.kit.hotkey(text, lambda: self.conn.event("hotkey")):
            log(f"shortcut {text}: {why}")
            self.on_say({"text": self._say("hotkey_taken")})

    def _on_keyboard(self, on: bool) -> None:
        """Whoever watches the person's keys has to know which of them are for the bar, and on a Mac nobody can see that from outside."""
        self.conn.event("keyboard", on=on)
        if not on:
            self._out_of_the_way()

    def _on_place(self, slot: str) -> None:
        """The person dragged the bar along the top and let go of it."""
        if slot != self.values.get("position"):
            self.values["position"] = slot
            self.conn.event("set", key="position", value=slot)
            self._tell_panel_settings()

    def _from_icon(self, name: str) -> None:
        """Our icon in the menu bar or the notification area, or the system itself. The core opens the bar, as with the shortcut: more than a
        window belongs to that."""
        self.conn.event("wanted" if name == "open" else name)
