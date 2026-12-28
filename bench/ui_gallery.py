#!/usr/bin/env python3
"""Pictures of everything the bar, the drawings and the settings can show, on a virtual desktop with a mail page behind.

    python -m bench.ui_gallery [--out FOLDER] [--only idle,confirm_send] [--languages th,en] [--desk NAME] [--keep]
    python -m bench.ui_gallery --chrome        the same pages in Chrome, the engine of Windows, without any desktop: on every computer

It starts the ui alone and plays the core and the person. Every scene becomes one picture per language (real pixels);
sheet-*.png shows them side by side. `Player` is also what tests/test_ui_bar.py uses.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from PIL import Image, ImageDraw, ImageFont

from khubin.core.texts import tr
from khubin.wire import Child

if TYPE_CHECKING:
    from . import desk as desks

PROJECT = Path(__file__).resolve().parents[1]
WALLPAPER = Path("/usr/share/backgrounds/Numbat_wallpaper_dimmed_3480x2160.png")
Box = tuple[float, float, float, float]                 # left, top, right, bottom in css px of the screen


def close_overview(desk: desks.Desk) -> None:
    """Some desks begin with GNOME's overview open. It holds the keyboard, and then no window can have it."""
    desk.run(["gdbus", "call", "--session", "--dest", "org.gnome.Shell", "--object-path", "/org/gnome/Shell", "--method",
              "org.freedesktop.DBus.Properties.Set", "org.gnome.Shell", "OverviewActive", "<false>"])


# ------------------------------------------------------------------ the ui, with us as core and person


class Player:
    def __init__(self, desk: desks.Desk):
        self.desk, self.k = desk, desk.options.scale
        self.events: list[tuple[float, str, dict]] = []
        self.log: list[str] = []
        self.ids: dict = {}
        self._news = asyncio.Event()

    async def start(self) -> "Player":
        argv = self.desk.command([sys.executable, "-m", "khubin.ui"], env={"PYTHONPATH": str(PROJECT), "PYTHONDONTWRITEBYTECODE": "1"})
        self.ui = Child("ui", argv, on_event=self._heard, on_log=self.log.append)
        await self.ui.start()
        self.ids = await self.ui.call("hello", timeout=25)
        await self.wait("ready", since=0)
        return self

    async def stop(self) -> None:
        await self.ui.stop()

    def _heard(self, event: str, p: dict, _data: bytes | None) -> None:
        self.events.append((time.monotonic(), event, p))
        self._news.set()

    # ---- as the core

    def cast(self, event: str, **p: object) -> None:
        self.ui.cast(event, **p)

    def got(self, event: str) -> list[dict]:
        return [p for _, e, p in self.events if e == event]

    async def wait(self, event: str, seconds: float = 6, since: int | None = None) -> dict:
        """The next such event, or the first one after the `since`th of all events."""
        first, end = len(self.events) if since is None else since, time.monotonic() + seconds
        while True:
            for _, e, p in self.events[first:]:
                if e == event:
                    return p
            self._news.clear()
            left = end - time.monotonic()
            if left <= 0:
                raise AssertionError(f"no {event} within {seconds} s; the last were {[(e, p) for _, e, p in self.events[-6:]]}")
            try:
                await asyncio.wait_for(self._news.wait(), left)
            except asyncio.TimeoutError:
                pass

    # ---- as the person, in css px

    def person(self, *steps: list) -> None:
        self.desk.probe("person", json.dumps(steps), timeout=30)

    async def click(self, x: float, y: float, rest: float = 0.35) -> None:
        self.person(["move", x * self.k - 8, y * self.k], ["wait", 0.04], ["click", x * self.k, y * self.k])
        await asyncio.sleep(rest)

    async def away(self, rest: float = 0.6) -> None:
        """Put the mouse where it is in nobody's way."""
        self.person(["move", self.desk.size[0] - 60, self.desk.size[1] - 200])
        await asyncio.sleep(rest)

    def windows(self) -> list[dict]:
        return self.desk.probe("windows")

    def active(self) -> str:
        return next((w["app"] for w in self.windows() if w["active"]), "")

    def panel(self) -> dict | None:
        """The settings window, in css px."""
        w = next((w for w in self.windows() if w["id"] == self.ids["settings"]), None)
        return w and {**w, **{n: w[n] / self.k for n in "xywh"}}

    # ---- what the windows let through

    def shape(self, window: str = "bar") -> list[Box]:
        """The parts of our window that take the mouse, joined where they touch, from top to bottom."""
        r = subprocess.run([sys.executable, "-c", READ_SHAPE, str(self.ids[window])], env=self.desk.env, capture_output=True, text=True, timeout=10)
        parts: list[list[float]] = []
        for x, y, w, h in sorted(json.loads(r.stdout or "[]"), key=lambda q: q[1]):
            last = parts[-1] if parts else None
            if last and y <= last[3] + 1:
                last[:] = min(last[0], x), last[1], max(last[2], x + w), max(last[3], y + h)
            else:
                parts.append([x, y, x + w, y + h])
        return [tuple(v / self.k for v in p) for p in parts]

    def picture(self, box: Box | None = None) -> Image.Image:
        out = self.desk.dir / "ui-gallery.png"
        self.desk.shot(out)
        with Image.open(out) as im:
            whole = im.convert("RGB")
        return whole.crop(tuple(round(v * self.k) for v in box)) if box else whole


class ChromePlayer(Player):
    """Every window of ours is a tab, see tests/ui/desktop.py. What the hands do takes its time there, so it stands in a line."""

    TITLE = 37                                          # css px: GNOME's title bar, which the places in the settings window count too

    def __init__(self, desktop: Any):
        self.desktop, self.desk, self.k, self.log = desktop, self, 2, desktop.problems
        self.cast, self.got, self.shape = desktop.cast, desktop.got, desktop.shape
        self._hands: asyncio.Future = asyncio.ensure_future(asyncio.sleep(0))

    async def stop(self) -> None:
        await self._hands

    def person(self, *steps: list) -> None:
        async def after(before: asyncio.Future) -> None:
            await before
            d, k = self.desktop, self.k
            for what, *a in steps:
                if what == "wait":
                    await asyncio.sleep(a[0])
                elif what == "move":
                    await d.move(a[0] / k, a[1] / k)
                elif what == "click":
                    await d.click(a[0] / k, a[1] / k)
                elif what == "key" and a[0] == "ctrl+v":
                    await d.paste(self._clipboard)
                elif what == "key" and d.app.panel.recording:
                    d.app.panel._keys.press(*a[0].split("+"))
                elif what == "key":
                    await d.key(a[0])
        self._hands = asyncio.ensure_future(after(self._hands))

    async def click(self, x: float, y: float, rest: float = 0.35) -> None:
        self.person(["move", x * self.k, y * self.k], ["click", x * self.k, y * self.k])
        await self._hands
        await asyncio.sleep(rest)

    async def away(self, rest: float = 0.6) -> None:
        self.person(["move", 3780, 1960])
        await self._hands
        await asyncio.sleep(rest)

    def panel(self) -> dict | None:
        host = self.desktop.app.panel.host
        if not host.visible():
            return None
        x, y, w, h = host.box()
        return {"id": host.id, "x": x, "y": y - self.TITLE, "w": w, "h": h + self.TITLE}

    def probe(self, what: str, *a: Any, input: str = "") -> None:
        """What the scenes ask of a virtual desktop."""
        if what == "setclip":
            self._clipboard = input
        elif a[0] == "place":
            host = self.desktop.app.panel.host
            host.size = a[4] // self.k, a[5] // self.k - self.TITLE
            host.view.fit(*host.size)

    async def picture(self, box: Box | None = None) -> Image.Image:
        await self._hands
        return await self.desktop.picture(box)


READ_SHAPE = """
import ctypes as C, json, sys
x, e = C.CDLL("libX11.so.6"), C.CDLL("libXext.so.6")
x.XOpenDisplay.restype = C.c_void_p
x.XDefaultRootWindow.restype, x.XDefaultRootWindow.argtypes = C.c_ulong, [C.c_void_p]
x.XTranslateCoordinates.argtypes = [C.c_void_p, C.c_ulong, C.c_ulong, C.c_int, C.c_int, C.c_void_p, C.c_void_p, C.c_void_p]
class R(C.Structure):
    _fields_ = [("x", C.c_short), ("y", C.c_short), ("w", C.c_ushort), ("h", C.c_ushort)]
e.XShapeGetRectangles.restype, e.XShapeGetRectangles.argtypes = C.POINTER(R), [C.c_void_p, C.c_ulong, C.c_int, C.c_void_p, C.c_void_p]
d, w, n, order, X, Y, child = x.XOpenDisplay(None), int(sys.argv[1]), C.c_int(), C.c_int(), C.c_int(), C.c_int(), C.c_ulong()
r = e.XShapeGetRectangles(d, w, 2, C.byref(n), C.byref(order))
x.XTranslateCoordinates(d, w, x.XDefaultRootWindow(d), 0, 0, C.byref(X), C.byref(Y), C.byref(child))
print(json.dumps([[r[i].x + X.value, r[i].y + Y.value, r[i].w, r[i].h] for i in range(n.value)]))
"""


# ------------------------------------------------------------------ what there is to see

NOW = time.time()
VALUES = {"language": "th", "model": "standard", "speed": "normal", "confirm": "ask", "countdown_s": 5, "instructions": "", "hotkey": "super+j",
          "listen_on_open": True, "mic": "", "theme": {"background": "", "text": "", "accent": ""}, "position": "center",
          "remote": {"on": False, "devices": []}, "start_early": True, "debug_log": False, "hearing": {"way": "own", "of": {}}, "mic_off_s": 60, "sentence_end_s": 0.6,
          "sensitivity": "normal", "answer_wait_s": 300, "go_on_after": 40, "hand_wait_s": 1.6,
          "blocked_apps": ["1Password", "Bitwarden", "KeePassXC", "Seahorse", "org.gnome.Terminal"]}
OPTIONS = {"mics": [{"id": "a", "name": "Logitech BRIO Analog Stereo"}, {"id": "b", "name": "HD Pro Webcam C920 Digital Stereo (IEC958)"}],
           "version": "1.0.0", "programs": []}
ADDRESS = "https://my-computer.tail1a2b3c.ts.net:8443"
SAID = {
    "mail": ("ตอบเมลคุณสมชายว่าโอเค เจอกันบ่ายสองโมงวันพรุ่งนี้ที่ออฟฟิศ", "Answer Somchai that two o'clock tomorrow at the office is fine"),
    "short": ("เปิดเมลจากคุณสมชาย", "Open the mail from Somchai"),
    "longer": ("ช่วยดูอีเมลที่ยังไม่ได้อ่านทั้งหมดของวันนี้ แล้วสรุปให้หน่อยว่ามีเรื่องอะไรที่ต้องตอบก่อนเที่ยง จากนั้นร่างคำตอบแบบสั้นและสุภาพไว้ให้แต่ละฉบับ แต่ยังไม่ต้องส่ง ถ้ามีฉบับไหนที่ไม่แน่ใจให้ถามก่อน\nแล้วเปิดปฏิทินของพรุ่งนี้",
               "Look through all of today's unread mail and tell me what needs an answer before noon. Then draft a short and polite reply to each one, but do not send anything yet. If you are not sure about one of them, ask me first\nAnd then open tomorrow's calendar"),
    "done": ("ส่งคำตอบให้คุณสมชายแล้วครับ", "I have sent the reply to Somchai"),
    "answer": ("มีเมลที่ต้องตอบก่อนเที่ยง 3 ฉบับ: คุณสมชายถามเรื่องนัดพรุ่งนี้ ฝ่ายบัญชีขอใบเสนอราคาฉบับแก้ไข และร้านกาแฟแจ้งว่าใบแจ้งหนี้เดือนพฤศจิกายนยังไม่ได้ชำระ ร่างคำตอบไว้ให้ครบแล้ว ยังไม่ได้ส่งครับ",
               "Three mails need an answer before noon: Somchai asks about tomorrow's meeting, accounting wants the corrected quotation, and the coffee supplier says that the November invoice is still open. All replies are drafted, nothing is sent yet"),
    "question": ("มีคุณสมชายสองคนในรายชื่อ: สมชาย ใจดี (ฝ่ายขาย) กับ สมชาย รักไทย (บัญชี) จะส่งถึงคนไหนครับ?",
                 "There are two people called Somchai: Somchai Jaidee (sales) and Somchai Rakthai (accounting). Which one should get it?"),
    "sales": ("คนที่อยู่ฝ่ายขาย", "The one in sales"),
    "send_button": ("ส่ง", "Send"),
    "mail_app": ("นกพิราบเมล", "Pigeon Mail"),
    "row": ("คลิก รายงานยอดขายประจำเดือนธันวาคมของทีมขายภาคเหนือและภาคตะวันออก", "Click December sales report of the northern and eastern sales teams"),
    "here": ("กดตรงนี้เพื่อเขียนจดหมาย", "Click here to write a mail"),
    "unread": ("จดหมายที่ยังไม่ได้อ่าน", "Mails you have not read"),
    "note": ("จดหมายจากฝ่ายบัญชีรอคำตอบมาสามวันแล้ว", "The mail from accounting has been waiting for three days"),
    "failed": ("หาปุ่มส่งไม่เจอ หน้าเว็บอาจยังโหลดไม่เสร็จ", "I cannot find the send button. The page may still be loading"),
}


class Scene:
    """What a scene needs: the player, the language, and helpers for the common steps."""

    def __init__(self, player: Player, language: str):
        self.p, self.language = player, language

    def tr(self, key: str, *args: object) -> str:
        return tr(self.language, key, *args)

    def say(self, key: str) -> str:
        return SAID[key][0 if self.language == "th" else 1]

    def state(self, state: str, text: str = "", sub: str = "") -> None:
        self.p.cast("state", state=state, text=text, sub=sub)

    def confirm(self, kind: str, detail: str, seconds: float | None = None, offer_all: bool = False) -> None:
        self.state("confirm", self.tr("ask_" + kind), detail)
        self.p.cast("confirm", id=f"c{time.monotonic_ns()}", title=self.tr("ask_" + kind), detail=detail, kind=kind, seconds=seconds, offer_all=offer_all)

    async def clean(self) -> None:
        """The bar as it is when nothing has happened yet."""
        p = self.p
        p.cast("close_card", id="x")
        p.cast("unmark")
        self.state("idle")
        p.cast("theme", background="", text="", accent="")
        p.cast("mic", on=False, available=True, **{"from": ""})
        p.cast("transcript", text="", final=True)
        p.cast("usage", limit="five_hour", used=0.42, resets_at=round(NOW + 7000), warning=False)
        p.cast("settings", values={**VALUES, "language": self.language}, options=OPTIONS, open=False)
        p.cast("hide")
        await asyncio.sleep(0.35)
        p.cast("show", focus=False)
        await asyncio.sleep(0.45)

    async def write(self, text: str) -> None:
        """Into the bar's field, by paste: that is the same for every keyboard layout."""
        self.p.desk.probe("setclip", input=text)
        self.p.cast("show", focus=True)
        await asyncio.sleep(0.4)
        self.p.person(["key", "ctrl+a"], ["key", "ctrl+v"])
        await asyncio.sleep(0.4)

    async def unwrite(self) -> None:
        self.p.person(["key", "ctrl+a"], ["key", "BackSpace"], ["key", "Escape"])
        await asyncio.sleep(0.2)

    async def settings(self, section: int, **values: object) -> None:
        """Open the settings window at one of its sections, counted from the top."""
        v = {**VALUES, "language": self.language, **values}
        self.p.cast("settings", values=v, options=OPTIONS, open=True)
        await asyncio.sleep(1.0)
        w = self.p.panel()
        if w is None:
            raise AssertionError("the settings window did not open")
        if w["w"] != 900:                               # it keeps the size that an earlier scene gave it
            await self.resize(900, 717)
        await self.p.click(w["x"] + 120, w["y"] + 76 + 42 * section)
        await self.p.away(0.4)

    async def resize(self, width: int, height: int) -> None:
        """The settings window, as if the person had pulled at its corner."""
        w, k = self.p.panel() or {}, self.p.k
        self.p.desk.probe("window", "place", w["id"], round(w["x"] * k), round(w["y"] * k), width * k, height * k)
        await asyncio.sleep(0.6)

    async def in_settings(self, x: float, y: float) -> None:
        """Click in the settings window, at css px from its top left corner."""
        w = self.p.panel() or {}
        await self.p.click(w["x"] + x, w["y"] + y)
        await self.p.away(0.4)


TOP: Box = (640, 0, 1280, 200)
CARD: Box = (640, 0, 1280, 420)
SCREEN = None
WINDOW = "settings"
SCENES: list[tuple[str, Box | str | None, Callable[[Scene], Awaitable[None]]]] = []


def scene(box: Box | str | None):
    def add(f: Callable[[Scene], Awaitable[None]]):
        SCENES.append((f.__name__, box, f))
        return f
    return add


@scene(TOP)
async def idle(s: Scene) -> None:
    pass


@scene(TOP)
async def idle_without_microphone(s: Scene) -> None:
    s.p.cast("mic", on=False, available=False)


@scene(CARD)
async def menu(s: Scene) -> None:
    right = s.p.shape()[0][2]
    await s.p.click(right - 19, 64)


@scene(TOP)
async def typing(s: Scene) -> None:
    await s.write(s.say("short"))


@scene(CARD)
async def typing_a_lot(s: Scene) -> None:
    await s.write(s.say("longer"))


@scene(TOP)
async def listening(s: Scene, device: str = "") -> None:
    s.p.cast("mic", on=True, available=True, **{"from": device})
    s.state("listening", s.tr("listening"))
    s.p.cast("level", v=0.75)


@scene(TOP)
async def listening_to_a_phone(s: Scene) -> None:
    await listening(s, "phone")


@scene(TOP)
async def listening_to_another_computer(s: Scene) -> None:
    await listening(s, "laptop")


@scene(TOP)
async def typing_nothing_while_a_phone_is_listened_to(s: Scene) -> None:
    await listening(s, "phone")
    s.p.cast("show", focus=True)


@scene(TOP)
async def hearing(s: Scene) -> None:
    await listening(s)
    text = s.say("mail")
    s.p.cast("transcript", text=text[:18], final=False)
    s.p.cast("transcript", text=text[:30], final=False)


@scene(TOP)
async def hearing_a_lot(s: Scene) -> None:
    await listening(s)
    text = s.say("longer")
    s.p.cast("transcript", text=text[:90], final=False)
    s.p.cast("transcript", text=text[:104], final=False)


@scene(TOP)
async def heard_but_still_worked_on(s: Scene) -> None:
    await listening(s)
    s.p.cast("transcript", text=s.say("short"), final=False, wait=True)


@scene(TOP)
async def a_lot_heard_but_still_worked_on(s: Scene) -> None:
    await listening(s)
    s.p.cast("transcript", text=s.say("mail"), final=False, wait=True)


@scene(CARD)
async def an_answer_that_is_still_worked_on(s: Scene) -> None:
    await question(s)
    s.p.cast("mic", on=True, available=True, **{"from": "phone"})
    s.p.cast("transcript", text=s.say("sales"), final=False, wait=True)


@scene(TOP)
async def looking(s: Scene) -> None:
    s.state("thinking", s.tr("looking"))


@scene(TOP)
async def slow(s: Scene) -> None:
    s.state("thinking", s.tr("slow"))


@scene(TOP)
async def acting(s: Scene) -> None:
    s.state("acting", s.tr("do_click", s.say("send_button")), "3")


@scene(TOP)
async def acting_while_a_phone_is_listened_to(s: Scene) -> None:
    await listening(s, "phone")
    await acting(s)


@scene(TOP)
async def acting_with_a_long_name(s: Scene) -> None:
    s.state("acting", s.say("row"), "12")


@scene(CARD)
async def saying_something_meanwhile(s: Scene) -> None:
    s.state("acting", s.tr("do_scroll"), "5")
    s.p.cast("say", text=s.say("note"))


@scene(TOP)
async def adding_to_a_running_request(s: Scene) -> None:
    s.state("acting", s.tr("do_scroll"), "5")
    s.p.cast("show", focus=True)


@scene(TOP)
async def paused(s: Scene) -> None:
    s.state("paused", s.tr("paused"), s.tr("paused_sub"))


@scene(CARD)
async def confirm_send(s: Scene) -> None:
    s.confirm("send", s.tr("ask_detail", s.say("send_button"), s.say("mail_app")) + "\nTo: anan@example.com\n" + s.say("mail"))


@scene(CARD)
async def confirm_with_countdown(s: Scene) -> None:
    s.confirm("send", s.tr("ask_detail", s.say("send_button"), s.say("mail_app")), seconds=5)
    await asyncio.sleep(1.2)


@scene(CARD)
async def confirm_delete_again(s: Scene) -> None:
    s.confirm("delete", s.tr("ask_detail", "Delete forever", s.say("mail_app")), offer_all=True)


@scene(CARD)
async def confirm_command(s: Scene) -> None:
    s.confirm("command", "sudo apt remove --purge libreoffice-calc")


@scene((640, 0, 1280, 560))
async def confirm_long_command(s: Scene) -> None:
    s.confirm("command", "\n".join(["cd ~/reports && rm -rf ./old", "find . -name '*.tmp' -delete", "for f in 2026-*.csv; do", "  gzip -9 \"$f\" && mv \"$f.gz\" /mnt/backup/reports/december/",
                                    "done", "tar czf backup-2026-12.tar.gz ./2026 && echo เสร็จแล้ว"] + [f"rsync -a ./part-{n}/ server:/srv/archive/part-{n}/" for n in range(1, 16)]))


@scene(CARD)
async def question(s: Scene) -> None:
    s.state("ask", s.say("question"))
    s.p.cast("ask", id="a1", text=s.say("question"))


@scene(TOP)
async def done_without_a_word(s: Scene) -> None:
    s.state("done", s.tr("done"))


@scene(CARD)
async def done(s: Scene) -> None:
    s.state("done", s.say("done"))


@scene(CARD)
async def done_with_an_answer(s: Scene) -> None:
    s.state("done", s.say("answer"))


@scene(TOP)
async def stopped(s: Scene) -> None:
    s.state("acting", s.tr("do_scroll"), "2")
    await asyncio.sleep(0.3)
    s.state("done", s.tr("stopped"))


@scene(CARD)
async def problem_no_key(s: Scene) -> None:
    s.state("error", s.tr("no_key"), s.tr("no_key_sub"))


@scene(CARD)
async def problem_with_a_command(s: Scene) -> None:
    s.state("error", s.tr("own_brain"), s.tr("own_brain_sub"))


@scene(CARD)
async def problem_limit(s: Scene) -> None:
    s.state("error", s.tr("limit"), s.tr("limit_sub", "14:30"))


@scene(CARD)
async def problem_could_not_do_it(s: Scene) -> None:
    s.state("error", s.say("failed"))


@scene(TOP)
async def small_working(s: Scene) -> None:
    s.state("acting", s.tr("do_scroll"), "2")
    s.p.cast("hide")


@scene(TOP)
async def small_listening_to_a_phone(s: Scene) -> None:
    await listening(s, "phone")
    s.p.cast("hide")


@scene(TOP)
async def small_listening_to_another_computer(s: Scene) -> None:
    await listening(s, "laptop")
    s.p.cast("hide")


@scene(TOP)
async def small_working_for_a_phone(s: Scene) -> None:
    await listening(s, "phone")
    await small_working(s)


@scene(TOP)
async def small_waiting(s: Scene) -> None:
    s.state("paused", s.tr("paused"), "")
    s.p.cast("hide")


@scene(CARD)
async def small_done(s: Scene) -> None:
    await small_working(s)
    await asyncio.sleep(0.4)
    s.state("done", s.say("done"))


@scene(CARD)
async def paper_colours(s: Scene) -> None:
    s.p.cast("theme", background="#F6F3EC", text="#1C1E23", accent="#D9480F")
    s.confirm("pay", s.tr("ask_detail", "฿ 1,290", "Shop"), offer_all=False)


@scene((60, 0, 700, 420))
async def on_the_left(s: Scene) -> None:
    s.p.cast("settings", values={**VALUES, "language": s.language, "position": "left"}, options=OPTIONS, open=False)
    await asyncio.sleep(0.3)
    s.confirm("send", s.tr("ask_detail", s.say("send_button"), s.say("mail_app")))


@scene(SCREEN)
async def drawings(s: Scene) -> None:
    s.p.cast("mark", ops=[
        {"op": "circle", "x": 156, "y": 152, "r": 62, "label": s.say("here")},
        {"op": "box", "x": 300, "y": 190, "w": 540, "h": 150, "label": s.say("unread")},
        {"op": "arrow", "x": 1330, "y": 420, "x2": 860, "y2": 500, "label": s.say("note")},
        {"op": "draw", "path": "M1200 760 C1260 660 1320 860 1380 760 S1500 660 1560 760", "scale": 1.0, "label": ""},
        {"op": "text", "x": 1180, "y": 820, "label": "1. " + s.say("short")}])
    await asyncio.sleep(1.0)


@scene((480, 250, 1120, 610))
async def pointer(s: Scene) -> None:
    s.p.person(["move", 1300, 1000])
    s.state("acting", s.tr("do_click", s.say("send_button")), "3")
    await asyncio.sleep(0.5)
    s.p.cast("pointer", x=800, y=430, kind="move", label=s.say("unread"))
    s.p.person(*[step for i in range(1, 26) for step in (["move", 1300 + 12 * i, 1000 - 5.6 * i], ["wait", 0.012])])
    await asyncio.sleep(0.4)


@scene(WINDOW)
async def settings_general(s: Scene) -> None:
    await s.settings(0)


@scene(WINDOW)
async def settings_general_recording(s: Scene) -> None:
    await s.settings(0, theme={"background": "#0B2239", "text": "#EAF4FF", "accent": "#4CC2FF"})
    await s.in_settings(810, 218)
    s.p.person(["key", "ctrl+c"])
    await asyncio.sleep(0.3)


@scene(WINDOW)
async def settings_work(s: Scene) -> None:
    await s.settings(2, instructions=s.say("longer"))


async def voice(s: Scene, state: str = "ours", change: bool = False, **values: object) -> None:
    """The page about talking, while the speech recognition is in one of the states of tests/ui/pretend.py."""
    from tests.ui.pretend import hearing
    s.p.cast("speech", state="fetching" if state == "missing" else "here", share=0.43, why="", mb=665)
    s.p.cast("hearing", **hearing(state, s.language))
    await s.settings(3, **values)
    if change:
        await s.in_settings(805, 143)
        await asyncio.sleep(0.3)


@scene(WINDOW)
async def settings_voice(s: Scene) -> None:
    await voice(s)


@scene(WINDOW)
async def settings_voice_fine(s: Scene) -> None:
    await voice(s, mic_off_s=0, sentence_end_s=1.2, sensitivity="high")
    await s.in_settings(360, 543)
    await asyncio.sleep(0.5)


@scene(WINDOW)
async def settings_voice_choosing(s: Scene) -> None:
    await voice(s, change=True)


@scene(WINDOW)
async def settings_voice_choosing_with_a_key(s: Scene) -> None:
    await voice(s, "known", change=True)


@scene(WINDOW)
async def settings_voice_key(s: Scene) -> None:
    await voice(s, "key")


@scene(WINDOW)
async def settings_voice_connecting(s: Scene) -> None:
    await voice(s, "connecting")


@scene(WINDOW)
async def settings_voice_refused(s: Scene) -> None:
    await voice(s, "refused")


@scene(WINDOW)
async def settings_voice_gone(s: Scene) -> None:
    await voice(s, "gone")


@scene(WINDOW)
async def settings_voice_service(s: Scene) -> None:
    await voice(s, "service")


@scene(WINDOW)
async def settings_voice_connected(s: Scene) -> None:
    await voice(s, "good")


@scene(WINDOW)
async def settings_voice_address(s: Scene) -> None:
    await voice(s, "address")


@scene(WINDOW)
async def settings_voice_nobody_there(s: Scene) -> None:
    await voice(s, "nobody")


@scene(WINDOW)
async def settings_voice_runs_here(s: Scene) -> None:
    await voice(s, "offers")


@scene(WINDOW)
async def settings_voice_models(s: Scene) -> None:
    await voice(s, "models")


@scene(WINDOW)
async def settings_voice_at_home(s: Scene) -> None:
    await voice(s, "home")


@scene(WINDOW)
async def settings_voice_silent(s: Scene) -> None:
    await voice(s, "silent")


@scene(WINDOW)
async def settings_voice_spoiled(s: Scene) -> None:
    await voice(s, "spoiled")


@scene(WINDOW)
async def settings_voice_not_fetched(s: Scene) -> None:
    await voice(s, "missing")


@scene(WINDOW)
async def settings_work_fine(s: Scene) -> None:
    await s.settings(2, answer_wait_s=90, go_on_after=100, hand_wait_s=0.5)
    await s.in_settings(360, 662)
    await asyncio.sleep(0.5)


@scene(WINDOW)
async def settings_safety(s: Scene) -> None:
    await s.settings(4, confirm="countdown")


@scene(WINDOW)
async def settings_phone_first_time(s: Scene) -> None:
    await s.settings(5)
    s.p.cast("remote", on=True, url=ADDRESS, published=False, command="sudo tailscale serve --bg --https=8443 http://127.0.0.1:8899",
             error="", devices=[], connected=[])


@scene(WINDOW)
async def settings_phone(s: Scene) -> None:
    await s.settings(5)
    s.p.cast("remote", on=True, url=ADDRESS + "/#pair=K7M2QXPA", published=True, command="", error="", code="K7M2QXPA", expires_at=round(time.time() + 107),
             devices=[{"id": "1", "name": "iPhone", "seen_at": NOW - 3600}, {"id": "2", "name": "MacBook Pro", "seen_at": NOW - 400_000}], connected=["iPhone"])


@scene(WINDOW)
async def settings_history(s: Scene) -> None:
    await s.settings(6)
    steps = [("open \"Chrome\"", ""), ("url \"https://mail.example.com\"", ""), ("click 512 304 \"สมชาย ใจดี\"", ""), ("click 700 804 \"ตอบกลับ\"", "stale"),
             ("click 700 820 \"ตอบกลับ\"", ""), (f"type \"{s.say('mail')}\"", ""), ("click 300 900 \"Send\"", "")]
    s.p.cast("history", items=[
        {"asked": s.say("mail"), "result": "done", "text": s.say("done"), "seconds": 14.2, "at": NOW - 120, "steps": [{"line": line, "ok": not why, "why": why} for line, why in steps]},
        {"asked": s.say("longer"), "result": "stopped", "text": "", "seconds": 61, "at": NOW - 900, "steps": [{"line": "scroll 5 5 down 5", "ok": True, "why": ""}] * 12},
        {"asked": s.say("short"), "result": "fail", "text": s.say("failed"), "seconds": 133, "at": NOW - 90_000, "steps": [{"line": "look", "ok": True, "why": ""}]}])
    await asyncio.sleep(0.3)
    await s.in_settings(600, 140)


@scene(WINDOW)
async def settings_about(s: Scene) -> None:
    await s.settings(7)


@scene(WINDOW)
async def settings_narrow(s: Scene) -> None:
    await s.settings(0)
    await s.resize(540, 680)


# ------------------------------------------------------------------ taking the pictures


async def walk(player: Player, out: Path, languages: list[str], only: set[str]) -> dict[str, dict[str, Path]]:
    found: dict[str, dict[str, Path]] = {}
    for language in languages:
        s = Scene(player, language)
        for name, box, play in SCENES:
            if only and name not in only:
                continue
            await s.clean()
            await player.away(0.1)
            await play(s)
            await asyncio.sleep(0.55)
            if box == WINDOW:
                w = player.panel() or {}
                box = (w["x"], w["y"], w["x"] + w["w"], w["y"] + w["h"])
            file = out / f"{name}-{language}.png"
            picture = player.picture(box)
            (await picture if isinstance(player, ChromePlayer) else picture).save(file)
            found.setdefault(name, {})[language] = file
            if name.startswith("settings_"):
                player.person(["key", "Escape"], ["wait", 0.1], ["key", "Escape"])
            elif "typing" in name or "adding" in name:
                await s.unwrite()
            print(f"  {name} ({language})", flush=True)
    return found


def sheet(found: dict[str, dict[str, Path]], file: Path, columns: int, width: int) -> None:
    """All languages of a scene side by side, its name above."""
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 22)
    except OSError:                                     # with --chrome also on a Mac or on Windows
        font = ImageFont.load_default(22)
    gap, title, cells = 24, 40, []
    for name, files in found.items():
        pictures = []
        for f in files.values():
            with Image.open(f) as im:
                pictures.append(im.resize((width, round(im.height * width / im.width)), Image.LANCZOS))
        cell = Image.new("RGB", (len(pictures) * (width + gap), title + max(p.height for p in pictures)), "#3A3F4A")
        ImageDraw.Draw(cell).text((4, 8), name.replace("_", " "), "#FFFFFF", font=font)
        for i, p in enumerate(pictures):
            cell.paste(p, (i * (width + gap), title))
        cells.append(cell)
    rows = [cells[i:i + columns] for i in range(0, len(cells), columns)]
    whole = Image.new("RGB", (columns * max(c.width for c in cells) + gap, sum(max(c.height for c in r) + gap for r in rows)), "#3A3F4A")
    y = gap // 2
    for r in rows:
        x = gap // 2
        for c in r:
            whole.paste(c, (x, y))
            x += max(cell.width for cell in cells)
        y += max(c.height for c in r) + gap
    whole.save(file)
    print(f"{file}  {whole.width}x{whole.height}")


async def in_chrome(a: argparse.Namespace, out: Path, only: set[str]) -> dict[str, dict[str, Path]]:
    from tests.ui.desktop import Desktop
    from tests.ui.pages import chrome

    async with chrome() as b, Desktop(b) as desktop:
        player = ChromePlayer(desktop)
        try:
            return await walk(player, out, a.languages.split(","), only)
        finally:
            await player.stop()
            for line in player.log:
                print("the ui said:", line)


async def on_a_desk(a: argparse.Namespace, out: Path, only: set[str]) -> dict[str, dict[str, Path]]:
    from . import desk as desks
    from .fixtures.server import Site

    desk, _ = desks.start(a.desk, desks.Options(wallpaper=str(WALLPAPER) if WALLPAPER.exists() else desks.COLOUR, animations=True),
                          owner=0 if a.keep else os.getpid())
    site = Site()
    try:
        url = site.start()
        close_overview(desk)
        desk.spawn(["google-chrome", "--start-maximized", url + "mail/"], log="chrome")
        player = Player(desk)
        for _ in range(100):
            await asyncio.sleep(0.2)
            if any("hrome" in w["app"] for w in player.windows()):
                break
        await asyncio.sleep(2.5)
        await player.start()
        try:
            return await walk(player, out, a.languages.split(","), only)
        finally:
            await player.stop()
            for line in player.log:
                print("the ui said:", line)
    finally:
        site.stop()
        if not a.keep:
            desk.stop()


async def run(a: argparse.Namespace) -> int:
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    known = {name for name, _, _ in SCENES}
    only = set(filter(None, a.only.split(",")))
    if only - known:
        print(f"there is no scene called {', '.join(sorted(only - known))}; there are: {', '.join(name for name, _, _ in SCENES)}", file=sys.stderr)
        return 2
    found = await (in_chrome if a.chrome else on_a_desk)(a, out, only)
    for name, parts, columns, width in (("bar", [n for n in found if not n.startswith("settings_") and n != "drawings"], 2, 560),
                                        ("settings", [n for n in found if n.startswith("settings_")], 1, 900), ("drawings", [n for n in found if n == "drawings"], 1, 1200)):
        if parts:
            sheet({n: found[n] for n in parts}, out / f"sheet-{name}.png", columns, width)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.ui_gallery", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "khubin" / "ui-gallery"))
    ap.add_argument("--only", default="", help="names of scenes, with commas")
    ap.add_argument("--languages", default="th,en")
    ap.add_argument("--chrome", action="store_true", help="in Chrome instead of on a virtual desktop")
    ap.add_argument("--desk", default="gallery")
    ap.add_argument("--keep", action="store_true", help="leave the virtual desktop running")
    return asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
