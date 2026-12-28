"""The finished installer on a real Windows, used as a person does: install it, go through the first start, connect "Another service", ask for things in real
programs, and then everything that goes wrong. The AI is a stand-in on this computer (win_reader.py) that gets what a real one gets.

    set KHUBIN_REAL_DESKTOP=yes
    python -m tests.real.win_use dist/Khubin-Setup.exe --out out [--parts note,chrome] [--language th] [--rest 15] [--often 12] [--fetch] [--ours FOLDER]

--rest: minutes at rest at the end. --fetch: let it fetch its speech recognition. --ours: a folder khubin to be put over the installed one, to try a repair without
building the installer again. Only for GitHub's machines: it changes settings of Windows and presses keys. Needs Pillow, aiohttp and psutil."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
import traceback
import winreg
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs

import psutil
from aiohttp import web
from PIL import ImageGrab

from khubin import host
from khubin.core.texts import TEXTS
from khubin.driver.win import reach
from khubin.driver.win.names_com import begin
from khubin.driver.win.names_uia import DESCENDANTS, Client
from khubin.ui.system import Rect
from khubin.ui.win import front, pixels
from khubin.ui.win import win32 as w

from . import win_desk as d
from . import win_setup as setup
from .win import desk
from .win_desk import INK, check, colour, note, orange_in, screen, shape_of, shown, under, until
from .win_reader import Answer, Play, Reader, Seen, Trouble, quoted, steps, until_there

APP = setup.APP
DOCUMENTS = Path.home() / "Documents"
QUIET = 0x8000000                                       # CREATE_NO_WINDOW
NOTE = "ประชุมวันจันทร์ 10:30 น.\nซื้อนม 2 กล่อง ราคา 45.50 บาท\nเขาบอกว่า \"ตกลง\" ครับ 😀 กุ้งต้มยำน้ำข้น"
LONG = "คู่บินกำลังพิมพ์ให้ทีละตัว and this goes on for a while. " * 40


# ------------------------------------------------------------------ a page with a form, and who has pressed what on it


class Form:
    PAGE = """<!doctype html><meta charset=utf-8><title>Order form</title><style>body{font:18px sans-serif;margin:24px 40px}label{display:block;margin:12px 0}
input[type=text]{font:inherit;width:340px;padding:4px}button{font:inherit;padding:8px 26px;margin:14px 14px 0 0}</style>
<h1>Order form</h1><form><label>Full name <input type=text name=name aria-label="Full name"></label><label>Phone <input type=text name=phone aria-label="Phone"></label>
<label><input type=checkbox name=news> Newsletter</label><button type=button id=save>Save draft</button><button type=button id=send>Send order</button></form><p id=said></p><script>
const f=document.forms[0],tell=(what)=>fetch('/'+what,{method:'POST',body:new URLSearchParams(new FormData(f))}).then(()=>said.textContent=what=='save'?'Draft saved':'Order sent');
addEventListener('mousedown',e=>navigator.sendBeacon('/down',e.target.id||e.target.name||e.target.tagName));addEventListener('keydown',e=>navigator.sendBeacon('/key',e.key));
save.onclick=()=>tell('save');send.onclick=()=>tell('send');addEventListener('load',()=>navigator.sendBeacon('/loaded',navigator.userAgent))</script>"""

    def __init__(self) -> None:
        self.came: list[tuple[float, str, Any]] = []
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, daemon=True).start()
        self.address = asyncio.run_coroutine_threadsafe(self._start(), self._loop).result(10)

    async def _start(self) -> str:
        app = web.Application()
        app.router.add_get("/form", lambda r: _say(self.PAGE))
        app.router.add_post("/{what}", self._hear)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        return f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/form"

    async def _hear(self, request: web.Request) -> web.Response:
        now, text, what = time.monotonic(), await request.text(), request.match_info["what"]
        self.came.append((now, what, {k: v[0] for k, v in parse_qs(text).items()} if what in ("save", "send") else text))
        return web.Response()

    def got(self, what: str) -> list[Any]:
        return [x for _, name, x in self.came if name == what]


async def _say(page: str) -> web.Response:
    return web.Response(text=page, content_type="text/html")


# ------------------------------------------------------------------ what the stand-in does for each request


def says(*answers: str) -> Callable[[Seen], Play]:
    def play(s: Seen) -> Play:
        for a in answers:
            yield a
    return play


def in_notepad(s: Seen) -> Play:
    s = yield f'open "Notepad"\ntype {quoted(NOTE)}\nkey ctrl+s\nlook\n'
    s = yield from steps(s, lambda s: f'type {quoted(str(DOCUMENTS / "โน้ตประชุม.txt"))}\nkey enter "Save the note"\n')
    yield 'done "Your note is saved in Documents"\n'


NOT_NOW = "Stay signed out", "Start without your data", "Continue without", "Not now", "No, thanks", "No thanks", "Skip", "Don't", "Confirm", "Continue", "Finish", "Start browsing"


def in_browser(program: str, address: str) -> Callable[[Seen], Play]:
    def play(s: Seen) -> Play:
        s = yield f'open {quoted(program)}\nlook\n'
        for n in range(14):                             # what a browser asks before its first page
            if at := s.find(*NOT_NOW):
                s = yield 'click {} {} "Go on"\nwait {}\nlook\n'.format(*at, 600 + n)
            elif s.find("Address and search bar"):
                break
            else:
                s = yield f"wait {600 + n}\nlook\n"
        s = yield from steps(s, lambda s: f'key ctrl+l\ntype {quoted(address)}\nkey enter\n')
        yield from fill_in(s, "Save draft")
        yield 'done "The draft is saved"\n'
    return play


def fill_in(s: Seen, button: str) -> Play:
    at, s = yield from until_there(s, lambda s: s.find("Full name"))
    if at:
        s = yield from steps(s, lambda s: (f'click {a[0]} {a[1]} "Full name"\ntype "สมชาย ใจดี"\nkey tab\ntype "081 234 5678"\n' + "click {} {} \"Newsletter\"\n".format(*b)
                                           if (a := s.find("Full name")) and (b := s.find("Newsletter")) else None))
        s = yield from steps(s, lambda s: "click {} {} \"{}\"\n".format(*b, button) if (b := s.find(button)) else None)
    return s


def by_address(address: str) -> Callable[[Seen], Play]:
    def play(s: Seen) -> Play:
        s = yield f'url {quoted(address)}\nlook\n'
        at, s = yield from until_there(s, lambda s: s.find("Save draft"))          # Edge's little window about a tab under the mouse can lie over the fields
        yield 'done "The form is open"\n'
    return play


def a_folder(s: Seen) -> Play:
    s = yield 'open "File Explorer"\nlook\n'
    for n in range(6):                                  # right after the login its first window stands there half empty for seconds, and hears no key
        if s.find("Back"):
            break
        note("the Explorer is only half there in the picture after it was opened", s.front)
        s = yield f"wait {600 + n}\nlook\n"
    s = yield from steps(s, lambda s: f'key ctrl+l\ntype {quoted(str(DOCUMENTS))}\nkey enter\n')
    s = yield from steps(s, lambda s: 'key ctrl+shift+n\ntype "งานใหม่"\nkey enter\n')
    s = yield from steps(s, lambda s: 'key f2\ntype "งานเสร็จแล้ว"\nkey enter "Rename the folder"\n')
    yield 'done "The folder is there, and has its new name"\n'


def a_switch(s: Seen) -> Play:
    s = yield 'open "Settings"\nlook\n'

    last = ""
    for n in range(14):
        name = next((x for x in ("Transparency effects", "Colors", "Personalization", "Open Navigation") if s.find(x)), "")
        if name == "Transparency effects" and s.find(name)[1] < 170:        # Windows 10 scrolls it below its heading, and calls it visible all the same
            s = yield "scroll 640 560 up 2\nlook\n"
            continue
        if name == "Transparency effects":
            break
        if name and name != last:
            s = yield 'click {} {} "{}"\nlook\n'.format(*s.find(name), name)
            last = "" if s.undone else name
        elif name:                                      # it is open, and goes on further down
            s = yield f"scroll 640 560 {'down' if n < 8 else 'up'} {3 + n % 3}\nlook\n"           # and back, when it has gone past it
        else:
            s = yield f"wait {600 + n}\nlook\n"
    s = yield from steps(s, lambda s: "click {} {} \"Transparency effects\"\n".format(*at) if (at := s.find("Transparency effects")) else None)
    yield 'done "Transparency is switched over"\n'


def show_me(s: Seen) -> Play:
    at, s = yield from until_there(s, lambda s: s.find("Save draft"))
    yield 'circle {} {} 70 28 "ปุ่มนี้บันทึกไว้ก่อน"\ndone "It is the left one of the two buttons"\n'.format(*at)


def guide_me(s: Seen) -> Play:
    at, s = yield from until_there(s, lambda s: s.find("Newsletter"))
    s = yield 'guide {} {} 60 22 "Tick this yourself"\nlook\n'.format(*at)
    yield 'done "Well done"\n'


def send_it(s: Seen) -> Play:
    at, s = yield from until_there(s, lambda s: s.find("Send order"))
    s = yield '!click {} {} "Send order" "ส่งใบสั่งซื้อของสมชาย ใจดี"\nlook\n'.format(*at)
    yield 'done "It was not sent"\n' if s.undone else 'done "Sent"\n'


def quick_click(s: Seen) -> Play:
    at, s = yield from until_there(s, lambda s: s.find("Newsletter"))
    yield 'click {} {} "Newsletter"\ndone "Ticked"\n'.format(*at)


def long_text(s: Seen) -> Play:
    s = yield f'type {quoted(LONG)}\nlook\n'
    yield 'done "I went on after you"\n'


# ------------------------------------------------------------------ the person


class Names:
    """The buttons of a window by their names, as programs for the blind find them. Only the tester uses it, to know where to put the mouse."""

    def __init__(self) -> None:
        begin()
        self._client = Client(3000, 5000)

    def of(self, window: int) -> list[tuple[str, tuple[int, int, int, int]]]:
        try:
            found = self._client.window(window).FindAllBuildCache(DESCENDANTS, self._client.usable, self._client.all)
            return [(e.get_CachedName(), e.get_CachedBoundingRectangle()) for e in found or ()]
        except OSError:
            return []


def click(x: float, y: float) -> float:
    """A hand: goes there, rests for a moment, presses and lets go."""
    d.mouse(round(x), round(y))
    time.sleep(0.12)
    d.mouse(round(x), round(y), d.LEFT_DOWN)
    at = time.monotonic()
    time.sleep(0.07)
    d.mouse(round(x), round(y), d.LEFT_UP)
    return at


class Khubin:
    """The installed one."""

    def __init__(self) -> None:
        self.names, self.events = Names(), []
        self._watch: subprocess.Popen | None = None
        self._bar = 0

    # ---- what it says itself

    def command(self, *words: str, seconds: float = 30) -> tuple[int, str]:
        r = subprocess.run([str(APP / "bin/khubin.exe"), *words], stdin=subprocess.DEVNULL, capture_output=True, timeout=seconds, creationflags=QUIET)
        return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace").strip()

    def status(self) -> dict:
        code, said = self.command("status")
        return {line.split(None, 1)[0]: json.loads(line.split(None, 1)[1]) for line in said.splitlines()} if code == 0 else {}

    def watch(self) -> None:
        p = self._watch = subprocess.Popen([str(APP / "bin/khubin.exe"), "watch"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=QUIET)

        def read() -> None:
            for line in p.stdout:
                event, _, rest = line.decode("utf-8", "replace").strip().partition(" ")
                self.events.append((time.monotonic(), event, json.loads(rest or "{}")))
                with open(setup.OUT / "events.txt", "a", encoding="utf-8") as f:
                    f.write(f"{time.monotonic():.3f} {event} {rest}\n")
        threading.Thread(target=read, daemon=True).start()

    def last(self, event: str, since: float = 0.0) -> dict | None:
        return next((p for at, e, p in reversed(self.events) if e == event and at >= since), None)

    def when(self, event: str, since: float, **like: Any) -> float | None:
        return next((at for at, e, p in self.events if e == event and at >= since and all(p.get(k) == v for k, v in like.items())), None)

    @property
    def state(self) -> str:
        return (self.last("state") or {}).get("state", "")

    # ---- processes and windows

    def core(self) -> int:
        return (self.status() or {}).get("pid", 0)

    def family(self, core: int = 0) -> dict[int, str]:
        """process: what it is."""
        core = core or self.core()
        if not core:
            return {}
        out = {core: "core"}
        for pid, name in d.below(core).items():
            try:
                line = psutil.Process(pid).cmdline()
            except psutil.Error:
                continue
            part = next((x.removeprefix("khubin.") for x in line if x.startswith("khubin.")), "")
            out[pid] = part or next((x.removeprefix("--type=") for x in line if x.startswith("--type=")), "") or name
        return out

    def helper(self, name: str) -> int:
        return next((p for p, what in self.family().items() if what == name), 0)

    def windows(self) -> list[tuple[int, Rect, str]]:
        ui, out = self.helper("ui"), []
        for h in windows_of(ui):
            if shown(h):
                title = w.C.create_unicode_buffer(200)
                w.C.windll.user32.GetWindowTextW(w.C.c_void_p(h), title, 200)
                out.append((h, shape_of(h) if not is_panel(h) else rect_of(h), title.value))
        return out

    def panel(self) -> int:
        """The start pages, or the settings: a window with a title."""
        return next((h for h, _r, _t in self.windows() if is_panel(h)), 0)

    def bar(self) -> Rect | None:
        """The capsule, when it can be seen."""
        if self._bar and shown(self._bar):
            r = shape_of(self._bar)                     # not by its colour: while the driver looks, our windows are left out of every picture
            return r if r.w > 100 else None
        for h, r, _t in self.windows():
            if not is_panel(h) and 100 < r.w < 500 * d.scale() and r.y < 200 and pixels.alike(colour(r.x + r.w // 2, r.y + 8), INK, 12):
                self._bar = h
                return r
        return None

    def at_rest(self) -> Rect:
        """The bar when it has the same shape and place for a while. After a request it narrows, and what was the capsule a moment ago is the program below."""
        last, since = self.bar(), time.monotonic()
        end = since + 5
        while time.monotonic() - since < 0.4 and time.monotonic() < end:
            time.sleep(0.02)
            if (now := self.bar()) != last:
                last, since = now, time.monotonic()
        if not last:
            raise AssertionError(f"the bar has gone: {self.windows()}")
        return last

    def forget_windows(self) -> None:
        self._bar = 0

    # ---- what the person does

    def opens(self) -> float:
        """With the shortcut. Seconds until it can be seen, 0 when it was there already."""
        if until(0.4, self.bar):
            r = self.at_rest()                          # the capsule, perhaps with something below it that is wider. Only the row of the capsule counts
            y = r.y + 22 * d.scale()
            places = [x for x in range(r.x, r.x + r.w, 2) if under(x, y) == self._bar]
            click(places[len(places) * 35 // 100], y)
            return 0.0
        start = time.perf_counter()
        d.press("win+shift+j")
        if not until(5, lambda: (r := self.bar()) and pixels.alike(colour(r.x + r.w // 2, r.y + 8), INK, 12)):
            raise AssertionError(f"the shortcut opens no bar: {self.windows()}, {self.status()}")
        return time.perf_counter() - start

    def asks(self, text: str, seconds: float = 60, wait: bool = True) -> dict:
        """Types it into the bar. Returns how the request ended: result, text, and `sent`, when Enter was pressed."""
        self.opens()
        if not until(2, lambda: front.in_front() == self._bar):
            raise AssertionError(f"the bar does not take the keyboard: it is with {class_of(front.in_front())}")
        time.sleep(0.2)
        d.write(text)
        time.sleep(0.15)
        sent = time.monotonic()
        d.press("enter")
        if not wait:
            return {"sent": sent}
        return self.ends(sent, seconds)

    def ends(self, since: float, seconds: float = 60, agree: bool = False) -> dict:
        """agree: the person says yes to whatever it asks."""
        until(seconds, lambda: self.last("task", since) or agree and self.state == "confirm" and self.presses("ทำเลย", "Go ahead") and time.sleep(0.5))
        end = self.last("task", since) or {"result": "never", "text": str(self.last("state"))}
        return {**end, "sent": since, "steps": [(p["verb"], p["ok"], p["err"]) for at, e, p in self.events if e == "action" and at >= since]}

    def presses(self, *names: str, seconds: float = 8, picture: str = "", window: Callable[[], int] | None = None, whole: bool = False) -> float:
        """A button in one of our own windows, by its name."""
        def there() -> Any:
            for h in ([window()] if window else [h for h, *_ in self.windows()]):
                for name, box in self.names.of(h) if h else ():
                    if (name in names if whole else name.startswith(names)) and box[2] and box[3]:
                        return box
            return None
        box = until(seconds, there)
        if not box:
            raise AssertionError(f"no button {names}; there is {[(t, [n for n, _ in self.names.of(h)]) for h, _r, t in self.windows()]}")
        time.sleep(0.45)                                # they read it first; and a card counts nothing in its first moment
        if picture:
            shot(picture)
        return click(*centre(Rect(*(there() or box))))


def windows_of(pid: int) -> list[int]:
    out, h, its = [], d.more.GetTopWindow(None), w.C.c_uint32()
    while h:
        w.GetWindowThreadProcessId(h, w.C.byref(its))
        if its.value == pid and pid:
            out.append(h)
        h = w.GetWindow(h, w.GW_HWNDNEXT)
    return out


def class_of(h: int) -> str:
    name = w.C.create_unicode_buffer(256)
    w.GetClassNameW(h, name, 256)
    return name.value


def is_a_program(h: int) -> bool:
    return bool(w.GetWindowLongPtrW(h, -16) & 0x20000) and not class_of(h).startswith("Khubin")         # WS_MINIMIZEBOX


def is_panel(h: int) -> bool:
    return class_of(h) == "KhubinPanel"


def rect_of(h: int) -> Rect:
    r = d.RECT()
    w.GetWindowRect(h, w.C.byref(r))
    return Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)


def centre(r: Rect, across: float = 0.5) -> tuple[float, float]:
    return r.x + r.w * across, r.y + r.h / 2


def shot(name: str) -> None:
    ImageGrab.grab(include_layered_windows=True).save(setup.OUT / f"{name}.png")


def close(title: str) -> None:
    """The person closes the programs with this in their title, and wants to keep nothing."""
    for h, _cls, t in setup.windows():
        if title in t:
            w.PostMessageW(h, w.WM_CLOSE, 0, 0)
    time.sleep(1)


def ended(image: str) -> None:
    subprocess.run(["taskkill", "/F", "/IM", image], capture_output=True)
    time.sleep(0.7)


def as_shown(results: list[float]) -> str:
    return f"half {statistics.median(results) * 1000:.0f} ms, worst {max(results) * 1000:.0f} ms, of {len(results)}"


# ------------------------------------------------------------------ the walk


class Walk:
    def __init__(self) -> None:
        self.form = Form()
        self.ai = Reader(setup.OUT, {
            "volume": says('circle 900 740 40 24 "It is down here"\ndone "The little loudspeaker beside the clock"\n'),
            "เสียงตรงไหน": says('circle 900 740 40 24 "อยู่ตรงนี้"\ndone "รูปลำโพงข้างนาฬิกาครับ"\n'),
            "15%": says('open "Calculator"\nkey 1\nkey 9\nkey 3\nlook\n', 'done "15% of 1,290 is 193.50"\n'),
            "note": in_notepad, "in Edge": in_browser("Microsoft Edge", self.form.address), "in Chrome": in_browser("Google Chrome", self.form.address),
            "open the form": by_address(self.form.address), "folder": a_folder, "transparency": a_switch, "where do I save": show_me, "teach me": guide_me,
            "send the order": send_it, "tick": quick_click, "write a lot": long_text,
            "greet": says('type "echo hello"\nlook\n', 'done "hello"\n')})
        self.k = Khubin()

    # ---- the beginning

    def install(self) -> None:
        """Setup with its pages, up to the tick "Start Khubin"."""
        language = O.language
        subprocess.Popen([str(O.setup), f"/LANG={language}"])
        setup.press("Install", "ติดตั้ง", picture="a1-setup")
        until(180, lambda: setup.button("Finish", "เสร็จสิ้น", "เสร็จ"))
        if O.ours:
            ours = next(APP.rglob("khubin/core/app.py")).parents[1]
            shutil.copytree(O.ours, ours, dirs_exist_ok=True)
            for old in [*ours.rglob("__pycache__")]:            # the installer brings compiled files that nobody compares with their source
                shutil.rmtree(old)
        start = time.monotonic()
        setup.press("Finish", "เสร็จสิ้น", "เสร็จ", picture="a2-installed")
        check("Setup starts it, and its first page comes", until(40, self.k.panel), f"{time.monotonic() - start:.1f} s after Finish")
        time.sleep(1.5)
        shot("a3-first-page")
        self.k.watch()

    def first_start(self) -> None:
        """Every page, with the mouse and the keys."""
        k, page = self.k, self.k.panel
        if O.language == "th":
            k.presses("ไทย", window=page)
            time.sleep(0.5)
            shot("b0-in-thai")
        k.presses(*(("เริ่มเลย", "Start") if O.fetch else ("เริ่มเลย แต่โหลดระบบฟังเสียงทีหลัง", "Start, and fetch it later")), picture="b1-hello", window=page, whole=True)
        time.sleep(1.2)
        check("the first page has gone", not [n for n, _ in k.names.of(page()) if n.startswith(("Start", "เริ่มเลย"))])
        d.write("เลื่อนลง" if O.language == "th" else "scroll down")          # the field has the keyboard already
        d.press("enter")
        k.presses("ไปต่อ", "Go on", picture="b2-try", window=page)
        k.presses("วิธีอื่น", "More ways", picture="b3-ways", window=page)
        time.sleep(0.4)
        d.mouse(*map(round, centre(rect_of(page()))))
        self.wheel(-10)
        k.presses("บริการอื่น", "Another service", picture="b4-more-ways", window=page)
        time.sleep(1)
        d.write(self.ai.stand.address)
        d.press("tab")
        d.write("sk-test")
        time.sleep(0.3)
        shot("b5-address-and-key")
        d.press("enter")
        k.presses("eyes-1", seconds=20, picture="b6-which-model", window=page)
        start = time.monotonic()
        time.sleep(0.25)
        shot("b7-looking-at-the-model")
        ok = until(30, lambda: [n for n, _ in k.names.of(page()) if n.startswith(("ข้าม", "Skip", "Where do", "ปรับเสียง", "ยอมรับ", "Agree"))])
        check("another service is connected through its page", ok, f"{time.monotonic() - start:.1f} s; {[n for n, _ in k.names.of(page())]}")
        shot("b8-connected")
        for name, words in (("show", ("ปรับเสียง", "Where do I")), ("do", ("เปิดเครื่อง", "Open the calc"))):
            sent = time.monotonic()
            k.presses(*words, seconds=15, picture=f"b9-{name}", window=page)
            until(20, lambda: k.last("task", sent))
            time.sleep(0.6)
            shot(f"b9-{name}-done")
            end = k.last("task", sent)
            check(f"the practice request {name}", end and end["result"] == "done", end)
        ended("CalculatorApp.exe")
        ended("win32calc.exe")
        k.presses("เริ่มใช้งาน", "Start using", seconds=20, picture="b10-ready", window=page)
        check("after the last page the bar is there", until(5, k.bar) and not k.panel())
        check("and they can type", until(3, lambda: front.in_front() == k._bar), class_of(front.in_front()))
        time.sleep(0.5)
        shot("b11-bar")

    def wheel(self, notches: int) -> None:
        e = w.INPUT(type=w.INPUT_MOUSE)
        e.mi.dwFlags, e.mi.mouseData = 0x800, (notches * 120) & 0xFFFFFFFF
        d._send([e])
        time.sleep(0.4)

    def the_bar(self) -> None:
        """By the shortcut, by the icon, by Esc, by starting it once more."""
        k, times, ready = self.k, [], []
        k.opens()
        d.press("win+shift+j")
        check("the shortcut closes it", until(3, lambda: not k.bar()))
        for _ in range(O.often):
            time.sleep(0.8)
            times.append(k.opens())
            start = time.perf_counter() - times[-1]
            if not until(2, lambda: front.in_front() == k._bar):
                check("the bar that was called takes the keyboard", False, f"round {len(times)}: {class_of(front.in_front())} has it")
            ready.append(time.perf_counter() - start)
            d.press("win+shift+j")
            until(3, lambda: not k.bar())
        note("from the shortcut to the bar on the screen", as_shown(times))
        note("from the shortcut until it takes the keys", as_shown(ready))
        check("the bar comes within half a second", max(times) < 0.5, as_shown(times))
        icon = self.icon()
        if check("the icon beside the clock", icon):
            click(*centre(Rect(*icon)))
            check("a click on it opens the bar", until(3, k.bar))
            time.sleep(0.5)
            shot("c1-by-the-icon")
        d.press("escape")
        time.sleep(0.5)
        d.press("escape")
        note("after Esc in an empty bar", {"bar": bool(k.bar()), "in front": class_of(front.in_front())})
        k.command("hide")
        until(3, lambda: not k.bar())
        for _ in range(2):
            subprocess.Popen([str(APP / "khubinw.exe")])
        check("started twice more it only shows its bar", until(6, k.bar))
        time.sleep(2)
        cores = [p.pid for p in psutil.process_iter(["name", "cmdline"]) if p.info["name"] == "khubinw.exe" and len(p.info["cmdline"] or ()) == 1]
        check("and there is one Khubin", len(cores) == 1, cores)

    def icon(self) -> tuple[int, int, int, int] | None:
        """It may be behind the small arrow."""
        def look(*classes: str) -> Any:
            for h, cls, _ in setup.windows():
                if cls in classes:
                    for name, box in self.k.names.of(h):
                        if name.startswith("Khubin") and "running" not in name and box[2] < 60 * d.scale() and box[0] > screen().w // 2:
                            return box
            return None
        if found := look("Shell_TrayWnd"):
            return found
        for h, cls, _ in setup.windows():
            if cls == "Shell_TrayWnd":
                for name, box in self.k.names.of(h):
                    if "hidden icons" in name.lower() or name in ("Notification Chevron", "Show Hidden Icons"):
                        click(*centre(Rect(*box)))
                        time.sleep(1)
                        return look("NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland")
        return None

    # ---- real programs

    def note(self) -> None:
        file = DOCUMENTS / "โน้ตประชุม.txt"
        file.unlink(missing_ok=True)
        end = self.k.asks("write a note about the meeting and save it")
        shot("d1-note")
        there = until(5, file.exists)
        got = file.read_text("utf-8-sig") if there else ""
        check("a note in Thai is written in Notepad and saved", end["result"] == "done" and got.replace("\r\n", "\n") == NOTE, {**end, "got": got[:200]})
        ended("notepad.exe")

    def edge(self) -> None:
        self._browser("in Edge", "Edg/")

    def chrome(self) -> None:
        self._browser("in Chrome", "Chrome/")

    def _browser(self, words: str, agent: str) -> None:
        self.form.came.clear()
        end = self.k.ends(self.k.asks(f"fill in the order {words}", wait=False)["sent"], agree=True)      # a new browser asks some things first
        shot(f"d2-{words.split()[-1]}")
        check(f"the form is filled in {words}, and the draft saved", end["result"] == "done" and self.form.got("save") == [{"name": "สมชาย ใจดี", "phone": "081 234 5678", "news": "on"}],
              {**end, "saved": self.form.got("save"), "pressed": self.form.got("down")})
        check("it was the right browser", any(agent in x and (agent != "Chrome/" or "Edg/" not in x) for x in self.form.got("loaded")), self.form.got("loaded"))

    def address(self) -> None:
        self.form.came.clear()
        end = self.k.asks("open the form")
        shot("d3-address")
        check("an address opens in the person's browser", end["result"] == "done" and self.form.got("loaded"), end)

    def folder(self) -> None:
        for name in ("งานใหม่", "งานเสร็จแล้ว"):
            shutil.rmtree(DOCUMENTS / name, ignore_errors=True)
        end = self.k.asks("make a folder for the new job, then rename it")
        time.sleep(0.5)
        shot("d4-folder")
        check("a folder is made and renamed in the Explorer", end["result"] == "done" and (DOCUMENTS / "งานเสร็จแล้ว").is_dir() and not (DOCUMENTS / "งานใหม่").exists(),
              {**end, "there": [p.name for p in DOCUMENTS.iterdir()]})
        close("Documents")

    def switch(self) -> None:
        before = transparency()
        end = self.k.asks("switch the transparency of the windows over")
        time.sleep(0.7)
        shot("d5-switch")
        check("a switch in the settings of Windows", end["result"] == "done" and transparency() != before, {**end, "before": before, "after": transparency()})
        ended("SystemSettings.exe")

    def with_form(self) -> None:
        """The page is in front, and nothing stands in it."""
        self.k.command("say", "stop")
        self.form.came.clear()
        self.k.asks("open the form")
        until(5, lambda: self.form.got("loaded"))
        time.sleep(0.5)
        self.form.came.clear()

    def drawing(self) -> None:
        self.with_form()
        end = self.k.asks("where do I save this?")
        time.sleep(0.9)
        shot("e1-drawing")
        at = self.on_page("Save draft")
        ring = at and Rect(round(at.x + at.w / 2 - 85), round(at.y + at.h / 2 - 40), 170, 80)
        check("a circle is drawn around the button", end["result"] == "done" and ring and orange_in(ring) > 60, {**end, "orange": ring and orange_in(ring)})
        check("and nothing was pressed", not self.form.got("down"))
        sent = self.k.asks("teach me the newsletter", wait=False)["sent"]
        until(20, lambda: self.k.last("guide", sent))
        time.sleep(0.9)
        shot("e2-guide")
        check("the guide waits for their own click", not self.k.last("task", sent), self.k.last("guide", sent))
        if at := self.on_page("Newsletter"):
            click(*centre(at))
        end = self.k.ends(sent, 20)
        check("and goes on after it", end["result"] == "done", end)

    def on_page(self, name: str) -> Rect | None:
        for h, _cls, title in setup.windows():
            if "Order form" in title:
                for n, box in self.k.names.of(h):
                    if n.startswith(name):
                        return Rect(*box)
        return None

    def asks_first(self) -> None:
        k = self.k
        self.with_form()
        for yes in (False, True):
            sent = k.asks("send the order now", wait=False)["sent"]
            check("it asks before it sends", until(20, lambda: k.last("confirm", sent)), k.last("confirm", sent) or k.last("state"))
            time.sleep(1.5)
            shot(f"f1-asks-{yes}")
            check("nothing is sent meanwhile", not self.form.got("send"))
            k.presses(*(("ทำเลย", "Go ahead") if yes else ("ไม่ทำ", "Don't")))
            end = k.ends(sent, 20)
            time.sleep(0.5)
            shot(f"f2-after-{yes}")
            note("presses that reached the page", self.form.got("down"))
            check(f"after {'yes it is sent, once' if yes else 'no it is not sent'}", end["result"] == "done" and len(self.form.got("send")) == yes, {**end, "sent": self.form.got("send")})

    def speed(self) -> None:
        """From Enter to the AI, and from its words to the click on the page."""
        self.with_form()
        first, self.ai.first = self.ai.first, 0.0
        to_ai, to_click = [], []
        for _ in range(8):
            n, m = len(self.ai.said), len(self.form.came)
            end = self.k.asks("tick the newsletter")
            until(2, lambda: [x for x in self.form.came[m:] if x[1] == "down"])
            clicks = [t for t, what, _ in self.form.came[m:] if what == "down"]
            if end["result"] == "done" and clicks and len(self.ai.said) > n:
                to_ai.append(self.ai.said[n][0] - end["sent"])
                to_click.append(clicks[0] - end["sent"])
            time.sleep(0.5)
        self.ai.first = first
        if check("a click each time", len(to_click) == 8, len(to_click)):
            note("from Enter until the AI has the picture", as_shown(to_ai))
            note("from Enter to the first click, with an AI that needs no time", as_shown(to_click))

    # ---- what goes wrong

    def takes_the_mouse(self) -> None:
        """In the middle of a long text."""
        k, p = self.k, self.program()
        for how in ("nudge", "click", "esc"):
            self.in_front()
            p.text = ""
            sent = k.asks("write a lot", wait=False)["sent"]
            check("it types", until(20, lambda: len(p.text) > 60), len(p.text))
            if how == "nudge":
                here = screen()
                at = time.monotonic()
                for i in range(8):
                    d.mouse(here.w // 2 + i * 9, here.h // 2 + i * 7)
                    time.sleep(0.008)
            elif how == "click":
                at = time.monotonic()
                d.click(60, screen().h // 2 + 120)
            else:
                d.press("escape")
                time.sleep(0.12)
                at = time.monotonic()
                d.press("escape")
            time.sleep(0.35)
            last = p.last
            typed = len(p.text)
            time.sleep(0.6)
            check(f"{how}: it stops at once", len(p.text) == typed < len(LONG) and last - at < 0.15, f"last letter {1000 * (last - at):.0f} ms after the hand, {typed} letters")
            shot(f"g1-{how}")
            if how == "esc":
                check("Esc twice ends the request", (end := k.ends(sent, 3))["result"] == "stopped", end)
                continue
            note(f"{how}: the bar says", k.last("state"))
            if how == "click":
                time.sleep(3)
                check("after a click it waits for them", k.state == "paused", k.last("state"))
                k.presses("ทำต่อ", "Continue")
            end = k.ends(sent, 15)
            check(f"{how}: then it goes on", end["result"] == "done", end)

    def program(self) -> d.Program:
        if not hasattr(self, "_program"):
            class Program(d.Program):
                last = 0.0

                def __setattr__(self, name: str, value: Any) -> None:
                    if name == "text" and value:
                        object.__setattr__(self, "last", time.monotonic())
                    object.__setattr__(self, name, value)
            self._program = Program()
        return self._program

    def in_front(self) -> d.Program:
        """Our program, above whatever is there."""
        p = self.program()
        for where in (-1, -2):                          # HWND_TOPMOST and back: above all others
            w.SetWindowPos(p.id, where, 0, 0, 0, 0, w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOACTIVATE)
        if not p.come():
            shot("not-in-front")
        return p

    def helpers_die(self) -> None:
        k, p = self.k, self.program()
        for name in ("driver", "driver.win.reader", "driver.win.lookout", "ui", "ears", "core.eyes_worker"):
            self.in_front()
            pid = k.helper(name)
            if not pid:
                note(f"{name}: there is none", sorted(k.family().values()))
                continue
            p.text = ""
            sent = k.asks("write a lot", wait=False)["sent"]
            until(20, lambda: len(p.text) > 60)
            typed, start = len(p.text), time.monotonic()
            d.end(pid)
            back = until(20, lambda: k.helper(name) not in (0, pid))
            check(f"{name} has died in the middle of a request, and is back", back, f"{time.monotonic() - start:.1f} s")
            time.sleep(1)
            shot(f"h1-{name}")
            if name == "ui":
                k.forget_windows()
                check("the bar is there again", until(8, k.bar))
            until(60, lambda: k.last("task", sent) or k.state in ("error", "paused"))
            note(f"{name}: the request", {"state": k.last("state"), "end": k.last("task", sent), "letters": f"{typed} and then {len(p.text)}"})
            shot(f"h2-{name}")
            if k.state in ("error", "paused"):
                k.presses("ลองใหม่", "Try again", "ทำต่อ", "Continue")
                end = k.ends(time.monotonic(), 30)
                check(f"{name}: with one click it goes on", end["result"] == "done", end)
            self.with_form()                            # it needs all of them: names of buttons, a picture, the hand, and the bar
            end = k.asks("tick the newsletter")
            check(f"{name}: the next request runs", end["result"] == "done" and self.form.got("down") == ["news"], {**end, "pressed": self.form.got("down")})

    def ai_accidents(self) -> None:
        k = self.k
        self.with_form()
        self.ai.mood = lambda s: Answer('done "late"\n', late=300)         # one on this computer has 300 s: it may have to load its model
        sent = k.asks("tick the newsletter", wait=False)["sent"]
        until(20, lambda: "longer" in str(k.last("state")) or "นานกว่า" in str(k.last("state")))
        time.sleep(1)
        shot("i1-silent")
        check("a silent AI: the bar says that it takes long", time.monotonic() - sent < 15, {"after": f"{time.monotonic() - sent:.0f} s", **(k.last("state") or {})})
        at = k.presses("หยุด", "Stop")
        check("and Stop stops at once", (end := k.ends(sent, 3))["result"] == "stopped", {**end, "after": f"{(k.when('task', sent) or 0) - at:.2f} s"})
        self.ai.mood = None
        self.ai.go()
        try:
            sent = k.asks("tick the newsletter", wait=False)["sent"]
            until(60, lambda: k.state == "error")
            check("an AI that is gone ends in words", k.state == "error", {"after": f"{time.monotonic() - sent:.1f} s", **(k.last("state") or {})})
            time.sleep(0.6)
            shot("i3-gone")
        finally:
            self.ai.come()                              # whatever goes wrong here, the parts after this one need it
        k.presses("ลองใหม่", "Try again")
        check("and one click goes on when it is back", (end := k.ends(time.monotonic(), 30))["result"] == "done", end)
        self.ai.mood = lambda s: Trouble(401, {"error": {"message": "Incorrect API key provided", "type": "invalid_request_error", "code": "invalid_api_key"}})
        k.asks("tick the newsletter", wait=False)
        page = until(15, k.panel)
        time.sleep(1.2)
        shot("i4-key-refused")
        time.sleep(2.5)
        shot("i4-key-refused-later")
        check("a key that is no longer good opens the page where it can be put right", page, k.last("state"))
        self.ai.mood = None
        if page:
            there = [n for n, _ in k.names.of(page)]
            check("it is the page of the service in use, and not the list of all", any(n.startswith(("ที่อยู่", "Address")) for n in there), there)
            d.write("sk-test")                          # the address and the model are there already, and the key has the keyboard
            time.sleep(0.3)
            shot("i5-the-new-key")
            again = time.monotonic()
            d.press("enter")
            check("a good key closes it, and the request goes on", (end := k.ends(again, 20))["result"] == "done" and not k.panel(), end)
            time.sleep(1)
        shot("i6-page-closed")
        end = k.asks("tick the newsletter", seconds=20)
        note("the next request, when the key is good again", end)

    def quits(self) -> None:
        """By its own menu, by its command, by Windows' ways of ending a program."""
        k = self.k

        def by_menu() -> None:
            k.opens()
            k.presses("เมนู", "Menu")
            time.sleep(0.6)
            shot("j1-menu")
            k.presses("ปิดคู่บิน", "Quit")

        def politely() -> None:                         # as taskkill without /F, and as the Task Manager does with "End task" first
            subprocess.run(["taskkill", "/IM", "khubinw.exe"], capture_output=True)

        def killed() -> None:
            d.end(k.core())
        for how, what in ((by_menu, "Quit in the menu"), (lambda: k.command("quit"), "khubin quit"), (politely, "taskkill"), (killed, "a core that was killed")):
            family = k.family()
            if not check(f"it runs, before {what}", family):
                self.starts()
                family = k.family()
            start = time.monotonic()
            how()
            gone = until(10, lambda: not d.alive(family))
            check(f"nothing stays behind after {what}", gone, f"{time.monotonic() - start:.1f} s, of {len(family)}: {d.alive(family)}")
            self.starts()

    def starts(self, command: Callable[[], Any] | None = None) -> None:
        k = self.k
        k.forget_windows()
        start = time.monotonic()
        (command or (lambda: subprocess.Popen([str(APP / "khubinw.exe")])))()
        came = until(30, k.bar)
        until(30, lambda: k.status().get("ready"))
        check("started again, the bar comes", came, f"{time.monotonic() - start:.1f} s")
        k.watch()
        time.sleep(1)

    def two_at_once(self) -> None:
        """Somebody who double clicks where one click does."""
        k = self.k
        k.command("quit")
        until(10, lambda: not setup.alive())
        k.forget_windows()
        both = [subprocess.Popen([str(APP / "khubinw.exe")]) for _ in range(2)]
        check("two at the same moment: the bar comes", until(30, k.bar))
        time.sleep(4)
        shot("j2-two-at-once")
        check("and one of them has left without a word", sum(p.poll() is None for p in both) == 1 and not [t for _, cls, t in setup.windows() if cls == "#32770" and t == "Khubin"],
              [p.poll() for p in both])
        k.watch()
        time.sleep(1)

    def stays_out(self) -> None:
        """Of the Command Prompt, also where Windows Terminal shows it."""
        k, file = self.k, host.config_dir() / "settings.json"
        if not shutil.which("wt"):
            note("staying out of the Command Prompt is not tried", "there is no Windows Terminal here")
            return
        for blocked in (["Command Prompt"], ["Windows PowerShell"]):
            k.command("quit")
            until(10, lambda: not setup.alive())
            file.write_text(json.dumps({**json.loads(file.read_text("utf-8")), "blocked_apps": blocked}), "utf-8")
            self.starts()
            before = {h for h, *_ in setup.windows()}
            subprocess.Popen(["wt.exe", "-w", "new", "cmd.exe"])
            h = until(20, lambda: next((h for h, cls, _ in setup.windows() if cls == "CASCADIA_HOSTING_WINDOW_CLASS" and h not in before), 0))
            time.sleep(2)
            front.to_front(h)
            typed = [x for x in k.asks("greet the terminal")["steps"] if x[0] == "type"]
            shot(f"j3-without-{blocked[0]}")
            expected = ("type", False, "blocked") if blocked == ["Command Prompt"] else ("type", True, "")
            check(f"told to stay out of {blocked[0]}, it types into the Command Prompt in Windows Terminal: {expected[1]}", typed == [expected], typed)
            w.PostMessageW(h, w.WM_CLOSE, 0, 0)         # our own window, and never the program: that of the machine itself may live in it
            time.sleep(1)

    def administrator(self) -> None:
        """Khubin with the rights that people have, and a program that runs as administrator in front."""
        k = self.k
        k.command("quit")
        until(10, lambda: not setup.alive())
        time.sleep(1)
        self.starts(lambda: desk.start_as_people_do([str(APP / "khubinw.exe")]))
        p = self.in_front()                             # we ourselves run as administrator, and so does this
        d.press("win+shift+j")
        until(3, lambda: not k.bar())
        k.opens()
        check("the shortcut is heard over an administrator's window", k.bar())
        self.in_front()
        p.text = ""
        sent = k.asks("write a lot", wait=False)["sent"]
        until(20, lambda: k.state in ("error", "done", "paused"))
        time.sleep(0.7)
        shot("k1-administrator")
        note("in front of an administrator's window", k.last("state"))
        says = k.last("state") or {}
        check("it says that only they can use it, and types nothing", k.state == "error" and says["text"] in TEXTS["out_of_reach"] and not p.text,
              {"state": says, "typed": len(p.text), "end": k.last("task", sent)})
        k.presses("ปิด", "Close")
        for h, cls, _ in setup.windows():               # all that is there runs as administrator, also the browsers. The person puts it away, as the card says
            if is_a_program(h) or h == p.id:
                w.C.windll.user32.ShowWindowAsync(w.C.c_void_p(h), 6)
        time.sleep(1.5)
        desk.start_as_people_do(["notepad.exe"])        # not by Khubin: the desktop itself runs as administrator here, and passes that on to what it starts
        pad = until(10, lambda: next((h for h, _c, t in setup.windows() if "Notepad" in t), 0))
        if reach.level_of(desk.lone_pid(pad)) != 0x2000:
            note("an ordinary program is not tried", "the Notepad of Windows 11 cannot be started with ordinary rights from here")
            self.after_the_administrator(p)
            return
        time.sleep(1)
        end = k.asks("write a note about the meeting and save it")
        shot("k2-ordinary")
        check("with ordinary rights it works in an ordinary program", end["result"] == "done", {**end, "in front": class_of(front.in_front())})
        ended("notepad.exe")
        self.after_the_administrator(p)

    def after_the_administrator(self, p: d.Program) -> None:
        k = self.k
        w.C.windll.user32.ShowWindowAsync(w.C.c_void_p(p.id), 4)
        k.command("quit")
        until(10, lambda: not setup.alive())
        self.starts()

    # ---- the long run

    def cost(self) -> dict[str, tuple[float, int, float]]:
        """what: (MB of its own, handles, seconds of processor)."""
        out: dict[str, tuple[float, int, float]] = {}
        for pid, what in self.k.family().items():
            try:
                p = psutil.Process(pid)
                name, n = what, 2
                while name in out:
                    name, n = f"{what} {n}", n + 1
                t = p.cpu_times()
                out[name] = p.memory_info().private / 1e6, p.num_handles(), t.user + t.system
            except psutil.Error:
                pass
        return out

    def tell_cost(self, when: str, now: dict, before: dict | None = None, seconds: float = 0) -> None:
        print(f"        {when}: {sum(v[0] for v in now.values()):.0f} MB, {sum(v[1] for v in now.values())} handles, {len(now)} processes", flush=True)
        for name, (mb, handles, cpu) in sorted(now.items()):
            was = (before or {}).get(name)
            more = f"   {mb - was[0]:+.1f} MB, {handles - was[1]:+} handles, {100 * (cpu - was[2]) / seconds:.2f} % of a processor" if was and seconds else ""
            print(f"          {name:24} {mb:7.1f} MB {handles:6} handles {cpu:8.1f} s{more}", flush=True)

    def many(self) -> None:
        """Many requests one after the other: what grows?"""
        self.with_form()
        costs = []
        for i in range(1, 41):
            end = self.k.asks("tick the newsletter")
            if end["result"] != "done":
                check(f"request {i} of many", False, end)
            if i == 10:                                 # a minute after its start it looks for a new version. That takes about 180 handles, once: measured with 30 looks
                started = min(psutil.Process(pid).create_time() for pid, what in self.k.family().items() if what == "core")
                time.sleep(max(0, started + 75 - time.time()))
            if i in (10, 40):
                time.sleep(3)
                costs.append(self.cost())
        self.tell_cost("after 10 requests", costs[0])
        self.tell_cost("after 40 requests", costs[1], costs[0], 1e9)
        for name, (mb, handles, _) in costs[1].items():
            if was := costs[0].get(name):
                check(f"{name} does not grow with every request", mb - was[0] < 30 and handles - was[1] < 90, f"{mb - was[0]:+.1f} MB, {handles - was[1]:+} handles for 30 requests")

    def rest(self) -> None:
        """Started anew, so that nobody who has read our pages by their names is counted; one request; then nobody touches it."""
        k = self.k
        if O.fetch:
            check("the speech recognition has come meanwhile", until(300, lambda: "the ears are here" in setup.journal()), [x for x in setup.journal().splitlines() if "models:" in x])
        k.command("quit")
        until(10, lambda: not setup.alive())
        time.sleep(2)
        self.starts()
        time.sleep(5)
        now = self.cost()
        time.sleep(20)
        self.tell_cost("with its bar open, 20 s", self.cost(), now, 20)
        k.asks("where do I save this?", seconds=20)
        k.command("hide")
        time.sleep(60)
        start, first = time.monotonic(), self.cost()
        self.tell_cost("at rest, the bar hidden", first)
        time.sleep(60 * O.rest)
        seconds, last = time.monotonic() - start, self.cost()
        self.tell_cost(f"after {seconds / 60:.0f} minutes", last, first, seconds)
        used = sum(v[2] - first[n][2] for n, v in last.items() if n in first)
        note("at rest it takes", f"{100 * used / seconds:.2f} % of a processor")
        if O.rest >= 10:                                # what it still had to do in the first minutes counts little then
            check("at rest it takes less than 1 % of a processor", used / seconds < 0.01)
        check("and grows by nothing", sum(v[0] for v in last.values()) - sum(v[0] for v in first.values()) < 15 and sum(v[1] for v in last.values()) - sum(v[1] for v in first.values()) < 100)
        check("the bar comes at once after the long rest", (t := k.opens()) < 0.6, f"{t * 1000:.0f} ms")
        self.with_form()
        check("and a request runs", (end := k.asks("tick the newsletter"))["result"] == "done", end)


def transparency() -> int:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
        return winreg.QueryValueEx(key, "EnableTransparency")[0]


def main() -> int:
    d.make_ready()
    setup.clear_the_screen()
    DOCUMENTS.mkdir(exist_ok=True)
    walk = Walk()
    parts = "install first_start the_bar note edge chrome address folder switch drawing asks_first speed takes_the_mouse helpers_die ai_accidents quits two_at_once stays_out administrator many rest"
    for name in parts.split():
        if name not in ("install", "first_start") and (O.parts and name not in O.parts or name == "rest" and not O.rest):
            continue
        print(f"--- {name}", flush=True)
        start = time.monotonic()
        try:
            getattr(walk, name)()
        except Exception:
            shot(f"FAILED-{name}")
            check(f"{name} goes through to its end", False, traceback.format_exc())
        walk.ai.mood = None
        print(f"        {time.monotonic() - start:.0f} s", flush=True)
        if name in ("install", "first_start") and d.failed:
            break
    walk.k.command("quit")
    log = setup.journal()
    (setup.OUT / "khubin.log").write_text(log, "utf-8")
    for line in log.splitlines():
        if re.search(r"ERROR|Traceback|Error|exception", line):
            note("in its log", line[:300])
    print(f"\n{len(d.failed)} failed" + "".join(f"\n  - {x}" for x in d.failed), flush=True)
    return 1 if d.failed else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    ap.add_argument("setup", type=lambda p: Path(p).resolve())
    ap.add_argument("--out", type=lambda p: Path(p).resolve(), required=True)
    ap.add_argument("--parts", type=lambda s: s.split(","), default=[])
    ap.add_argument("--language", choices=("en", "th"), default="en")
    ap.add_argument("--rest", type=float, default=0)
    ap.add_argument("--often", type=int, default=12, help="how often the bar is called and closed again")
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--ours", type=Path)
    O = ap.parse_args()
    setup.OUT = O.out
    setup.OUT.mkdir(parents=True, exist_ok=True)
    sys.stdout.reconfigure(encoding="utf-8")
    code = main()
    sys.stdout.flush()
    os._exit(code)
