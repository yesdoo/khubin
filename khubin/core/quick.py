"""Things so plain that asking the AI would only make them slow: "stop", "เลื่อนลง", "ปิดแท็บ".

Only a sentence that consists of nothing but the command counts, after polite words
are taken off. "เลื่อนลงไปหาราคา" is not "เลื่อนลง": it goes to the AI.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .. import host
from .actions import Action
from .words import TERMINALS

BROWSERS = re.compile(r"chrome|chromium|firefox|brave|edge|vivaldi|opera|epiphany|librewolf|navigator|safari", re.I)
BROWSERS_AND_FILES = re.compile(BROWSERS.pattern + r"|nautilus|files|nemo|thunar|dolphin|\bfinder\b|\bexplorer\b", re.I)
NO_TERMINAL = re.compile(rf"^(?!.*(?:{TERMINALS.pattern})).", re.I)             # there Ctrl+C ends the program that runs


@dataclass
class Quick:
    actions: list[Action] = field(default_factory=list)
    maybe: bool = False             # may turn out not to fit (no such program): then the AI gets the sentence


_POLITE_END = re.compile(r"(?:\s|ครับผม|ครับ|คับ|ค่ะ|คะ|ค้า|จ้ะ|จ้า|นะ|หน่อย|ที|ด้วย|สิ|ซิ|เลย|please|now|thanks|thank you)+$")
_POLITE_START = re.compile(r"^(?:\s|ช่วย|รบกวน|ขอ|please|can you|could you|hey|เฮ้)+")


def plain(text: str) -> str:
    """The sentence without punctuation, capitals and politeness."""
    s = re.sub(r"[.,!?;:…“”\"'()\[\]]+", " ", text.lower())
    s = re.sub(r"\s+", " ", s).strip()
    full = s
    s = _POLITE_END.sub("", s)
    s = _POLITE_START.sub("", s)
    return s or full


def _set(*phrases: str) -> set[str]:
    return {plain(p) for p in phrases} | {p.lower() for p in phrases}


ENOUGH = _set("พอ", "พอแล้ว", "พอก่อน", "enough")                     # it stops the work, but to a question of the AI it is an answer
STOP = ENOUGH | _set("หยุด", "หยุดก่อน", "หยุดทำ", "หยุดทำงาน", "หยุดได้แล้ว", "หยุดเดี๋ยวนี้", "หยุดทันที", "หยุดทุกอย่าง", "ไม่ต้องทำแล้ว", "เลิกทำงาน", "stop",
                     "stop it", "stop now", "stop that", "stop everything", "abort", "สต็อป", "สต๊อป")
PAUSE = _set("เดี๋ยว", "เดี๋ยวก่อน", "รอก่อน", "รอ", "รอเดี๋ยว", "รอแป๊บ", "รอแป๊บนึง", "รอสักครู่", "แป๊บ", "แป๊บนึง", "แป๊บหนึ่ง", "หยุดชั่วคราว",
             "wait", "hold on", "hang on", "wait a second", "wait a minute", "pause", "one moment")
RESUME = _set("ทำต่อ", "ต่อ", "ต่อเลย", "ไปต่อ", "ไปต่อเลย", "ต่อได้", "ต่อได้เลย", "ทำต่อเลย", "ทำต่อได้", "ทำต่อได้เลย", "continue", "go on", "resume",
              "carry on", "keep going", "ถัดไป", "ต่อไป", "next", "เสร็จแล้ว", "กดแล้ว", "คลิกแล้ว", "done", "ok next",
              "ลองใหม่", "ลองอีกครั้ง", "ลองอีกที", "try again", "retry")
YES = _set("ได้", "ได้เลย", "ใช่", "ใช่เลย", "เอาเลย", "ทำเลย", "ลุยเลย", "ไปเลย", "ตกลง", "โอเค", "โอเคเลย", "จัดไป", "จัดเลย", "ยืนยัน",
           "yes", "yeah", "yep", "yup", "ok", "okay", "sure", "go ahead", "do it", "go for it", "confirm")
# Thai people answer "ส่งเลยไหม" with the verb itself. Such a verb is a yes to its own question only: "ลบเลย" never sends.
OWN_YES = {
    "send": _set("ส่งเลย", "ส่งได้", "ส่งได้เลย", "ส่งไปเลย", "ส่งไปได้เลย", "กดส่งเลย", "โอเคส่งเลย", "send it", "go ahead and send it"),
    "publish": _set("โพสต์เลย", "เผยแพร่เลย", "แชร์เลย", "post it", "publish it", "share it"),
    "delete": _set("ลบเลย", "ลบได้", "ลบได้เลย", "ลบไปเลย", "ลบทิ้งเลย", "delete it", "remove it"),
    "cancel": {"ยกเลิกเลย", "ยกเลิกได้เลย", "ยกเลิกไปเลย", "cancel it"},           # but "ยกเลิก" alone is a no
    "pay": _set("จ่ายเลย", "ชำระเลย", "สั่งเลย", "ซื้อเลย", "โอนเลย", "จองเลย", "pay it", "buy it", "order it", "book it"),
    "account": _set("อนุญาต", "อนุญาตเลย", "ติดตั้งเลย", "ยอมรับ", "allow", "allow it", "install it", "accept"),
    "command": _set("รันเลย", "รันได้เลย", "run it"),
    "discard": _set("ไม่ต้องบันทึก", "ทิ้งเลย", "discard it", "don't save"),
    "overwrite": _set("แทนที่เลย", "ทับเลย", "เขียนทับเลย", "replace it", "overwrite it"),
    "power": _set("ปิดเลย", "ปิดเครื่องเลย", "รีสตาร์ตเลย", "ออกเลย"),
}
YES = YES.union(*(words for kind, words in OWN_YES.items() if kind != "cancel"))
NO = _set("ไม่", "ไม่ใช่", "ไม่ต้อง", "ไม่เอา", "ไม่ทำ", "ไม่ส่ง", "ไม่ลบ", "ยังไม่ต้อง", "ยังไม่ส่ง", "อย่า", "อย่าส่ง", "อย่าลบ", "อย่าเพิ่ง", "อย่าเพิ่งส่ง", "ยกเลิก", "ไม่ต้องส่ง", "ไม่ต้องลบ", "ไม่รัน", "ยัง", "ยังก่อน",
          "no", "nope", "don't", "dont", "do not", "cancel", "don't send", "don't send it", "not yet")
CLEAR = _set("ลบที่วาด", "ลบที่วาดออก", "ลบวงออก", "เอาวงออก", "เคลียร์จอ", "ล้างที่วาด", "clear", "clear the screen", "clear drawings", "remove the circles", "remove the notes")
MUTE = _set("ปิดไมค์", "ปิดไมโครโฟน", "หยุดฟัง", "ไม่ต้องฟังแล้ว", "mute", "stop listening", "turn off the microphone")
KRAP = {"ครับ", "ครับผม", "คับ", "ค่ะ", "จ้ะ", "จ้า"}                   # alone it is a yes; with other words it adds nothing
MURMUR = {"เอ่อ", "อืม", "อือ", "เออ", "อ่า", "อ๋อ", "um", "uh", "hmm", "mm"}         # never a yes: one makes these sounds while reading the card


def _key(keys: str, n: int = 1) -> Action:
    return Action("key", text=keys, n=n, raw=f"key {keys}" + (f" {n}" if n > 1 else ""))


def _scroll(direction: str, n: int) -> Action:
    return Action("scroll", direction=direction, n=n, raw=f"scroll {direction} {n}")


Row = tuple[set[str], list[Action], re.Pattern | None]


def table(here: Any) -> list[Row]:
    """phrase -> (actions, programs in which it means this; None: everywhere). here: the words of a system, see host/"""
    cmd, keys = here.KEYS["command"], here.KEYS
    return [
        (_set("เลื่อนลง", "เลื่อนลงอีก", "ลงอีก", "เลื่อนลงมา", "scroll down", "scroll down more", "page down", "down"), [_scroll("down", 8)], None),
        (_set("เลื่อนขึ้น", "เลื่อนขึ้นอีก", "ขึ้นอีก", "เลื่อนขึ้นไป", "scroll up", "scroll up more", "page up", "up"), [_scroll("up", 8)], None),
        (_set("เลื่อนลงนิดนึง", "เลื่อนลงนิดหนึ่ง", "เลื่อนลงนิดหน่อย", "เลื่อนลงอีกนิด", "ลงอีกนิด", "scroll down a bit", "scroll down a little"), [_scroll("down", 3)], None),
        (_set("เลื่อนขึ้นนิดนึง", "เลื่อนขึ้นนิดหนึ่ง", "เลื่อนขึ้นนิดหน่อย", "เลื่อนขึ้นอีกนิด", "ขึ้นอีกนิด", "scroll up a bit", "scroll up a little"), [_scroll("up", 3)], None),
        (_set("ไปบนสุด", "ขึ้นบนสุด", "เลื่อนขึ้นบนสุด", "กลับไปบนสุด", "scroll to top", "scroll to the top", "go to the top", "go to top"), [_key(keys["top"])], BROWSERS),
        (_set("ไปล่างสุด", "ลงล่างสุด", "เลื่อนลงล่างสุด", "scroll to bottom", "scroll to the bottom", "go to the bottom", "go to bottom"), [_key(keys["bottom"])], BROWSERS),
        (_set("ย้อนกลับ", "กลับ", "กลับไป", "กลับหน้าเดิม", "กลับไปหน้าที่แล้ว", "go back", "back"), [_key(keys["back"])], BROWSERS_AND_FILES),
        (_set("ไปหน้าถัดไป", "go forward", "forward"), [_key(keys["forward"])], BROWSERS_AND_FILES),
        (_set("รีเฟรช", "รีโหลด", "โหลดใหม่", "refresh", "reload", "reload the page", "refresh the page"), [_key(keys["reload"])], BROWSERS),
        (_set("แท็บใหม่", "เปิดแท็บใหม่", "new tab", "open a new tab", "open new tab"), [_key(f"{cmd}+t")], BROWSERS),
        (_set("ปิดแท็บ", "ปิดแท็บนี้", "close tab", "close this tab", "close the tab"), [_key(f"{cmd}+w")], BROWSERS),
        (_set("เปิดแท็บที่เพิ่งปิด", "เปิดแท็บที่ปิดไป", "reopen tab", "reopen closed tab"), [_key(f"{cmd}+shift+t")], BROWSERS),
        (_set("แท็บถัดไป", "แท็บต่อไป", "next tab"), [_key("ctrl+tab")], BROWSERS),
        (_set("แท็บก่อนหน้า", "แท็บที่แล้ว", "previous tab", "last tab"), [_key("ctrl+shift+tab")], BROWSERS),
        (_set("ซูมเข้า", "ขยายหน้าจอ", "zoom in"), [_key(f"{cmd}+plus")], BROWSERS),
        (_set("ซูมออก", "ย่อหน้าจอ", "zoom out"), [_key(f"{cmd}+minus")], BROWSERS),
        (_set("เต็มจอ", "fullscreen", "full screen"), [_key(keys["full_screen"])], BROWSERS),
        (_set("คัดลอก", "ก๊อป", "ก๊อปปี้", "copy", "copy it", "copy that"), [_key(f"{cmd}+c")], NO_TERMINAL),
        (_set("วาง", "paste", "paste it"), [_key(f"{cmd}+v")], NO_TERMINAL),
        (_set("เลือกทั้งหมด", "select all"), [_key(f"{cmd}+a")], NO_TERMINAL),
        (_set("เลิกทำ", "อันดู", "undo", "undo that"), [_key(f"{cmd}+z")], NO_TERMINAL),
        (_set("บันทึก", "เซฟ", "save", "save it"), [_key(f"{cmd}+s")], re.compile(rf"^(?!.*(?:{TERMINALS.pattern}|{BROWSERS.pattern})).", re.I)),
        (_set("กด enter", "enter", "press enter", "กดเอนเทอร์", "เอนเทอร์"), [_key("enter")], None),
        (_set("กด esc", "กด escape", "escape", "press escape", "esc"), [_key("escape")], None),
    ]


_TABLE = table(host)

# "open the report" speaks of something on the screen, "open Chrome" of a program.
_OPEN = re.compile(r"^(?:เปิด|open(?! the\b)|launch|start)\s*(?:โปรแกรม|แอป|แอพ|the)?\s*(?P<what>.+)$")
_MORE = re.compile(r"แล้ว|และ|จาก|ไปที่|เพื่อ|ให้|หน้า|เว็บ|ไฟล์|โฟลเดอร์|แท็บ|ลิงก์|เมล|\b(?:and|then|to|from|with|page|site|website|file|folder|tab|link|in|on|for)\b")


def _command(text: str) -> str:
    s = plain(text)
    return plain(s.removesuffix("ให้")) or s                                # "ปิดแท็บให้หน่อย"


def match(text: str, app: str = "", rows: list[Row] = _TABLE) -> Quick | None:
    s = _command(text)
    if not s or len(s) > 60:
        return None
    for phrases, actions, where in rows:
        if s in phrases and (where is None or (app and where.search(app))):
            return Quick([Action(**vars(a)) for a in actions])
    if re.search(r"\w[./\\]\w", text):
        return None                             # an address or a file name, not a program
    if (m := _OPEN.match(s)) and not _MORE.search(m["what"]) and len(m["what"].split()) <= 3:
        what = m["what"].strip()
        return Quick([Action("open", text=what, raw=f'open "{what}"')], maybe=True)
    return None


def depends_on_program(text: str) -> bool:
    """Whether this is a plain command that only fits some programs, so that it is worth asking which one is in front."""
    s = _command(text)
    return any(s in phrases and where is not None for phrases, _, where in _TABLE)


def word_for(text: str, card: str | None = None) -> str | None:
    """stop | pause | resume | yes | no | clear | mute | murmur, when that is all the person said, once or several times over.

    card: what the open question is about (send, delete, ..., "ask" for one of the AI's own), "" when there is none. None:
    not known; then everything counts as a yes that could be one to some question.
    """
    words = re.sub(r"[.,!?;:…ๆ“”\"]+", " ", text.lower()).split()
    words = [re.sub(r"^(\S{2,}?)\1+$", r"\1", w) for w in words if w not in ("khubin", "คู่บิน")]        # หยุดหยุด
    found: set[str] = set()
    while words and len(words) <= 9:
        for n in range(len(words), 0, -1):                          # the longest phrase that means something
            if meaning := _meaning(" ".join(words[:n]), card):
                break
        else:
            return "yes" if card is None and yes_to_all(text) else None
        found.add(meaning)
        words = words[n:]
    if words or not found:
        return None
    for filler in ("murmur", "krap"):
        if len(found) > 1:
            found.discard(filler)
    if "stop" in found:
        return "stop"
    if len(found) == 1:
        return "yes" if found == {"krap"} else found.pop()
    return {frozenset(("no", "pause")): "no", frozenset(("yes", "pause")): "pause", frozenset(("yes", "resume")): "resume"}.get(frozenset(found))


def _meaning(phrase: str, card: str | None) -> str | None:
    if phrase in KRAP or phrase in MURMUR:
        return "krap" if phrase in KRAP else "murmur"
    said = {plain(phrase), re.sub(r"\s*(?:ครับผม|ครับ|คับ|ค่ะ|จ้ะ|จ้า|นะ)+$", "", phrase)}
    if card in (None, "cancel") and said & OWN_YES["cancel"]:
        return "yes"
    if card == "long" and said & RESUME:
        return "yes"
    if card == "ask" and said & ENOUGH:
        return None
    if card is not None and any(said & words for kind, words in OWN_YES.items() if kind not in ("cancel", card)):
        return None                                                 # the verb of another question
    for name, words in (("mute", MUTE), ("stop", STOP), ("no", NO), ("yes", YES), ("pause", PAUSE), ("resume", RESUME), ("clear", CLEAR)):
        if said & words:
            return name
    return None


def only_polite(text: str) -> bool:
    """Nothing but "ครับ" or "ค่ะ". Written into the bar it is a yes; heard in a room it is what one says to anybody."""
    return bool(words := re.sub(r"[.,!?;:…ๆ]+", " ", text.lower()).split()) and all(w in KRAP for w in words)


def is_clear_yes(text: str, card: str) -> bool:
    """A yes that can hardly have been meant for something else: "ยืนยัน", "จ่ายเลย"."""
    s = plain(text)
    return any(w in s for w in ("ยืนยัน", "confirm")) or any(w in s or w in text.lower() for w in OWN_YES.get(card, ()))


_ALL = re.compile(r"(?:ไม่ต้องถาม|don'?t ask)(?:แล้ว|อีก| again| me)*|ทั้งหมด|ทุกอัน|ทุกไฟล์|(?:ให้)?หมด(?=เลย|$|\s)|to all|all of them|them all", re.I)


def yes_to_all(text: str, card: str | None = None) -> bool:
    """"ลบทั้งหมดเลย ไม่ต้องถามแล้ว": a yes to this question and to all that are like it."""
    rest = _ALL.sub(" ", text).strip(" .,!ๆ")
    return bool(_ALL.search(text)) and (not rest or "yes" in (word_for(rest, card), word_for(rest.replace(" ", ""), card)))
