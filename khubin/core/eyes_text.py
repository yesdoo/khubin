"""What to make of the readings: which of them to believe, mending the marks of Thai, and amounts of money.

Where readings differ, the one that sees a risky word wins: a question too many is better than a mail sent by mistake.
An amount is the opposite case. It is shown to the person, so it has to be right, or else be left out.
"""
from __future__ import annotations

import re
from dataclasses import replace
from difflib import SequenceMatcher

import numpy as np

from .eyes_nets import Read, runs
from .words import is_exempt, kind_of_label

THAI = re.compile(r"[ก-๛]")
# Thai words that the guard must not miss. The small marks above and below the letters are what the networks lose or confuse.
MARKED = ("ซื้อ จ่าย ชำระ ติดตั้ง เผยแพร่ แชร์ โพสต์ ทิ้ง แทนที่ รีสตาร์ท รีบูต ปิดเครื่อง บันทึก ยกเลิก ยื่นแบบ ยื่นคำ ยื่นภาษี ล้างถัง ล้างข้อมูล ล้างประวัติ "
          "ล้างทั้งหมด ส่งข้อความ ส่งเมล ส่งอีเมล ส่งเลย ส่งเดี๋ยวนี้ ส่งใบ ส่งแบบ ส่งคำ ส่งไฟล์ ส่งรายงาน ให้สิทธิ์ เปลี่ยน เงื่อนไข จองเลย คุกกี้ หรือไม่ "
          "ใช่ไหม ใช่หรือไม่ กู้คืน ย้อนกลับ ไม่ได้ อยู่แล้ว ต้องการ สูญหาย").split()
FIGURE = re.compile(r"[0-9](?:[0-9.,]|(?<=,)\s(?=[0-9]{3}))*(?<![.,\s])")          # 1,250.50; slanted ones also as "1, 250.50"
LONG_FIGURE = re.compile(r"[0-9][\s.,]{0,2}[0-9]")
MONEY = re.compile(r"[฿$€£¥]|บาท|(?<![a-z])(?:THB|USD|EUR|baht)(?![a-z])", re.I)


def _loosely(word: str) -> re.Pattern:
    """Matches a Thai word also when its tone marks are missing or wrong, or an upper vowel was taken for its neighbour."""
    tone, out = "[็-๎]*", ""
    for c in word:
        if not "็" <= c <= "๎":
            out += {"ซ": "[ซช]", "ช": "[ซช]", "ค": "[คดต]"}.get(c, "[ิ-ื]" if "ิ" <= c <= "ื" else "[ุู]" if c in "ุู" else c) + tone
    return re.compile(("(?!ชื่อ)" if word == "ซื้อ" else "") + out)


_MENDS = [(_loosely(w), w) for w in MARKED]


def lookalikes(r: Read) -> Read:
    """In faces without loops ล looks like a, and ลบ, the word for deleting, like "au"."""
    text = re.sub(r"^(\W*)l?[aล][uU](?![a-zA-Z])", r"\1ลบ", re.sub(r"(?<![a-zA-Z])l?a(?=[ก-ฮ])", "ล", r.text))
    return r if text == r.text else replace(r, text=text)


def mended(text: str) -> str:
    text = re.sub(r"(?<=[A-Za-z0-9])[ัิ-ฺ็-๎]+", "", text)              # the marks of Thai stand on no other letter
    for rx, word in _MENDS:
        text = rx.sub(word, text)
    return text


def in_figures(s: str) -> str | None:
    """An amount with its separators in their places. A comma may have been read as a dot; the groups of three digits tell."""
    m = re.fullmatch(r"(\d{1,3}(?:[.,]\d{3})+|\d+)(?:[.,](\d{1,2}))?", re.sub(r"\s", "", s))
    return m and m[1].replace(".", ",") + (f".{m[2]}" if m[2] else "")


class Beside:
    """What the picture of a line shows of the number sure.text[start:end] and of its currency sign.

    The readers do not know ฿ and take it for a $, a B or an 8, but its shape gives it away: a bar that sticks out above and
    below the digits, which no digit has, and a straight stem on the left, which a $ has not."""

    def __init__(self, line: np.ndarray, sure: Read, start: int, end: int):
        self.ink, self.em, self.sure, self.marks = line < 128, len(line) / 1.3, sure, []
        for a, b in runs(self.ink.any(axis=0)):
            ys = np.flatnonzero(self.ink[:, a:b].any(axis=1))
            self.marks.append((a, b, int(ys[0]), int(ys[-1]) + 1))
        self.space = ""                                 # between the two
        self.raised = False                             # some digits are small and stand higher: ฿60⁵⁰
        self.sign, self.place = self.look(start, end) if self.marks else ("", "")

    def look(self, start: int, end: int) -> tuple[str, str]:
        """The sign, "" without one, and where it stands: "before" or "behind" the number, or "first" or "last" when one of the
        digits is really that sign."""
        text, marks, em = self.sure.text, self.marks, self.em
        i, j = (min(range(len(marks)), key=lambda k: max(marks[k][0] - x, x - marks[k][1], 0)) for x in (float(self.sure.at[start]), float(self.sure.at[end - 1])))
        digits = marks[i + 1:j] or marks[i:j + 1]
        digits = [m for m in digits if m[3] - m[2] > .6 * max(q[3] - q[2] for q in digits)]        # no commas and dots
        self.top, self.low = float(np.median([m[2] for m in digits])), float(np.median([m[3] for m in digits]))
        self.raised = any(m[3] < self.low - .15 * em and m[3] - m[2] > .35 * (self.low - self.top) for m in marks[i:j + 1])
        if "/" in (text[start - 1:start], text[end:end + 1]):
            return "", ""                               # a date: the stroke sticks out, too
        read = re.search(r"[฿$€£¥]\s?$|(?<![A-Za-z])[B#]$", text[:start])
        read = read[0][0] if read else ""
        if read in ("€", "£", "¥") or re.search(r"[A-Za-z]\$\s?$", text[:start]):        # US$ is clear, too
            return read, "before"
        if end - start > 1 and self.bars(marks[i]) == 2:
            return self.which(marks[i]), "before" if read else "first"          # read as a sign, it only touches the first digit
        if i:
            m, gap = marks[i - 1], (marks[i][0] - marks[i - 1][1]) / em
            if gap < .45 and (read in ("$", "฿") or (read and self.bars(m))) or gap < .7 and self.is_sign(m):
                self.space = " " if gap > .22 else ""
                return self.which(m), "before"
        if end - start > 1 and j > i and self.bars(marks[j]) == 2:
            return self.which(marks[j]), "behind" if re.match(r"\s?[฿$B#]", text[end:]) else "last"
        behind = re.match(r"(\s?)([€£¥])", text[end:])
        gap = (marks[j + 1][0] - marks[j][1]) / em if j + 1 < len(marks) else 9.
        if behind or gap < .7 and self.is_sign(marks[j + 1]):
            self.space = " " if gap > .22 else ""
            return behind[2] if behind else self.which(marks[j + 1]), "behind"
        return "", ""

    def seen(self, m: tuple[int, int, int, int]) -> str:
        """What the reader has made of this mark."""
        return "".join(c for c, x in zip(self.sure.text, self.sure.at) if c != " " and m[0] - .2 * self.em < x < m[1] + .2 * self.em)

    def is_sign(self, m: tuple[int, int, int, int]) -> bool:
        """Letters stick out too, of Thai words above all: only what was read as one of the usual mistakes, or not at all."""
        seen, bars = self.seen(m), self.bars(m)
        return .34 < (m[1] - m[0]) / self.em < .85 and len(seen) < 2 and seen in "฿$B8#%&RS6βß" and (bars == 2 or bool(bars and seen and seen in "฿$B"))

    def bars(self, m: tuple[int, int, int, int]) -> int:
        """On how many sides it sticks out."""
        return (self.top - m[2] >= .03 * self.em) + (m[3] - self.low >= .03 * self.em)

    def which(self, m: tuple[int, int, int, int]) -> str:
        tall = m[3] - m[2]
        wide = min(m[1] - m[0], .62 * tall)             # it may touch the next digit
        body = self.ink[m[2] + round(.12 * tall):m[2] + round(.88 * tall), m[0]:m[0] + max(1, round(.3 * wide))]
        return "฿" if body.size and body.mean(axis=0).max() > .86 else "$"


def no_digits(text: str, sure: str) -> str:
    """Put right the single "digits" in a text that the sure reader takes for another sign: "0T-C6-6912" is QT, and the 7 behind
    a question a "?"."""
    out = list(text)
    for tag, a, b, c, d in SequenceMatcher(None, text, sure, autojunk=False).get_opcodes():
        if b - a == 1 and text[a].isdigit() and not text[max(0, a - 1):a].isdigit() and not text[b:b + 1].isdigit():
            if tag == "replace" and sure[c:d] in ("Q", "O", "o", "?", "!"):
                out[a] = sure[c]
            elif tag == "delete" and text[b:b + 1] in ("Q", "O"):       # the same letter, seen twice
                out[a] = ""
    return "".join(out)


def lost_a_one(short: str, long: str) -> bool:
    """Is `short` the number `long` without one of its 1s? A narrow 1 gets lost now and then, though never at the front."""
    return any(c == "1" and long[:i] + long[i + 1:] == short for i, c in enumerate(long) if i)


def checked(text: str, quick: list[str], sure: Read, line: np.ndarray) -> str:
    """Put right the numbers in a text. The sure reader has hardly ever a wrong digit, but only what a quick one confirms
    counts; everything else becomes "…", because no amount is better than a wrong one on the card that asks the person.
    `line` is the picture that the sure reader saw."""
    text = no_digits(text, sure.text)
    seen = [(re.sub(r"\D", "", m.group()), m.group()) for t in quick for m in FIGURE.finditer(t)]
    good: list[tuple[str, str, str, str, str]] = []
    for m in FIGURE.finditer(sure.text):
        beside = Beside(line, sure, m.start(), m.end())
        sign, place, number = beside.sign, beside.place, m.group()
        same = [t for d, t in seen if d == re.sub(r"\D", "", number)]
        if place in ("first", "last") and same and in_figures(number):
            continue                                    # its shape says it is the sign, both readers say it is a digit
        if place in ("first", "last"):
            number, place = (number[1:].lstrip(".,"), "before") if place == "first" else (number[:-1].rstrip(".,"), "behind")
        digits = re.sub(r"\D", "", number)
        same = [t for d, t in seen if d == digits]
        if sign and not same:                           # a quick reader takes the sign for a digit
            same = [t[:-1] for d, t in seen if d[:-1] == digits] if place == "behind" else [t[1:] for d, t in seen if d[1:] == digits]
        if not same:
            twice = [(d, t) for i, (d, t) in enumerate(seen) if lost_a_one(digits, d) and any(d == e for e, _ in seen[:i])]
            digits, figure = (twice[0][0], in_figures(twice[0][1])) if twice else (digits, None)
        elif sign or MONEY.search(sure.text[:m.start()][-4:]) or MONEY.match(sure.text[m.end():].lstrip()):
            figure = next(filter(None, map(in_figures, (number, *same))), None)
        else:                                           # with its commas where one of them has seen commas
            figure = next((t for t in (number, *same) if t == in_figures(t)), None) or (number if in_figures(number) or number in same else next(filter(in_figures, same), None))
        if figure and not (beside.raised and not re.search(r"[.,]\d{1,2}$", figure)):
            good.append((digits, sign, place, beside.space, figure))
    out, last = "", 0
    for m in FIGURE.finditer(text):
        if m.start() < last:
            continue                                    # it was the sign behind the number before it
        digits, out, last = re.sub(r"\D", "", m.group()), out + text[last:m.start()], m.end()
        i = next((i for i, g in enumerate(good) if digits == g[0] or (g[1] and g[0] == (digits[:-1] if g[2] == "behind" else digits[1:]))), None)
        if i is None:                                   # "3 files" is believed when both have seen the files. Else it is an icon: "E0"
            words = re.findall(r"[^\W\d_]+", text[:m.start()])[-1:] + re.findall(r"[^\W\d_]+", text[m.end():])[:1]
            out += digits if len(digits) == 1 and any(w in sure.text for w in words) else "…"
            continue
        _, sign, place, space, figure = good.pop(i)
        if place == "behind":                           # and leave out what the quick reader made of it: "1,385.00 8"
            last += len(re.match(r"(?:\s{0,3}[฿$€£¥B8#%&RS6][็-๎]?(?![\wก-๛]))?", text[last:])[0])
            out += figure + space + sign
        elif sign:                                      # the same: "S1,385", "1B3,640", "8 721.38"
            out = re.sub(r"[฿$€£¥]\s?$|(?<!\S)\S{1,2}" + (r"\s?$" if space else "$"), "", out) + sign + space + figure
        else:
            out += figure
    return out + text[last:]


def without_junk(text: str) -> str:
    """An icon that was read along with a Thai label looks like one or two foreign signs at its beginning."""
    return re.sub(r"^(?:[^ก-๛]{1,2}|\W*\d[\d.,]{0,6}\W*)\s*(?=[ก-๛]{2})", "", text.strip())


def trust(r: Read) -> float:
    """How far to believe a reading: not much where Latin and Thai letters are mixed within one word, as in "aบบัญชี"."""
    return r.sure - .3 * len(re.findall(r"[a-zA-Z](?=[ก-๛])|[ก-๛](?=[a-zA-Z])", r.text))


def best_of(reads: list[Read], least: float) -> str:
    """The surest reading; but one that looks risky wins, unless another one clearly reads as a harmless relative of it."""
    reads = [replace(r, text=t) if kind_of_label(t := without_junk(r.text)) else r for r in reads]
    kinds = [kind_of_label(r.text) for r in reads]
    if any(kinds):
        for r, kind in zip(reads, kinds):
            if not kind and trust(r) > .9 and is_exempt(r.text):
                return r.text.strip()
        return max((r for r, kind in zip(reads, kinds) if kind), key=trust).text.strip()
    repaired = [t for r in reads if kind_of_label(t := mended(r.text))]
    if 2 * len(repaired) > len(reads):
        return repaired[-1].strip()
    best = max(reads, key=trust)
    return best.text.strip() if best.sure > least else ""


def joined(lines: list[str]) -> str:
    """The rows of one button as one text. Thai is written without spaces, so a row may end inside a word."""
    out = ""
    for t in lines:
        out += t if not out or not t or (THAI.match(out[-1]) and THAI.match(t[0])) else " " + t
    loose = " ".join(t for t in lines if t)
    return loose if kind_of_label(loose) and not kind_of_label(out) else out
