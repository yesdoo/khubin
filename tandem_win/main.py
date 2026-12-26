"""The face of Tandem on Windows: `python -m tandem_win.main`, started by the core instead of `python -m tandem.ui`.

It speaks the protocol of docs/DESIGN.md over stdin and stdout. Class App is tandem/ui/app.py line by line, with the windows of this
folder in place of the GTK ones; what differs is marked with "Windows:". The port should make one App for all systems out of the
two, which is handed its windows, `copy` and `programs`.
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from typing import Any

from tandem import __version__, wire
from tandem.ui.story import told
from tandem.ui.words import words

from . import com, front
from . import win32 as w
from .bar import BarWindow
from .glass import Glass
from .loop import Loop, copy, log, prepare
from .panel import Panel
from .places import Rect
from .shapes import target
from .tray import Tray
from .webview2 import Runtime

MOVING = {"thinking", "acting"}             # the AI has its hands on the mouse
BUSY = MOVING | {"confirm", "ask"}          # its drawings are still part of the work
FROM_BAR = {"submit", "mic", "stop", "resume", "close", "open", "quit", "answer", "reply", "drafting", "open_settings"}
FROM_PANEL = {"set", "want_history", "remote_on", "remote_code", "revoke", "recording"}
LOOK_WELL = 1500                            # ms after which the bar has to be on the screen for certain


def programs() -> list[dict[str, str]]:
    """Windows: for the list of programs that Tandem stays out of. The names come from the part of the port that starts programs."""
    return []


class App:
    def __init__(self, conn: wire.Conn, loop: Loop, runtime: Runtime, icon: Path):
        self.conn, self.loop, self.runtime = conn, loop, runtime
        self.language = "th"
        self.values: dict[str, Any] = {}    # the settings, as far as the core has told us
        self.options: dict[str, Any] = {}
        self.last: dict[str, dict] = {}     # the newest message of each kind, for a page that comes later
        self.opened = False                 # the person wants to see the bar
        self.opening = 0                    # how often it was opened, to tell an old "gone" of the page from a new one
        self.pointed: list[Rect] = []       # what the drawings point at
        self.covered: list[dict] = []       # what the bar covers now, or may cover while something is drawn
        self.checked = False                # Windows: we have seen the bar on the screen
        self.bar = self._make_bar()
        self.glass = Glass(loop, runtime, self._nothing_drawn)
        self.panel = Panel(loop, runtime, self.from_panel, self._tell_panel_everything)
        self.tray = Tray(loop, icon, self.from_tray)
        self._tell_bar_everything()
        self._words()

    def _make_bar(self, solid: bool = False) -> BarWindow:
        return BarWindow(self.loop, self.runtime, self.from_bar, self._tell_bar_everything, self._on_focus, self._on_place,
                         lambda k: self.conn.event("scale", scale=k), solid)

    def ids(self) -> dict[str, Any]:
        """Windows: `overlay` and `catcher` are two windows. The driver has to know both, and `bar` too."""
        return {"bar": self.bar.hwnd, "overlay": self.glass.hwnd, "catcher": self.glass.catcher.hwnd, "settings": self.panel.hwnd, "version": __version__, "scale": self.bar.scale}

    # ---------------------------------------------------------------- from the core

    def from_core(self, m: dict) -> None:
        name, p = m.get("e") or m.get("m"), m.get("p") or {}
        try:
            if "id" in m:
                if name == "hello":
                    self.conn.answer(m["id"], {"ready": True, **self.ids()})
                elif name == "aside":       # the driver clicks on what lies below the bar, and then says on: false. As on the Mac
                    self.bar.step_aside(bool(p.get("on")))
                    self.conn.answer(m["id"])
                elif name == "give_back":   # whichever window of ours has the keyboard: the program that had it before gets it
                    had = front.is_ours(front.in_front())
                    if had:
                        front.give_back(self.bar.before)
                    self.conn.answer(m["id"], {"had": had})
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
        self.bar.show()
        self.bar.page.send("open", focus=bool(p.get("focus")), age=float(p.get("age") or 0), opening=self.opening)
        if not self.checked:
            self.loop.after(LOOK_WELL, self._can_they_see_us)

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
        x, y = self.bar.position()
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
        self.panel.recorder.own = self.values.get("hotkey", "")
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
        said = words(self.language)
        for page in (self.bar.page, self.panel):
            page.send("words", words=said, language=self.language)
        self.glass.words(said, self.language)
        w.SetWindowTextW(self.panel.hwnd, said["settings"])
        self.tray.words("Tandem", said["settings"], said["quit"])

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
        self.panel.send("settings", values=self.values, options={**self.options, "version": __version__})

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
            copy(p["text"])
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
            copy(p["text"])
        elif name == "close":
            self.panel.close()

    def from_tray(self, name: str) -> None:
        if name == "open":
            self.conn.event("open")
            self.on_show({"focus": True})
        else:
            self.conn.event({"settings": "open_settings"}.get(name, name))

    def _changed(self, key: str, value: Any) -> None:
        """The core does not repeat a setting that it accepted, so the bar follows at once."""
        self.values[key] = value
        if key == "position":
            self.bar.put(value)
        elif key == "hotkey":
            self.panel.recorder.own = value
            self.bar.page.send("hotkey", text=value)

    def _on_focus(self, on: bool, back: bool) -> None:
        self.bar.page.send("focused", on=on, back=back)

    def _on_place(self, slot: str) -> None:
        """The person dragged the bar along the top and let go of it."""
        if slot != self.values.get("position"):
            self.values["position"] = slot
            self.conn.event("set", key="position", value=slot)
            self._tell_panel_settings()

    # ---------------------------------------------------------------- Windows: on a computer without a graphics card

    def _can_they_see_us(self) -> bool:
        """A see-through window needs the graphics card. Without one, on Windows 10, nothing at all would be on the screen, and
        nobody would tell us. Then the bar is made anew, the old way."""
        colour = (self.last.get("theme") or {}).get("background") or "#12151C"
        seen = self.bar.can_be_seen(tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5)))      # type: ignore[arg-type]
        if seen is None:
            return self.opened              # look again, unless it has been closed
        self.checked = True
        if not seen and not self.bar.solid:
            log("the bar cannot be seen on this computer. Trying without transparency")
            self.glass.give_up("cannot show anything")
            old, focused = self.bar, self.bar.focused
            old.hide()
            old.page.close()
            self.bar = self._make_bar(solid=True)
            self.bar.slot, self.bar.at = old.slot, old.at
            self._tell_bar_everything()
            self.bar.show()
            self.bar.page.send("open", focus=focused, opening=self.opening)
        return False


def main() -> int:
    conn = wire.Conn()                      # first of all: from here on nothing else can write to the core's pipe
    prepare()
    com.free = w.CoTaskMemFree
    for name in [n for n in os.environ if n.upper().startswith("WEBVIEW2_")]:
        del os.environ[name]                # what somebody has once set for another program would hold for us too, even another background
    here = Path(__file__).resolve().parent
    # Shipped along: WebView2Loader.dll, the pages, the icon. In the tests the environment says where they are.
    loader = Path(os.environ.get("TANDEM_WEBVIEW2_LOADER") or here / "WebView2Loader.dll")
    web = Path(os.environ.get("TANDEM_WEB") or here / "web")
    runtime = Runtime(load(loader), Path(os.environ["LOCALAPPDATA"]) / "Tandem" / "cache" / "WebView2", web)      # the uninstaller empties cache
    if not runtime.version():
        log("no WebView2 runtime on this computer")     # the installer brings it along; the core says what to do
        return 3
    loop = Loop()
    app = App(conn, loop, runtime, here / "tandem.ico")

    def listen() -> None:
        try:
            for m, _data in conn.messages():
                loop.call(app.from_core, m)
        except ValueError as e:
            log(f"the core's messages broke off: {e}")
        loop.quit()                         # the core is gone, and so are we

    threading.Thread(target=listen, daemon=True, name="wire").start()
    loop.run()
    app.tray.remove()
    for page in (app.bar.page, app.glass.page, app.panel.page):
        if page:
            page.close()                    # lets the browser's processes end at once
    return 0


def load(path: Path) -> Any:
    """Microsoft's WebView2Loader.dll."""
    import ctypes as C
    dll = C.WinDLL(str(path))
    dll.CreateCoreWebView2EnvironmentWithOptions.argtypes = [C.c_void_p] * 4        # browser folder, data folder, options, handler
    dll.CreateCoreWebView2EnvironmentWithOptions.restype = C.c_int32
    dll.GetAvailableCoreWebView2BrowserVersionString.argtypes = [C.c_void_p] * 2
    dll.GetAvailableCoreWebView2BrowserVersionString.restype = C.c_int32
    return dll


if __name__ == "__main__":
    sys.stderr.reconfigure(errors="replace")            # type: ignore[union-attr]
    # Not sys.exit: the thread that listens to the core may still wait for it, and Python would then end with a crash report.
    os._exit(main())
