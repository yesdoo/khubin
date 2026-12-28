"""Try the page for phone and Mac without an AI: the real server, a made-up desktop, and answers that follow a script.

    python -m bench.remote_demo [--port 8899] [--language en] [--lock-after 600] [--origin https://...:8443]

It prints an address with a pairing code: open it in a browser on this computer. What you ask for decides what happens:

    anything            answers a mail: some steps, a question before sending, done
    ask / ถาม           the AI wants to know something
    command / คำสั่ง     a command of many lines that needs a yes
    five / ห้า           five questions in a row; from the second on one yes can cover the rest
    countdown / นับ     sending that goes ahead by itself after 8 seconds, unless you begin to write or speak
    guide / สอน         shows a spot and waits until it was clicked
    pause / เดี๋ยว       waits for "continue"
    long / ยาว          very long texts
    error / พัง          a problem that can be tried again
    limit / โควตา        the usage limit is reached
    english / ไทย       the language of the app changes

Speaking works too: while sound comes in, a prepared sentence appears word by word. Nothing is sent anywhere.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import itertools
import logging
import math
import struct
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from PIL import Image, ImageDraw

from khubin.core import quick
from khubin.core.session import PICTURE
from khubin.core.texts import tr
from khubin.remote.access import Limits
from khubin.remote.server import PORT, Remote

PICTURES = Path(__file__).resolve().parents[1] / "tests" / "remote_pages"
SIZE = (1920, 1080)
ARROW = ((0, 0), (0, 34), (8, 26), (14, 40), (21, 37), (15, 24), (25, 24))
ORANGE = (255, 122, 26)
BODY = (1150, 630, 1680, 730)                   # where the text of the mail appears
LOUD = 900                                      # of 32767: somebody speaks
WORD = 14                                       # packets of 20 ms that one word takes
SILENCE = 30                                    # packets after which a sentence is over
MIC_OFF_AFTER = 60                              # seconds

MAIL, REPLY, WRITE, SEND = (576, 425), (1071, 607), (1421, 700), (1189, 902)

SPOKEN = {"th": "ช่วย ตอบเมล คุณวิชัย ว่า จะส่ง ใบเสร็จ ให้ เช้า วันจันทร์", "en": "Reply to Wichai that he gets the receipts on Monday morning"}

# (Thai, English)
SAYS = {
    "found": ("เจออีเมลของคุณวิชัยแล้ว กำลังเขียนตอบ", "Found the mail from Wichai. Writing the answer"),
    "mail": ("เอกสารปิดงบเดือนธันวาคม", "Year-end documents"),
    "reply": ("ตอบกลับ", "Reply"), "field": ("ช่องข้อความ", "Message"), "send": ("ส่ง", "Send"),
    "text": ("เรียนคุณวิชัย ผมจะส่งใบเสร็จตัวจริงให้ภายในเช้าวันจันทร์ครับ", "Dear Wichai, you will have the original receipts on Monday morning."),
    "to": ("ถึง: วิชัย ทองดี <wichai.t@baanrao.example>", "To: Wichai Thongdee <wichai.t@baanrao.example>"),
    "ai_mail": ("ส่งคำตอบถึงคุณวิชัย ว่าจะให้ใบเสร็จตัวจริงเช้าวันจันทร์", "Sends Wichai the answer that he gets the original receipts on Monday"),
    "ai_command": ("สำรองใบเสนอราคาของปี 2026 แล้วลบของปี 2024", "Makes a backup of the quotations of 2026, then deletes those of 2024"),
    "sent": ("ตอบคุณวิชัยแล้ว บอกว่าจะส่งใบเสร็จตัวจริงให้ภายในเช้าวันจันทร์", "Answered Wichai: he gets the original receipts on Monday morning."),
    "not_sent": ("เขียนตอบไว้แล้ว แต่ยังไม่ได้ส่ง", "The answer is written but was not sent."),
    "which": ("มีคุณสมชายสองคนในรายชื่อ: สมชาย ใจดี (ฝ่ายขาย) กับ สมชาย รักไทย (บัญชี) จะส่งถึงคนไหนครับ?", "There are two people called Somchai: Jaidee in Sales and Rakthai in Accounting. Which one?"),
    "thanks": ("ได้เลย เลือก {0} แล้ว", "All right, {0} it is"),
    "file": ("ใบเสนอราคา_{0}.pdf", "quotation_{0}.pdf"), "trash": ("ลบถาวร", "Delete forever"),
    "cleaned": ("ลบไฟล์เก่าแล้ว {0} ไฟล์", "{0} old files are deleted"),
    "spot": ("กดปุ่ม “เขียนจดหมาย” ตรงที่วงไว้", "Click “Compose”, where the circle is"),
    "learned": ("ถูกต้อง ครั้งหน้าเริ่มจากปุ่มนี้ได้เลย", "Exactly. Next time start with this button"),
    "ran": ("สำรองไฟล์และลบของเก่าเรียบร้อย", "The backup is made and the old files are gone"),
    "long": ("สรุปให้แล้วครับ วันนี้มีอีเมลที่ยังไม่ได้อ่าน 7 ฉบับ เรื่องที่ต้องตอบก่อนคือเอกสารปิดงบของคุณวิชัยซึ่งต้องได้ใบเสร็จภายในวันจันทร์ ใบเสนอราคา QT-2026-118 ของ ACME "
             "ยอดรวม 48,150 บาทที่รออนุมัติ และประกาศปิดระบบบัญชีคืนวันเสาร์เวลา 22:00–02:00 น. ส่วนที่เหลือเป็นโปรโมชั่นกับเรื่องลาพักร้อนของคุณสมชายวันที่ 29–30 ธันวาคม ซึ่งไม่ต้องรีบ",
             "Here is the summary. There are 7 unread mails. First comes Wichai, who needs the receipts by Monday to close the books, then the quotation QT-2026-118 from ACME over 48,150 baht that waits for "
             "approval, and the notice that the accounting system is off on Saturday night from 22:00 to 02:00. The rest are offers and Somchai's holiday on 29 and 30 December, neither of them urgent."),
}
COMMAND = """cd ~/Documents/ใบเสนอราคา && tar czf ~/backup/quotations-2026-12.tar.gz ./2026
find ~/Downloads -name '*.tmp' -mtime +30 -delete
rm -rf ~/Documents/ใบเสนอราคา/2024
rsync -a --delete ~/backup/ /media/backup/khubin/
du -sh ~/backup /media/backup/khubin
journalctl --user --since today | grep -i error | tail -n 20
echo เสร็จแล้ว"""


class Desktop:
    """Pictures of a real desktop, with a pointer that moves and a text that is being written."""

    def __init__(self) -> None:
        self.scenes = {n: Image.open(PICTURES / f"desk-{n}.webp").convert("RGB") for n in ("inbox", "mail", "reply", "written", "sent")}
        self.scene, self.written = "inbox", 0.0
        self.at: tuple[float, float] = (1300, 820)
        self.ring: tuple[int, int] | None = None

    def picture(self) -> bytes:
        im = self.scenes[self.scene].copy()
        if self.scene == "reply" and self.written:
            x0, y0, x1, y1 = BODY
            for i in range(3):                  # line after line
                share = min(1.0, max(0.0, self.written * 3 - i))
                top, bottom = y0 + (y1 - y0) * i // 3, y0 + (y1 - y0) * (i + 1) // 3
                box = (x0, top, max(x0 + 1, round(x0 + (x1 - x0) * share)), bottom)
                im.paste(self.scenes["written"].crop(box), box[:2])
        d = ImageDraw.Draw(im)
        if self.ring:
            x, y = self.ring
            d.ellipse((x - 40, y - 40, x + 40, y + 40), outline=ORANGE, width=5)
        d.polygon([(self.at[0] + x, self.at[1] + y) for x, y in ARROW], fill=(12, 14, 18), outline=(255, 255, 255))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=80)
        return out.getvalue()


class Demo:
    """The core that the page talks to; see Hub in khubin/remote/server.py."""

    def __init__(self, language: str):
        self.language, self.remote, self.desk = language, None, Desktop()
        self.state, self.text, self.mic, self.card = "idle", "", False, None
        self.ids = itertools.count(1)
        self.changed_at = 0.0
        self._answer: asyncio.Future | None = None
        self._ahead: asyncio.TimerHandle | None = None      # goes ahead by itself
        self._resumed = asyncio.Event()
        self._work: asyncio.Task | None = None
        self._film: asyncio.Task | None = None
        self._all, self._steps, self._again = False, 0, self._mail
        self._heard = self._quiet = 0
        self._loud_at = 0.0

    # ---------------------------------------------------------------- what the page asks for

    def submit(self, text: str, spoken: bool = False) -> None:
        word = quick.word_for(text)
        if self.card and self.card["card"] == "ask":
            return self.reply(self.card["id"], text)
        if self.card and word in ("yes", "no", "resume"):
            return self._settle(word != "no")
        if word == "stop":
            return self.stop()
        if word == "resume" and self.state in ("paused", "error"):
            return self.resume()
        self._begin(self._which(text.lower()))

    def stop(self) -> None:
        busy = bool(self._work and not self._work.done())
        if busy:
            self._work.cancel()
        elif self.state != "idle":
            self._show("idle")

    def resume(self) -> None:
        if self.state == "error":
            self._begin(self._again)
        self._resumed.set()

    def answer(self, id: str, yes: bool, all_: bool = False) -> None:
        if self.card and self.card["id"] == id:
            self._all = self._all or (yes and all_)
            self._settle(yes)

    def reply(self, id: str, text: str) -> None:
        if self.card and self.card["id"] == id:
            self._settle(text)

    def shown(self, id: str) -> None:
        """Nothing depends on it here: the prepared sentences answer no question."""

    def drafting(self, on: bool) -> None:
        if self._ahead:
            self._ahead.cancel()
            self._ahead, self.card["seconds"] = None, None
            self._tell_card()

    def listen(self, on: bool, dropped: bool = False, device: str = "") -> None:
        if dropped:
            self._heard = self._quiet = 0
        self.mic, self._loud_at = on, time.monotonic()
        self.tell("mic", on=on, available=False, **{"from": "phone" if on else ""})
        if self.state in ("idle", "listening"):
            self._show("listening" if on else "idle", tr(self.language, "listening") if on else "")

    def pcm(self, data: bytes) -> None:
        for i in range(0, len(data) - 639, 640):
            values = struct.unpack("<320h", data[i:i + 640])
            loud = math.sqrt(sum(v * v for v in values) / 320) > LOUD
            self._hear(loud)

    def watch_screen(self, on: bool, fps: int = 10) -> None:
        if self._film:
            self._film.cancel()
        self._film = asyncio.create_task(self._send_pictures(fps)) if on else None

    def now(self) -> dict:
        return {"state": self.state, "text": self.text, "mic": self.mic, "card": self.card, "language": self.language}

    def changed(self) -> None:
        print("connected:", ", ".join(self.remote.connected) or "nobody", "| paired:", ", ".join(d["name"] for d in self.remote.devices) or "nobody", flush=True)

    # ---------------------------------------------------------------- the picture and the ears

    async def _send_pictures(self, fps: int) -> None:
        before, tick = b"", 0
        while True:
            now = await asyncio.to_thread(self.desk.picture)
            if now != before or tick == 0:
                self.remote.frame(now, SIZE)
            before, tick = now, tick + 1
            await asyncio.sleep(1 / fps)

    def _hear(self, loud: bool) -> None:
        words = SPOKEN[self.language].split()
        gap = "" if self.language == "th" else " "
        if loud:
            self.drafting(True)
            self._loud_at, self._quiet = time.monotonic(), 0
            self._heard += 1
            if self._heard % WORD == 0 and self._heard // WORD <= len(words):
                self.tell("transcript", text=gap.join(words[:self._heard // WORD]), final=False)
        elif self._heard:
            self._quiet += 1
            if self._quiet == SILENCE:
                text = gap.join(words[:max(1, self._heard // WORD)])
                self._heard = self._quiet = 0
                self.tell("transcript", text=text, final=True)
                self.submit(text, spoken=True)
        elif self.mic and time.monotonic() - self._loud_at > MIC_OFF_AFTER:
            self.listen(False)

    # ---------------------------------------------------------------- telling the page what the bar would be told

    def tell(self, event: str, /, **p: Any) -> None:
        if self.remote:
            self.remote.event(event, **p)

    def say(self, key: str, *args: object) -> str:
        return SAYS[key][self.language != "th"].format(*args)

    def _show(self, state: str, text: str = "", sub: str = "") -> None:
        self.state, self.text = state, text
        self.tell("state", state=state, text=text, sub=sub)

    # ---------------------------------------------------------------- one request

    def _which(self, text: str) -> Callable[[], Awaitable[str]]:
        for words, act in (("ask ถาม", self._ask), ("command คำสั่ง", self._command), ("five ห้า", self._five), ("countdown นับ", self._countdown),
                           ("guide สอน", self._guide), ("pause เดี๋ยว", self._pause), ("long ยาว", self._long), ("error พัง", self._error),
                           ("limit โควตา", self._limit), ("english ไทย", self._language)):
            if any(w in text for w in words.split()):
                return act
        return self._mail

    def _begin(self, act: Callable[[], Awaitable[str]]) -> None:
        if self._work and not self._work.done():
            self._work.cancel()
        self._all, self._again = False, act
        self._work = asyncio.create_task(self._run(act))

    async def _run(self, act: Callable[[], Awaitable[str]]) -> None:
        started, self._steps, result, text = time.monotonic(), 0, "stopped", ""
        try:
            self._show("thinking", tr(self.language, "looking"))
            await asyncio.sleep(0.9)
            text = await act()
            result = "fail" if self.state == "error" else "done"
        except asyncio.CancelledError:
            pass
        finally:
            self._close()
            self.tell("task", result=result, text=text, seconds=round(time.monotonic() - started, 2), actions=self._steps)
            if result != "fail":
                self._show("done", text or tr(self.language, "stopped" if result == "stopped" else "done"))
                asyncio.get_running_loop().call_later(6 if text else 1.8, self._rest, self._work)

    def _rest(self, work: asyncio.Task | None) -> None:
        if work is self._work and self.state == "done":
            self._show("listening" if self.mic else "idle", tr(self.language, "listening") if self.mic else "")

    async def _step(self, verb: str, label: str, at: tuple[int, int] | None = None, scene: str = "", ok: bool = True) -> None:
        self._steps += 1
        self._show("acting", tr(self.language, "do_" + verb, label if verb != "type" else f"“{label[:40]}…”"), str(self._steps))
        if at:
            x0, y0 = self.desk.at
            for i in range(1, 7):               # as quick as the real pointer
                k = 1 - (1 - i / 6) ** 3
                self.desk.at = (x0 + (at[0] - x0) * k, y0 + (at[1] - y0) * k)
                await asyncio.sleep(0.05)
        if scene:
            self.desk.scene, self.desk.written = scene, 0.0
        k = PICTURE[0] / SIZE[0]
        self.tell("action", n=self._steps, verb=verb, label=label, x=round(at[0] * k) if at else None, y=round(at[1] * k) if at else None, ok=ok, err="" if ok else "stale")
        await asyncio.sleep(0.75)

    async def _wait_for(self, what: str, /, **card: Any) -> Any:
        loop = asyncio.get_running_loop()
        self._answer = loop.create_future()
        self.card = {"card": what, "id": f"c{next(self.ids)}", **card}
        self._show("acting" if what == "guide" else what, card.get("title") or card.get("text", ""))
        self._tell_card()
        if card.get("seconds"):
            self._ahead = loop.call_later(card["seconds"], self._settle, True)
        try:
            return await self._answer
        finally:
            self._close()

    def _tell_card(self) -> None:
        self.tell(self.card["card"], **{k: v for k, v in self.card.items() if k != "card"})

    async def _confirm(self, kind: str, detail: str, said: str = "", seconds: float | None = None, offer_all: bool = False) -> bool:
        """said: what the AI says about it, which stands apart from the facts."""
        return self._all or await self._wait_for("confirm", title=tr(self.language, "ask_" + kind), detail=detail, note=tr(self.language, "ai_says", self.say(said)) if said else "",
                                                 kind=kind, seconds=seconds, offer_all=offer_all)

    def _settle(self, answer: Any) -> None:
        if self._answer and not self._answer.done():
            self._answer.set_result(answer)

    def _close(self) -> None:
        self.desk.ring = None
        if self._ahead:
            self._ahead.cancel()
            self._ahead = None
        if self.card:
            card, self.card = self.card, None
            self.tell("close_card", id=card["id"])

    # ---------------------------------------------------------------- the scripts

    async def _write_mail(self) -> None:
        self.desk.scene = "inbox"
        await self._step("click", self.say("mail"), MAIL, "mail")
        await self._step("click", self.say("reply"), REPLY, "reply")
        self.tell("say", text=self.say("found"))
        await self._step("click", self.say("field"), WRITE)
        self._show("acting", tr(self.language, "do_type", f"“{self.say('text')[:40]}…”"), str(self._steps + 1))
        for i in range(1, 13):
            self.desk.written = i / 12
            await asyncio.sleep(0.09)
        await self._step("type", self.say("text"))
        self.desk.ring = SEND

    async def _send_mail(self, seconds: float | None = None) -> str:
        await self._write_mail()
        detail = tr(self.language, "ask_detail", self.say("send"), "นกพิราบเมล") + f"\n{self.say('to')}\n{self.say('text')}"
        if not await self._confirm("send", detail, "ai_mail", seconds):
            return self.say("not_sent")
        await self._step("click", self.say("send"), SEND, "sent")
        return self.say("sent")

    async def _mail(self) -> str:
        return await self._send_mail()

    async def _countdown(self) -> str:
        return await self._send_mail(8)

    async def _ask(self) -> str:
        name = await self._wait_for("ask", text=self.say("which"))
        await self._step("click", str(name)[:40], MAIL)
        return self.say("thanks", name)

    async def _command(self) -> str:
        await self._step("open", "Terminal")
        if not await self._confirm("command", COMMAND, "ai_command"):
            return ""
        await self._step("key", "enter")
        return self.say("ran")

    async def _five(self) -> str:
        done = 0
        for i in range(1, 6):
            detail = tr(self.language, "ask_detail", self.say("trash"), self.say("file", f"2024-0{i}"))
            if await self._confirm("delete", detail, offer_all=i > 1):
                done += 1
                await self._step("click", self.say("trash"), (640 + 40 * i, 420 + 30 * i))
        return self.say("cleaned", done)

    async def _guide(self) -> str:
        x, y = 288, 265
        self.desk.ring = (x, y)
        k = PICTURE[0] / SIZE[0]
        self.tell("guide", x=round(x * k), y=round(y * k), r=40, label=self.say("spot"))
        await self._wait_for("guide", text=self.say("spot"))
        return self.say("learned")

    async def _pause(self) -> str:
        await self._step("click", self.say("mail"), MAIL, "mail")
        self._resumed.clear()
        self._show("paused", tr(self.language, "paused"), tr(self.language, "paused_sub"))
        await self._resumed.wait()
        await self._step("click", self.say("reply"), REPLY, "reply")
        return ""

    async def _long(self) -> str:
        for i in range(9):
            await self._step("click", self.say("long")[i * 9:i * 9 + 70], (500 + 90 * i, 300 + 60 * i), ok=i != 4)
        return self.say("long")

    async def _error(self) -> str:
        await self._step("click", self.say("mail"), MAIL)
        self._again = self._mail
        self._show("error", tr(self.language, "overloaded"))
        return tr(self.language, "overloaded")

    async def _limit(self) -> str:
        at = time.time() + 7200
        self.tell("usage", limit="five_hour", used=0.97, resets_at=round(at), warning=True)
        self._show("error", tr(self.language, "limit"), tr(self.language, "limit_sub", time.strftime("%H:%M", time.localtime(at))))
        return tr(self.language, "limit")

    async def _language(self) -> str:
        self.language = "en" if self.language == "th" else "th"
        await asyncio.sleep(1.2)
        return ""


async def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--origin", help="the address in the browser, when it is not http://localhost:PORT")
    p.add_argument("--owner", help="the Tailscale login that may use it; needed for an https origin")
    p.add_argument("--language", choices=("th", "en"), default="th")
    p.add_argument("--lock-after", type=float, default=600, metavar="SECONDS")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    demo = Demo(a.language)
    demo.remote = Remote(demo, origin=a.origin or f"http://localhost:{a.port}", owner=a.owner, devices=[], port=a.port, language=a.language,
                         limits=Limits(idle_s=a.lock_after))
    await demo.remote.start()
    try:
        while True:
            if not demo.remote.connected:
                print("open", demo.remote.new_code()["url"], flush=True)
            await asyncio.sleep(110)
    finally:
        await demo.remote.stop()


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
