"""The bar, the drawings and the settings on a real Windows: `python -m khubin.ui` as the core starts it, with real clicks, keys and pictures.

    set KHUBIN_REAL_DESKTOP=yes
    python tools/fetch_webview2.py
    python -m tests.real.win_ui [PART...]  (some three minutes; pictures go to the folder pictures/)

What a system has to do in general stands in tests/ui/real.py. Here is what that has no hands for, and what only Windows does.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import traceback
from typing import Any

import psutil

from khubin.host import win_processes
from khubin.ui.bar import Bar
from khubin.ui.system import Rect
from khubin.ui.win import front, pixels
from khubin.ui.win import win32 as w
from khubin.ui.words import say

from . import win_desk as d
from .win_desk import INK, check, colour, note, picture, screen, shape_of, shown, under, until
from .win_use import Names

SETTINGS = {"language": "en", "hotkey": "super+shift+j", "position": "center"}


class Ui:
    """The ui, as the core sees it."""

    def __init__(self) -> None:
        self.start = time.monotonic()
        self.process = subprocess.Popen([sys.executable, "-X", "faulthandler", "-m", "khubin.ui"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, creationflags=0x8000000, env={**os.environ, "PYTHONUTF8": "1"})
        self.heard: list[tuple[float, dict]] = []
        self.log: list[str] = []
        for stream, take in ((self.process.stdout, lambda line: self.heard.append((time.monotonic(), json.loads(line)))),
                             (self.process.stderr, lambda line: self.log.append(line.decode(errors="replace").rstrip()))):
            threading.Thread(target=lambda s=stream, t=take: [t(line) for line in s], daemon=True).start()

    def tell(self, name: str, /, **p: Any) -> None:
        self.process.stdin.write(json.dumps({"e": name, "p": p}, ensure_ascii=False).encode() + b"\n")
        self.process.stdin.flush()

    def wait(self, name: str, seconds: float = 5) -> dict | None:
        """The next event of this name. Whatever came before it is used up."""
        def look() -> dict | None:
            for i, (at, m) in enumerate(self.heard):
                if m.get("e") == name:
                    del self.heard[: i + 1]
                    return {"at": at, **m["p"]}
            return None
        return until(seconds, look)

    def fill(self) -> None:
        """What the core says as soon as the bar is there, in this order."""
        self.tell("language", code="en")
        self.tell("theme", background="", text="", accent="")
        self.settings()
        self.tell("mic", on=False, available=True)
        self.state("idle")

    def settings(self, open: bool = False, **changed: Any) -> None:
        self.tell("settings", values={**SETTINGS, **changed}, options={"mics": [], "models": ["standard", "careful"]}, open=open)

    def state(self, state: str, text: str = "", sub: str = "") -> None:
        self.tell("state", state=state, text=text, sub=sub)

    def way(self, since: int) -> str:
        """How it got the keyboard, after so many lines of its log."""
        return next((line for line in self.log[since:] if "on way" in line), "at the first try")

    def family(self) -> dict[int, str]:
        return d.below(self.process.pid)


def px(css: float) -> int:
    """At 150 % one of our px is one and a half of the screen's."""
    return round(css * d.scale())


def place(x: float, y: float, wide: float, high: float) -> Rect:
    return Rect(px(x), px(y), px(wide), px(high))


class Look:
    def __init__(self, program: d.Program, ui: Ui, ids: dict):
        self.program, self.ui, self.ids = program, ui, ids

    def capsule(self) -> Rect:
        """Without the ring of 3 px."""
        r = shape_of(self.ids["bar"])
        return Rect(r.x + px(3), r.y + px(3), r.w - px(6), r.h - px(6))

    def field(self) -> tuple[int, int]:
        c = self.capsule()
        return c.x + c.w // 2 - px(40), c.y + px(22)

    def pale_or_blue(self, x: float, y: float) -> bool:
        return any(pixels.alike(colour(x, y), c) for c in (d.PALE, d.BLUE))

    # ---------------------------------------------------------------- the bar

    def the_bar_is_there_and_only_where_it_shows_something(self) -> None:
        asked = time.monotonic()
        self.ui.tell("show", focus=False)
        until(5, lambda: shown(self.ids["bar"]) and self.capsule().w > px(50))
        c = self.capsule()
        seen = until(3, lambda: pixels.alike(colour(c.x + c.w // 2, c.y + px(5)), INK))
        check("the bar can be seen", seen, f"{(time.monotonic() - asked) * 1000:.0f} ms, {c}")
        time.sleep(0.4)
        c = self.capsule()
        check("the edge of the bar is see-through", self.pale_or_blue(c.x - 2, c.y - 2), colour(c.x - 2, c.y - 2))
        picture("bar")
        check("opening it did not take the keyboard", self.program.in_front())
        for name, (x, y) in {"beside the capsule": (c.x - px(60), c.y + px(22)), "below it": (c.x + c.w // 2, c.y + c.h + px(40)), "in its corner": (c.x - 2, c.y - 2)}.items():
            self.program.clicks.clear()
            d.click(x, y)
            check(f"a click {name} reaches the program", until(1, lambda: self.program.clicks))

    def its_buttons_take_no_keyboard(self) -> None:
        self.program.text = ""
        c = self.capsule()
        d.click(c.x + c.w - px(52), c.y + px(22))
        check("a click on the microphone arrives", self.ui.wait("mic", 2))
        d.write("a")
        check("and the program keeps the keyboard", until(1, lambda: self.program.text == "a") and self.program.in_front(), self.program.text)
        self.ui.tell("mic", on=False, available=True)

    def the_text_field_takes_it_and_gives_it_back(self) -> None:
        lines, asked = len(self.ui.log), time.monotonic()
        d.click(*self.field())
        got = until(3, lambda: front.in_front() == self.ids["bar"])
        check("a click on the text field brings the keyboard", got, f"{(time.monotonic() - asked) * 1000:.0f} ms, {self.ui.way(lines)}")
        check("and the core hears of it", (self.ui.wait("keyboard", 1) or {}).get("on"))
        time.sleep(0.3)
        text = "เปิด Chrome หาร้านกาแฟ 😀"
        d.write(text)
        time.sleep(0.4)
        picture("typing")
        d.press("enter")
        said = self.ui.wait("submit", 3) or {}
        check("Thai arrives as it was typed", said.get("text") == text, said.get("text"))
        check("afterwards the program has the keyboard again", until(2, self.program.in_front))
        self.program.text = ""
        d.write("b")
        check("and gets what is typed", until(1, lambda: self.program.text == "b"), self.program.text)
        self.ui.state("idle")

    def whose_microphone_it_is(self) -> None:
        """A phone or another computer: its picture is on the button, which ends it. And words that somebody else still listens to have moving dots behind them."""
        names = Names()
        for language in ("en", "th"):
            self.ui.tell("language", code=language)
            for device in ("phone", "laptop"):
                self.ui.tell("mic", on=True, available=True, **{"from": device})
                self.ui.state("listening", say(language, "listening"))
                time.sleep(0.7)
                picture(f"listening-to-a-{device}-{language}")
                box = until(3, lambda: dict(names.of(self.ids["bar"])).get(say(language, f"mic_off_{device}")))         # the first look finds nothing in a new page
                c = self.capsule()
                if not check(f"the button says that it ends the listening to the {device} ({language})", box, box or names.of(self.ids["bar"])):
                    continue
                check("and lies inside the bar", c.x < box[0] and box[0] + box[2] < c.x + c.w and c.y <= box[1] and box[1] + box[3] <= c.y + c.h, f"{box}, {c}")
                self.ui.heard.clear()
                d.click(box[0] + box[2] / 2, box[1] + box[3] / 2)
                check("a click on it ends that", (self.ui.wait("mic", 2) or {}).get("on") is False)
            self.ui.tell("mic", on=True, available=True, **{"from": ""})
            self.ui.tell("transcript", text="เปิดเมลจากคุณสมชาย" if language == "th" else "Open the mail from Somchai", final=False, wait=True)
            time.sleep(0.8)
            picture(f"still-listened-to-{language}")
            c = self.capsule()
            words = Rect(c.x + px(50), c.y + px(8), c.w - px(130), px(28))             # without our mark, which sways too
            looks = []
            for _ in range(8):
                looks.append(tuple(pixels.look(words, words.w, words.h)))
                time.sleep(0.12)
            check(f"three dots move behind words that are still listened to ({language})", len(set(looks)) > 2, f"{len(set(looks))} different pictures of 8")
            self.ui.tell("transcript", text="", final=True)
        self.ui.tell("language", code="en")
        self.ui.tell("mic", on=False, available=True, **{"from": ""})
        self.ui.state("idle")

    def the_shortcut_opens_it_ready_to_type(self) -> None:
        self.ui.tell("hide")
        until(2, lambda: not shown(self.ids["bar"]))
        self.ui.heard.clear()
        self.ui.tell("show", focus=True, age=0)
        check("with the shortcut it opens and has the keyboard", until(3, lambda: front.in_front() == self.ids["bar"]))
        time.sleep(0.4)
        d.press("ctrl+a")
        d.write("one")
        for keys in ("ctrl+a", "ctrl+c", "right", "ctrl+v", "enter"):
            d.press(keys)
            time.sleep(0.05)
        said = self.ui.wait("submit", 3) or {}
        check("select all, copy and paste work in it", said.get("text") == "oneone", said.get("text"))
        until(2, self.program.in_front)
        self.ui.state("idle")
        self.ui.tell("hide")
        until(2, lambda: not shown(self.ids["bar"]))
        self.ui.heard.clear()
        d.click(40, screen().h // 2)                            # they are writing elsewhere by now
        self.ui.tell("show", focus=True, age=5.0)
        until(2, lambda: shown(self.ids["bar"]))
        time.sleep(0.5)
        check("a wish that is older than the last click does not take it", self.program.in_front())

    def nothing_of_a_web_browser(self) -> None:
        d.click(*self.field())
        until(2, lambda: front.in_front() == self.ids["bar"])
        time.sleep(0.3)
        ready = len([m for _t, m in self.ui.heard if m.get("e") == "ready"])
        before = set(self.ui.family().values())
        for keys in ("ctrl+r", "ctrl+p", "ctrl+f", "ctrl+j", "alt+f4"):
            d.press(keys)
            time.sleep(0.15)
        time.sleep(0.5)
        check("no keys of a web browser, and Alt+F4 closes nothing", front.in_front() == self.ids["bar"] and shown(self.ids["bar"])
              and ready == len([m for _t, m in self.ui.heard if m.get("e") == "ready"]) and set(self.ui.family().values()) <= before)
        d.write("cut")
        x, y = self.field()
        d.mouse(x - px(60), y, d.RIGHT_DOWN, d.RIGHT_UP)
        time.sleep(0.8)
        picture("menu-of-the-field")
        d.press("escape")
        time.sleep(0.2)
        d.press("ctrl+a")
        d.press("escape")
        time.sleep(0.3)
        if front.in_front() == self.ids["bar"]:
            d.press("escape")
        check("Escape gives the keyboard back", until(2, self.program.in_front))

    def a_question(self) -> None:
        self.ui.state("confirm")
        self.ui.tell("confirm", id="c1", title="Send this?", detail="“Send” in Mail", note="", kind="send", seconds=None, offer_all=False)
        until(3, lambda: shape_of(self.ids["bar"]).h > px(120))
        time.sleep(0.8)
        picture("card")
        r = shape_of(self.ids["bar"])
        self.ui.heard.clear()
        d.click(r.x + px(312), r.y + r.h - px(39))
        yes = self.ui.wait("answer", 2)
        check("a click on yes arrives, and the program keeps the keyboard", yes and yes["yes"] is True and self.program.in_front(), yes)
        self.ui.tell("close_card", id="c1")
        self.ui.state("idle")
        time.sleep(0.6)

    def dragging(self) -> None:
        c = self.capsule()
        y, x = c.y + px(22), c.x + px(24)
        self.ui.heard.clear()
        d.mouse(x, y, d.LEFT_DOWN)
        for step in range(1, 21):
            d.mouse(x - step * x // 21, y)
            time.sleep(0.02)
        d.mouse(20, y, d.LEFT_UP)
        moved = self.ui.wait("set", 2) or {}
        time.sleep(0.4)
        check("the bar can be dragged to the left end", moved.get("value") == "left" and self.capsule().x <= px(Bar.EDGE) + 1, f"{moved}, {self.capsule()}")
        picture("dragged")
        self.ui.settings()
        time.sleep(0.4)

    def a_click_while_it_glides(self) -> None:
        """It has made room for a drawing and comes back, just when they press. The hand keeps still: that drags nothing."""
        self.ui.tell("show", focus=False)
        until(5, lambda: self.capsule().w > px(50))
        time.sleep(0.4)
        for n in range(3):
            home = self.capsule().x
            self.ui.tell("mark", ops=[{"op": "circle", "x": screen().w / d.scale() / 2, "y": 60, "r": 40, "label": ""}])
            until(3, lambda: abs(self.capsule().x - home) > px(200))
            time.sleep(0.6)
            self.ui.heard.clear()
            self.ui.tell("unmark")
            there, at = self.capsule().x, self.field()
            d.mouse(*at)
            moves = until(6, lambda: self.capsule().x != there)
            d.mouse(*at, d.LEFT_DOWN)
            time.sleep(0.07)
            d.mouse(*at, d.LEFT_UP)
            got = until(2, lambda: front.in_front() == self.ids["bar"])
            check(f"a click on the bar while it glides brings the keyboard, {n + 1}", moves and got and not self.ui.wait("set", 0.3),
                  f"{class_of(front.in_front())}, {self.capsule()}")
            d.press("escape")
            until(2, self.program.in_front)
            time.sleep(0.5)
            self.ui.settings(position="center")

    # ---------------------------------------------------------------- what the driver asks of it

    def aside(self) -> None:
        x, y = self.field()
        self.ui.heard.clear()
        asked = time.monotonic()
        self.ui.tell("aside", n=1, on=True)
        done = self.ui.wait("aside_done", 2)
        self.program.clicks.clear()
        d.click(x, y)
        check("aside lets a click of the AI through the bar", done and until(1, lambda: self.program.clicks), f"answer after {((done or {}).get('at', 0) - asked) * 1000:.1f} ms")
        time.sleep(0.2)
        c = self.capsule()
        check("and the bar looks as before", pixels.alike(colour(c.x + c.w // 2, c.y + px(5)), INK) and self.pale_or_blue(c.x - 2, c.y - 2))
        self.ui.tell("aside", n=2, on=False)
        self.ui.wait("aside_done", 2)
        check("then it takes the mouse again", under(x, y) == self.ids["bar"])
        d.click(x, y)
        until(2, lambda: front.in_front() == self.ids["bar"])
        self.ui.heard.clear()
        self.ui.tell("aside", n=3, on=True)
        self.ui.tell("aside", n=4, on=False)
        done = self.ui.wait("aside_done", 2)
        check("it has given the keyboard back when it answers", done and self.program.in_front(), done)

    # ---------------------------------------------------------------- the drawings

    def drawings(self) -> None:
        grid = screen()
        before = pixels.look(grid, 48, 27)
        self.ui.tell("mark", ops=[{"op": "circle", "x": 300, "y": 500, "r": 70, "label": "here"}, {"op": "arrow", "x": 700, "y": 600, "x2": 560, "y2": 500, "label": "ตรงนี้"}])
        drawn = until(12, lambda: d.orange_in(place(220, 420, 160, 160)) > 60)
        time.sleep(0.6)
        changed = sum(not pixels.alike(a, b) for a, b in zip(before, pixels.look(grid, 48, 27))) / max(1, len(before))
        check("a circle is drawn, and the rest of the screen stays in sight", drawn and changed < 0.12, f"{changed:.1%} has changed")
        picture("drawings")
        self.program.clicks.clear()
        d.click(px(300), px(500))
        check("a click inside the circle reaches the program", until(1, lambda: self.program.clicks))
        check("the taskbar is still in front of the program", under(grid.w // 2, grid.h - 4) != self.program.id)
        catcher = self.ids["others"][0]
        x = shape_of(catcher)
        first = Rect(x.x, x.y, px(26), px(26)) if x.h > px(60) else x
        spots = [(at, py) for py in range(x.y, x.y + x.h, 4) for at in range(x.x, x.x + x.w, 4) if under(at, py) == catcher]
        if check("the small x's take the mouse, and nothing between them does", shown(catcher) and spots and len(spots) * 16 < 4 * px(26) ** 2, f"{x}, {len(spots) * 16} px"):
            d.mouse(*min(spots, key=lambda s: abs(s[0] - first.x - px(13)) + abs(s[1] - first.y - px(13))) if x.h > px(60) else spots[len(spots) // 4])
            time.sleep(0.4)
            picture("on-the-small-x")
            for _ in range(2):
                spots = [(at, py) for py in range(x.y, x.y + x.h, 4) for at in range(x.x, x.x + x.w, 4) if under(at, py) == catcher]
                if spots:
                    top = min(py for _at, py in spots)
                    group = [(at, py) for at, py in spots if py < top + px(26)]
                    left = min(at for at, _py in group)
                    group = [(at, py) for at, py in group if at < left + px(26)]
                    d.click(*(sum(v) / len(v) for v in zip(*group)))
                    time.sleep(0.5)
            check("they remove the drawings", until(3, lambda: not shown(self.ids["overlay"])), first)
        check("nothing of this took the keyboard", self.program.in_front())
        self.ui.tell("unmark")

    def above_a_menu(self) -> None:
        """A ring around a line of an open menu: the menu came first."""
        d.mouse(px(200), screen().h - 10, d.RIGHT_DOWN, d.RIGHT_UP)         # the taskbar's own menu
        time.sleep(1.2)
        self.ui.tell("mark", ops=[{"op": "circle", "x": 200, "y": screen().h / d.scale() - 60, "r": 60, "label": ""}])
        time.sleep(1.2)
        picture("above-a-menu")
        note("above the menu of the taskbar", f"{d.orange_in(Rect(px(130), screen().h - px(130), px(140), px(130)))} of 6400 places are orange")
        self.ui.tell("unmark")
        d.press("escape")
        time.sleep(0.4)
        self.program.come()

    def the_pointer_of_the_ai(self) -> None:
        self.ui.state("acting", "Click Send", "3")
        self.ui.tell("pointer", x=500, y=450, kind="click", label="")
        for step in range(20):
            d.mouse(px(300 + step * 10), px(350 + step * 5))
            time.sleep(0.016)
        d.mouse(px(500), px(450))
        check("the arrowhead of the AI follows the pointer", until(2, lambda: d.orange_in(place(500, 450, 50, 50)) > 20))
        picture("the-ai-at-work")
        c = self.capsule()
        sign = Rect(c.x + px(6), c.y + px(6), px(32), px(32))
        pictures = []
        for _ in range(8):
            pictures.append(tuple(pixels.look(sign, sign.w, sign.h)))
            time.sleep(0.1)
        check("our mark sways while the AI works", len(set(pictures)) > 2, f"{len(set(pictures))} different pictures of 8")
        self.ui.state("idle")
        check("and everything goes when it is done", until(3, lambda: not shown(self.ids["overlay"])))

    # ---------------------------------------------------------------- the settings, the icon

    def the_settings(self) -> None:
        lines = len(self.ui.log)
        self.ui.settings(open=True)
        check("the settings come to the front", until(5, lambda: front.in_front() == self.ids["settings"]), self.ui.way(lines))
        time.sleep(1.8)
        picture("settings")
        d.press("alt+f4")
        check("Alt+F4 closes them, and the program is in front again", until(2, lambda: not shown(self.ids["settings"])) and until(2, self.program.in_front))

    def a_new_shortcut(self) -> None:
        self.ui.settings(open=True, language="en")
        until(5, lambda: front.in_front() == self.ids["settings"])
        time.sleep(1.5)
        r = w.RECT()
        w.GetWindowRect(self.ids["settings"], w.C.byref(r))
        self.ui.heard.clear()
        found = None
        for y in range(r.top + px(90), r.bottom - px(20), px(24)):                  # the row with the keys is the one that begins to listen
            d.click(r.right - px(90), y)
            if (m := self.ui.wait("recording", 0.25)) and m["on"]:
                found = y
                break
        if check("a click on the shortcut begins to listen", found, found):
            time.sleep(0.3)
            d.press("win+shift+k")
            m = self.ui.wait("set", 2) or {}
            check("the next keys are the new one, and start nothing in Windows", m.get("value") == "super+shift+k" and front.in_front() == self.ids["settings"], m)
            time.sleep(0.6)
            picture("new-shortcut")
            d.click(r.right - px(90), found)
            self.ui.wait("recording", 2)
            time.sleep(0.2)
            d.press("win+e")
            time.sleep(0.8)
            picture("shortcut-in-use")
            check("Win+E is refused, and opens no Explorer", not (self.ui.wait("set", 0.3)) and front.in_front() == self.ids["settings"])
            d.press("escape")
            time.sleep(0.3)
        d.press("alt+f4")
        until(2, lambda: not shown(self.ids["settings"]))
        self.ui.settings()

    def the_icon(self) -> None:
        """A person looks for it beside the clock, or behind the small arrow, where Windows 11 puts it."""
        if not until(3, self._icon):                            # Windows 10 only says where it is when it can be seen
            self._open_the_arrow()
        at = until(3, self._icon)                               # the windows may change their order while we go through them
        if not check("our icon is beside the clock, or behind the small arrow", at, at):
            return
        d.click(at.x + at.w // 2, at.y + at.h // 2)
        time.sleep(1)
        if not self.ui.wait("wanted", 1):                       # that was the arrow
            picture("behind-the-arrow")
            at = until(3, self._icon)
            d.click(at.x + at.w // 2, at.y + at.h // 2)
            check("a click on it wants the bar", self.ui.wait("wanted", 2), at)
        else:
            check("a click on it wants the bar", True, at)
        d.mouse(at.x + at.w // 2, at.y + at.h // 2, d.RIGHT_DOWN, d.RIGHT_UP)
        time.sleep(1)
        picture("menu-of-the-icon")
        self.ui.heard.clear()
        d.press("down")
        d.press("down")
        d.press("enter")
        check("its menu opens the settings", self.ui.wait("open_settings", 2))
        self.program.come()

    @staticmethod
    def _open_the_arrow() -> None:
        find, r = w.C.WinDLL("user32").FindWindowExW, w.RECT()
        find.argtypes, find.restype = [w.C.c_void_p, w.C.c_void_p, w.C.c_wchar_p, w.C.c_wchar_p], w.C.c_void_p
        w.GetWindowRect(find(find(find(None, None, "Shell_TrayWnd", None), None, "TrayNotifyWnd", None), None, "Button", None), w.C.byref(r))
        d.click((r.left + r.right) / 2, (r.top + r.bottom) / 2)
        time.sleep(1)
        picture("behind-the-arrow")

    def _icon(self) -> Rect | None:
        class Which(w.C.Structure):                             # NOTIFYICONIDENTIFIER
            _fields_ = [("cbSize", w.C.c_uint32), ("hWnd", w.C.c_void_p), ("uID", w.C.c_uint32), ("guidItem", w.GUID)]
        where, r, h = w.C.WinDLL("shell32").Shell_NotifyIconGetRect, w.RECT(), d.more.GetTopWindow(None)
        while h:
            its = w.C.c_uint32()
            w.GetWindowThreadProcessId(h, w.C.byref(its))
            if its.value == self.ui.process.pid and not where(w.C.byref(Which(w.C.sizeof(Which), h, 1)), w.C.byref(r)):
                return Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)
            h = w.GetWindow(h, w.GW_HWNDNEXT)
        return None

    # ---------------------------------------------------------------- everywhere, and until the end

    def on_every_desktop(self) -> None:
        """Win+D, and another virtual desktop."""
        self.ui.tell("show", focus=False)
        until(2, lambda: shown(self.ids["bar"]))
        time.sleep(0.4)
        c = self.capsule()
        there = lambda: pixels.alike(colour(c.x + c.w // 2, c.y + px(5)), INK)      # noqa: E731
        d.press("win+d")
        time.sleep(1.2)
        check("Win+D leaves the bar where it is", there())
        picture("win-d")
        d.press("win+d")
        time.sleep(1)
        d.press("win+ctrl+d")
        time.sleep(1.5)
        new = not self.program.in_front()
        picture("another-desktop")
        check("the bar is on another virtual desktop too", there(), "" if new else "no new desktop came")
        d.press("win+ctrl+f4")
        time.sleep(1.5)
        self.program.come()

    def another_resolution(self) -> None:
        class DEVMODEW(w.C.Structure):
            _fields_ = [("a", w.C.c_uint16 * 34), ("dmSize", w.C.c_uint16), ("dmDriverExtra", w.C.c_uint16), ("dmFields", w.C.c_uint32), ("b", w.C.c_byte * 16), ("c", w.C.c_uint16 * 5),
                        ("d", w.C.c_uint16 * 32), ("dmLogPixels", w.C.c_uint16), ("dmBitsPerPel", w.C.c_uint32), ("dmPelsWidth", w.C.c_uint32), ("dmPelsHeight", w.C.c_uint32),
                        ("e", w.C.c_uint32 * 10)]
        if d.scale() != 1:
            return note("another resolution", "only tried at 100 %")
        change = w.C.WinDLL("user32").ChangeDisplaySettingsW
        mode = DEVMODEW(dmSize=w.C.sizeof(DEVMODEW), dmFields=0x180000, dmPelsWidth=1280, dmPelsHeight=720)
        if change(w.C.byref(mode), 0):
            return note("another resolution", "this machine does not take 1280x720")
        until(3, lambda: screen().w == 1280)
        time.sleep(1.2)
        c = self.capsule()
        check("with another resolution the bar is in the middle again", abs(c.x + c.w / 2 - 640) <= 2, c)
        self.ui.tell("mark", ops=[{"op": "circle", "x": 1150, "y": 600, "r": 60, "label": "corner"}])
        check("and the drawings reach the new corner", until(5, lambda: d.orange_in(place(1080, 530, 140, 140)) > 60))
        picture("another-resolution")
        self.ui.tell("unmark")
        change(None, 0)
        time.sleep(1.5)

    def it_costs_nothing(self) -> None:
        def used() -> float:
            total = 0
            for pid in (self.ui.process.pid, *self.ui.family()):
                handle = win_processes.k.OpenProcess(win_processes.QUERY, False, pid)
                times = (w.C.c_uint64 * 4)()
                win_processes.k.GetProcessTimes(handle, *(w.C.addressof(times) + 8 * i for i in range(4)))
                win_processes.k.CloseHandle(handle)
                total += times[2] + times[3]
            return total / 1e7
        time.sleep(2)
        before = used()
        time.sleep(5)
        note("the bar stands still", f"{(used() - before) / 5 * 100:.1f} % of a processor")

    def a_page_that_dies_comes_back(self) -> None:
        family = self.ui.family()
        renderers = [p for p, name in family.items() if name == "msedgewebview2.exe" and "--type=renderer" in command_line(p)]
        for p in renderers:
            d.end(p)
        c = self.capsule()
        check("a page whose process was killed comes back", renderers and until(1, lambda: any("process ended" in line for line in self.ui.log))
              and until(10, lambda: shape_of(self.ids["bar"]).w > px(50) and pixels.alike(colour(c.x + c.w // 2, c.y + px(5)), INK)) and self.ui.process.poll() is None, len(renderers))
        time.sleep(1)
        picture("after-the-page-had-died")
        self.ui.tell("mark", ops=[{"op": "circle", "x": 300, "y": 500, "r": 70, "label": ""}])
        check("and so do the drawings", until(6, lambda: d.orange_in(place(220, 420, 160, 160)) > 60))
        self.ui.tell("unmark")

    def without_the_browser_it_leaves(self) -> None:
        browser = next((p for p, name in self.ui.family().items() if name == "msedgewebview2.exe" and "--type=" not in command_line(p)), 0)
        d.end(browser)
        check("the ui leaves when the browser has gone, so that the core starts it again", until(8, lambda: self.ui.process.poll() is not None), self.ui.process.poll())


def class_of(h: int) -> str:
    name = w.C.create_unicode_buffer(256)
    w.GetClassNameW(h, name, 256)
    return name.value


def command_line(pid: int) -> str:
    try:
        return " ".join(psutil.Process(pid).cmdline())
    except psutil.Error:
        return ""


def leaving() -> None:
    ui = Ui()
    ready = ui.wait("ready", 60)
    note("a second start takes", f"{((ready or {}).get('at', 0) - ui.start) * 1000:.0f} ms")
    family = ui.family()
    ui.process.stdin.close()
    check("the ui leaves when the core has gone", until(4, lambda: ui.process.poll() is not None), ui.process.poll())
    check("and leaves nothing behind", until(8, lambda: not d.alive(family)), d.alive(family))


def main() -> int:
    d.make_ready()
    program = d.Program()
    check("this is a desktop on which one can work", program.come() and pixels.alike(colour(60, screen().h // 2), d.PALE), colour(60, screen().h // 2))
    ui = Ui()
    ready = ui.wait("ready", 60)
    if not check("the page of the bar is there", ready, f"{((ready or {}).get('at', 0) - ui.start) * 1000:.0f} ms"):
        print("\n".join(ui.log), flush=True)
        return 1
    ui.fill()
    look = Look(program, ui, ready)
    check("one can see through the drawings", until(15, lambda: any("see through the drawings" in line for line in ui.log)))
    parts = (look.the_bar_is_there_and_only_where_it_shows_something, look.its_buttons_take_no_keyboard, look.the_text_field_takes_it_and_gives_it_back,
             look.whose_microphone_it_is, look.the_shortcut_opens_it_ready_to_type, look.nothing_of_a_web_browser, look.a_question, look.dragging,
             look.a_click_while_it_glides, look.aside, look.drawings, look.above_a_menu, look.the_pointer_of_the_ai, look.the_settings, look.a_new_shortcut,
             look.the_icon, look.on_every_desktop, look.another_resolution, look.it_costs_nothing,
             look.a_page_that_dies_comes_back, look.without_the_browser_it_leaves, leaving)
    for part in [p for p in parts if p.__name__ in sys.argv[1:]] or parts:
        print(f"---   {part.__name__.replace('_', ' ')}", flush=True)
        try:
            part()
        except Exception:                   # one broken question must not hide the others
            check(part.__name__, False, traceback.format_exc())
        if not program.in_front():
            program.come()
    print("\n--- what the ui has written\n" + "\n".join(ui.log), flush=True)
    print(f"\n{len(d.failed)} failed" + "".join(f"\n  - {x}" for x in d.failed), flush=True)
    return 1 if d.failed else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
