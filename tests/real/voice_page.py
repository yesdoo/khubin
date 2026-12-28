"""Settings > Voice in the real windows of Windows and macOS: opened from the running Khubin, and used with the mouse and the keyboard. Another computer is
chosen for the speech, how Khubin listens is changed, and at the end it is ours again. In Thai and in English.

    KHUBIN_REAL_DESKTOP=yes python -m tests.real.voice_page OUT [127.0.0.1:8080]

With an address a program answers that runs there, such as llama.cpp; else one is played (tests/ways/fake_hearing.py). It takes the app in /Applications, and
on Windows the one that is installed, or else the Khubin of this folder. Our own speech recognition has to be in KHUBIN_MODELS: without it nobody else can be
chosen. Pictures lie in OUT: look at them. What a page says, and whether it lies inside the window, is read as programs for the blind do it."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, NamedTuple

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "voice-pictures").resolve()
MAC = sys.platform == "darwin"
if MAC:
    import Quartz as Q

    from tests.real import mac_app as M
    M.out = OUT
    OUT.mkdir(parents=True, exist_ok=True)
    from tests.real import mac_use as U
else:
    os.environ["KHUBIN_PICTURES"] = str(OUT)            # before win_desk is loaded
    from khubin.driver.win.names_com import begin
    from khubin.driver.win.names_uia import DESCENDANTS, Client, T
    from khubin.ui.win import win32 as w
    from tests.real import win_desk as d
    from tests.real import win_setup
    from tests.real import win_whole as W
    from tests.real.win_use import click as click_there
    from tests.real.win_use import is_panel, rect_of, windows_of

from khubin.core.first_words import HEARERS, WORDS  # noqa: E402
from khubin.ui.words import say  # noqa: E402
from tests.ways.fake_hearing import StandIn  # noqa: E402

NOT_NEW = {"fetch_speech": True, "listen_on_open": False, "first": {"agreed": 1, "past": [], "done": True}}
wrong: list[str] = []


def check(what: str, good: Any, more: Any = "") -> bool:
    print(f"{'ok  ' if good else 'FAIL'} {what}{f': {more}' if more != '' else ''}", flush=True)
    if not good:
        wrong.append(what)
    return bool(good)


def until(true: Callable[[], Any], seconds: float = 10) -> Any:
    end = time.monotonic() + seconds
    while not (found := true()) and time.monotonic() < end:
        time.sleep(0.05)
    return found


class Thing(NamedTuple):
    kind: str                           # window | text | button | field | ""
    name: str
    x: float
    y: float
    w: float
    h: float


# ---------------------------------------------------------------- the two systems


class OnAMac:
    KINDS = {"AXWindow": "window", "AXStaticText": "text", "AXHeading": "text", "AXTextField": "field", "AXIncrementor": "field",
             **dict.fromkeys((*U.BUTTONS, "AXDisclosureTriangle"), "button")} if MAC else {}

    def __init__(self) -> None:
        self.quit()                     # the walk before us leaves it running, and then "open" only brings that one to the front
        self.home = Path.home() / "Library/Application Support/Khubin"
        (self.home / "models").mkdir(parents=True, exist_ok=True)
        if not (self.home / "models/ears").exists():
            shutil.copytree(Path(os.environ["KHUBIN_MODELS"]) / "ears", self.home / "models/ears")

    def start(self, language: str) -> None:
        (self.home / "settings.json").write_text(json.dumps({**NOT_NEW, "language": language}), "utf-8")
        M.run("open", M.APP)
        until(lambda: M.status().get("ready"), 60)

    def settings(self) -> dict:
        return json.loads((self.home / "settings.json").read_text("utf-8"))

    def opens_the_settings(self, menu: str, settings: str) -> None:
        U.Person.ui = U.pid_of("khubin.ui")
        if not until(U.bar_window, 15):                 # it comes by itself: the shortcut would put it away again
            U.key("j", "ctrl", "cmd")
            until(U.bar_window, 5)
        time.sleep(0.5)
        U.press(menu)
        U.press(settings)

    def things(self) -> list[Thing]:
        return [Thing(self.KINDS.get(t["role"], ""), t["name"].split("\n")[0].strip(), t["x"], t["y"], t["w"], t["h"]) for t in U.things(U.pid_of("khubin.ui"))]

    go, click, write = (staticmethod(f) for f in ((U.go, U.click, U.write) if MAC else (None,) * 3))

    def key(self, name: str) -> None:
        U.key("a", "cmd") if name == "all" else U.key(name)

    def wheel(self, notches: int) -> None:
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateScrollWheelEvent(U.SOURCE, Q.kCGScrollEventUnitPixel, 1, notches * 60))
        time.sleep(0.5)

    def picture(self, name: str) -> None:
        M.run("/usr/sbin/screencapture", "-x", OUT / f"{name}.png", must=False, seconds=20)

    def quit(self) -> None:
        M.run(M.APP / "Contents/MacOS/Khubin", "quit", must=False)
        until(lambda: not M.processes(), 15)

    def log(self) -> str:
        return U.LOG.read_text("utf-8") if U.LOG.exists() else ""


class OnWindows:
    def __init__(self) -> None:
        os.environ |= {"KHUBIN_HOME": str(W.HOME), "PYTHONUTF8": "1"}
        (W.HOME / "config").mkdir(parents=True, exist_ok=True)
        d.make_ready()
        win_setup.OUT = OUT
        win_setup.clear_the_screen()
        if (there := win_setup.APP / "khubinw.exe").exists():
            W.PROGRAM = [str(there)]
        begin()
        self._uia = Client(3000, 5000)
        self.kinds = {T.TEXT: "text", T.EDIT: "field", T.SPINNER: "field", **dict.fromkeys((T.BUTTON, T.RADIO, T.CHECK_BOX, T.LINK, T.MENU_ITEM), "button")}

    def start(self, language: str) -> None:
        (W.HOME / "config/settings.json").write_text(json.dumps({**NOT_NEW, "language": language}), "utf-8")
        self.khubin = W.Running()
        self.khubin.ready()

    def settings(self) -> dict:
        return W.settings()

    def opens_the_settings(self, menu: str, settings: str) -> None:
        if not self.khubin.sees_bar(20):
            d.press("win+shift+j")
        self.khubin.sees_bar()
        time.sleep(0.5)
        for name in (menu, settings):
            t = until(lambda: next((t for t in self.things() if t.kind == "button" and t.name == name), None), 5)
            if not check(f"{name!r} can be pressed in the bar", t):
                return
            self.click(t.x + t.w / 2, t.y + t.h / 2)
            time.sleep(0.5)

    def things(self) -> list[Thing]:
        out = []
        for h in windows_of(self.khubin.helper("ui")):
            if d.shown(h):
                r = rect_of(h)
                out.append(Thing("window" if is_panel(h) else "", "", r.x, r.y, r.w, r.h))
                try:
                    found = self._uia.window(h).FindAllBuildCache(DESCENDANTS, self._uia.anything, self._uia.all) or ()
                    out += [Thing(self.kinds.get(e.get_CachedControlType(), ""), e.get_CachedName().split("\n")[0].strip(), x, y, right, low)
                            for e in found for x, y, right, low in [e.get_CachedBoundingRectangle()]]
                except OSError as e:
                    print(f"     [reading our pages: {e}]", flush=True)
        return out

    go, click, write = (staticmethod(f) for f in ((lambda x, y: d.mouse(round(x), round(y)), click_there, d.write) if not MAC else (None,) * 3))

    def key(self, name: str) -> None:
        d.press("ctrl+a" if name == "all" else name)

    def wheel(self, notches: int) -> None:
        e = w.INPUT(type=w.INPUT_MOUSE)
        e.mi.dwFlags, e.mi.mouseData = 0x800, (notches * 120) & 0xFFFFFFFF
        d._send([e])
        time.sleep(0.5)

    picture = staticmethod(d.picture if not MAC else None)

    def quit(self) -> None:
        W.khubin("quit")
        until(lambda: self.khubin.process.poll() is not None)

    log = staticmethod(W.log if not MAC else None)


# ---------------------------------------------------------------- the person


class Page:
    def __init__(self, hands: OnAMac | OnWindows, language: str):
        self.hands, self.language, self.n = hands, language, 0

    def w(self, key: str, *args: Any) -> str:
        return say(self.language, key, *args)

    def both(self, words: tuple[str, str]) -> str:
        return words[0 if self.language == "th" else 1]

    def window(self, things: list[Thing]) -> Thing:
        """The one with the settings, and not the bar."""
        return max((t for t in things if t.kind == "window"), key=lambda t: t.w, default=Thing("", "", 0, 0, 0, 0))

    def find(self, name: str, kind: str = "", beside: str = "") -> Thing | None:
        """kind: of what. beside: which of several, the one in the row with this text."""
        there = self.hands.things()
        row = next((t.y for t in there if beside and t.name.startswith(beside)), 0)
        found = [t for t in there if t.name.startswith(name) and t.w > 1 and (not kind or t.kind == kind)]
        return min(found, key=lambda t: abs(t.y - row)) if found and (row or not beside) else None

    def comes(self, name: str, seconds: float = 10, **which: str) -> Thing | None:
        return until(lambda: self.find(name, **which), seconds)

    def brings(self, name: str, seconds: float = 10, **which: str) -> Thing | None:
        """Turns the wheel until it can be seen and has stood still for half a second."""
        before, since = None, 0.0
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            t, page, now = self.find(name, **which), self.window(self.hands.things()), time.monotonic()
            low, high = page.y + 60, page.y + page.h - 24
            if t != before:
                before, since = t, now
            elif t and not low < t.y + t.h / 2 < high:
                self.hands.wheel(-3 if t.y + t.h / 2 >= high else 3)
            elif t and now - since > 0.5:
                return t
            time.sleep(0.05)
        return None

    def presses(self, name: str, seconds: float = 10, kind: str = "button", beside: str = "") -> bool:
        for _ in range(4):
            if t := self.brings(name, seconds, kind=kind, beside=beside):
                self.hands.go(t.x + t.w / 2, t.y + t.h / 2)
                time.sleep(0.3)
            if t == self.find(name, kind, beside):      # after gliding, Windows is told the last bit of the way only when something happens on the page
                break
        if not check(f"{name or beside!r} can be pressed", t, f"at {t.x + t.w / 2:.0f} {t.y + t.h / 2:.0f}" if t else self.reads()):
            self.hands.picture(f"missing-{self.language}-{self.n}")
            return False
        self.hands.click(t.x + t.w / 2, t.y + t.h / 2)
        time.sleep(0.3)
        return True

    def reads(self) -> list[str]:
        return [t.name for t in self.hands.things() if t.name and t.w > 1]

    def looks(self, name: str, wait: float = 0.7) -> None:
        """A picture, and whether everything lies inside the window from left to right."""
        time.sleep(wait)
        self.n += 1
        self.hands.picture(f"voice-{self.language}-{self.n:02}-{name}")
        there = self.hands.things()
        page = self.window(there)
        outside = [t for t in there if t.name and t.kind in ("text", "button", "field") and page.y < t.y < page.y + page.h and t.w > 1 and t.x < page.x + page.w
                   and t.x + t.w > page.x + page.w + 1]
        check(f"{name}: nothing is cut off at the side", page.w and not outside, outside or "")

    def set_to(self, **wanted: Any) -> None:
        there = until(lambda: all(self.hands.settings().get(k) == v for k, v in wanted.items()), 4)
        check(f"it is kept: {wanted}", there, "" if there else {k: self.hands.settings().get(k) for k in wanted})


def walk(p: Page, address: str) -> None:
    hands, ours, other = p.hands, p.both(HEARERS[0].name), p.both(HEARERS[-1].name)
    p.presses(p.w("sec_voice"))
    check("our own is in use", p.comes(p.w("hear_is", ours)), "")
    p.looks("ours")
    p.presses(p.w("hear_change"))
    check("whom one can choose", p.comes(p.both(WORDS["hear"].title)))
    p.looks("who")
    p.presses(other)
    check("the page for an address", p.comes(p.both(HEARERS[-1].fields[0][1])[:7]))
    p.looks("address")
    hands.write("127.0.0.1:1")                          # the field has the keyboard already
    hands.key("enter")
    check("a wrong address is said", p.comes(p.both(("ไม่มีใครตอบที่ 127.0.0.1:1", "Nobody answers at 127.0.0.1:1"))), p.reads()[-12:])
    p.looks("nobody-there")
    hands.key("all")
    hands.write(address)
    at = time.monotonic()
    hands.key("enter")
    p.looks("trying", 0.3)
    there = p.comes(p.w("hear_is", address), 100)
    check("connected, and the page closes by itself", there, f"{time.monotonic() - at:.1f} s")
    p.looks("connected")
    print("     it says:", [x for x in p.reads() if "“" in x or x.startswith(p.w("hear_took", "")[:12])], flush=True)
    of = hands.settings()["hearing"]
    check("and it is kept", of["way"] == "other" and address in of["of"]["other"]["address"], of)
    p.presses(p.w("more"), beside=p.w("set_quiet"))
    p.set_to(mic_off_s=90)
    if p.presses("", kind="field", beside=p.w("set_quiet")):
        hands.key("all")
        hands.write("25")
        hands.key("enter")
        p.set_to(mic_off_s=25)
    p.presses(p.w("fine"), kind="")
    p.presses(p.w("more"), beside=p.w("set_end"))
    p.set_to(sentence_end_s=0.7)
    p.presses(p.w("sense_low"))
    p.set_to(sensitivity="low")
    p.looks("fine-tuning")
    p.presses(p.w("usual"))
    p.set_to(sentence_end_s=0.6, sensitivity="normal")
    p.presses(p.w("hear_change"))
    p.looks("who-now")
    p.presses(ours)
    check("ours again", until(lambda: hands.settings()["hearing"]["way"] == "own", 5) and p.comes(p.w("hear_is", ours)))
    p.looks("ours-again")


class Played:
    """One who turns speech into words, played beside us."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.address = asyncio.run_coroutine_threadsafe(StandIn("llamacpp", late=0.4).start(), self.loop).result(10).address.split("/")[2]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    address = sys.argv[2] if len(sys.argv) > 2 else Played().address
    hands = OnAMac() if MAC else OnWindows()
    for language in ("th", "en"):
        print(f"--- {language}", flush=True)
        t = time.monotonic()
        hands.start(language)
        p = Page(hands, language)
        try:
            hands.opens_the_settings(p.w("menu"), p.w("settings"))
            check("the settings are there", p.comes(p.w("sec_voice"), 20, kind="button"))
            walk(p, address)
        except Exception:
            hands.picture(f"broken-{language}")
            check(f"the walk in {language}", False, traceback.format_exc())
        hands.quit()
        print(f"     {time.monotonic() - t:.0f} s", flush=True)
    print("\n--- the log of Khubin\n" + hands.log()[-3000:], flush=True)
    print(f"\n{len(wrong)} failed" + "".join(f"\n  - {x}" for x in wrong), flush=True)
    return 1 if wrong else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
