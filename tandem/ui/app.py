"""Connects the core with the windows: what comes in from one side goes to the other."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from .. import __version__, wire
from ..paths import state_dir
from .glass import Glass, target
from .panel import Panel
from .programs import programs
from .story import told
from .windows import BarWindow, Speck
from .words import words
from .xlib import Desktop, Rect

MOVING = {"thinking", "acting"}             # the AI has its hands on the mouse
BUSY = MOVING | {"confirm", "ask"}          # its drawings are still part of the work
# What the pages say that the core has to know, unchanged.
FROM_BAR = {"submit", "mic", "stop", "resume", "close", "open", "quit", "answer", "reply", "drafting", "open_settings"}
FROM_PANEL = {"set", "want_history", "remote_on", "remote_code", "revoke", "recording"}


class App:
    def __init__(self, conn: wire.Conn):
        self.conn = conn
        self.desktop = Desktop()
        self.language = "th"
        self.values: dict[str, Any] = {}    # the settings, as far as the core has told us
        self.options: dict[str, Any] = {}
        self.last: dict[str, dict] = {}     # the newest message of each kind, for a page that comes later
        self.opened = False                 # the person wants to see the bar
        self.opening = 0                    # how often it was opened, to tell an old "gone" of the page from a new one
        speck = Speck(self.desktop)
        self.bar = BarWindow(self.desktop, speck, self.from_bar, self._tell_bar_everything, self._on_focus, self._on_place)
        self.glass = Glass(self.desktop, speck, self._nothing_drawn)
        self.pointed: list[Rect] = []       # what the drawings point at
        self.covered: list[dict] = []       # what the bar covers now, or may cover while something is drawn
        self.panel = Panel(self.desktop, self.from_panel, self._tell_panel_everything)
        self.bar.window.connect("notify::scale-factor", lambda w, _: conn.event("scale", scale=w.get_scale_factor()))
        self._tell_bar_everything()
        self._words()

    def ids(self) -> dict[str, Any]:
        return {"bar": self.bar.xid, "overlay": self.glass.xid, "settings": self.panel.xid, "version": __version__, "scale": self.bar.window.get_scale_factor()}

    # ---------------------------------------------------------------- from the core

    def from_core(self, m: dict) -> bool:
        """One message of the core, on the main thread. Returns False so that GLib runs it once."""
        name, p = m.get("e") or m.get("m"), m.get("p") or {}
        try:
            if "id" in m:
                if name == "hello":
                    self.conn.answer(m["id"], {"ready": True, **self.ids()})
                else:
                    self.conn.fail(m["id"], "bad", f"the ui knows no request {name!r}")
                return False
            act = getattr(self, "on_" + str(name), None)
            if act:
                act(p)
            else:
                _log(f"the core sent {name!r}, which the ui does not know")
        except (KeyError, TypeError, ValueError) as e:
            _log(f"{name!r} came with something unexpected: {e!r}")
        return False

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
        if p["text"] == words(self.language)["hotkey_taken"]:
            self.panel.send("refused", key="hotkey")            # also say it where the shortcut was chosen

    def on_confirm(self, p: dict) -> None:
        self._keep("confirm", p)

    def on_ask(self, p: dict) -> None:
        self._keep("ask", p)

    def on_close_card(self, p: dict) -> None:
        for kind in ("confirm", "ask"):
            if self.last.get(kind, {}).get("id") == p.get("id"):
                del self.last[kind]
        self.bar.page.send("close_card", **p)

    def on_show(self, p: dict) -> None:
        self.opened = True
        self.opening += 1
        focus, age = bool(p.get("focus")), float(p.get("age") or 0)
        if focus and not age:               # GNOME leaves it by itself when a program is started there
            _leave_overview()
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
            _log(f"{senseless} drawings made no sense and were left out")

    def on_unmark(self, _p: dict) -> None:
        self.glass.unmark()
        self._nothing_drawn()

    def _nothing_drawn(self) -> None:
        self.pointed, self.covered = [], []
        self.bar.come_back()
        self._tell_covered()

    def _tell_covered(self) -> None:
        """The notes beside a drawing keep clear of the bar, and of the sentence that will soon open below it."""
        x, y = self.bar.window.get_position()
        self.glass.avoid(self.covered or [{**r, "x": r["x"] + x, "y": r["y"] + y} for r in self.bar.rects])

    def on_pointer(self, p: dict) -> None:
        self.glass.pointer(float(p["x"]), float(p["y"]), str(p.get("kind") or "move"), str(p.get("label") or ""))

    def on_theme(self, p: dict) -> None:
        self.last["theme"] = p
        self.values["theme"] = p
        self.bar.page.send("colours", **p)
        self.glass.colours(p)
        self._tell_panel_settings()

    def on_language(self, p: dict) -> None:
        self._speak(p["code"])

    def on_usage(self, p: dict) -> None:
        self._keep("usage", p)
        self.panel.send("usage", **p)

    def on_settings(self, p: dict) -> None:
        self.values = dict(p["values"])
        self.options = p.get("options") or self.options
        self._speak(self.values.get("language", self.language))
        self.bar.page.send("hotkey", text=self.values.get("hotkey", ""))
        self.bar.put(self.values.get("position", "center"))
        if p.get("open"):
            self.panel.open(words(self.language)["settings"])
        self._tell_panel_settings()

    def on_history(self, p: dict) -> None:
        self.panel.send("history", items=[told(item, self.language) for item in p["items"]])

    def on_remote(self, p: dict) -> None:
        self.last["remote"] = p
        self.panel.send("remote", **p)

    # ---------------------------------------------------------------- telling the pages

    def _keep(self, name: str, p: dict) -> None:
        self.last[name] = p
        self.bar.page.send(name, **p)

    def _speak(self, language: str) -> None:
        if language != self.language:
            self.language = language
            self._words()

    def _words(self) -> None:
        w = words(self.language)
        for page in (self.bar.page, self.panel):
            page.send("words", words=w, language=self.language)
        self.glass.words(w, self.language)
        self.panel.window.set_title(w["settings"])

    def _tell_bar_everything(self) -> None:
        self.bar.page.send("words", words=words(self.language), language=self.language)
        self.bar.page.send("hotkey", text=self.values.get("hotkey", ""))
        for name in ("theme", "usage", "state", "mic", "confirm", "ask"):
            if name in self.last:
                self.bar.page.send("colours" if name == "theme" else name, **self.last[name])
        if self.opened:
            self.bar.page.send("open", focus=False, opening=self.opening)
        self.bar.page.send("focused", on=self.bar.focused)
        self.bar.place()

    def _tell_panel_settings(self) -> None:
        log = str(state_dir() / "tandem.log").replace(str(Path.home()), "~", 1)
        self.panel.send("settings", values=self.values, options={**self.options, "log": log, "version": __version__})

    def _tell_panel_everything(self) -> None:
        self.panel.send("words", words=words(self.language), language=self.language)
        self._tell_panel_settings()
        for name in ("usage", "remote"):
            if name in self.last:
                self.panel.send(name, **self.last[name])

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
            self.bar.take_focus(float(p.get("age") or 0))
        elif name == "drop_focus":
            self.bar.drop_focus()
        elif name == "drag":
            self.bar.drag(p["grip"], p["width"])
        elif name == "copy":
            _copy(p["text"])
        elif name == "here":
            self.bar.show()
        elif name == "gone" and p["opening"] == self.opening:
            self.bar.drop_focus()
            self.bar.hide()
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
            self.panel.send("programs", items=programs())
        elif name == "copy":
            _copy(p["text"])
        elif name == "close":
            self.panel.close()

    def _changed(self, key: str, value: Any) -> None:
        """The core does not repeat a setting that it accepted, so the bar follows at once."""
        self.values[key] = value
        if key == "position":
            self.bar.put(value)
        elif key == "hotkey":
            self.bar.page.send("hotkey", text=value)

    def _on_focus(self, on: bool, back: bool) -> None:
        """back: the keyboard is gone only for a moment."""
        self.bar.page.send("focused", on=on, back=back)

    def _on_place(self, slot: str) -> None:
        """The person dragged the bar along the top and let go of it."""
        if slot != self.values.get("position"):
            self.values["position"] = slot
            self.conn.event("set", key="position", value=slot)
            self._tell_panel_settings()


def _leave_overview() -> None:
    """GNOME's overview covers the bar and keeps the keyboard. On other desktops nobody answers this, and nothing happens."""
    wish = GLib.Variant("(ssv)", ("org.gnome.Shell", "OverviewActive", GLib.Variant("b", False)))
    try:
        Gio.bus_get_sync(Gio.BusType.SESSION).call("org.gnome.Shell", "/org/gnome/Shell", "org.freedesktop.DBus.Properties", "Set", wish,
                                                   None, Gio.DBusCallFlags.NO_AUTO_START, 1000)
    except GLib.Error as e:
        _log(f"the overview cannot be closed: {e.message}")


def _copy(text: str) -> None:
    Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)


def _log(text: str) -> None:
    print(f"ui: {text}", file=sys.stderr, flush=True)
