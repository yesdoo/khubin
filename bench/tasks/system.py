"""The desktop itself: programs, windows, settings and the clipboard."""
from __future__ import annotations

import re

from . import Task

THEME = "/org/gnome/desktop/interface/color-scheme"
LARGE = "/org/gnome/desktop/interface/text-scaling-factor"


class CalculateAndCopy(Task):
    id = "calculator-copy"
    says = "เปิดเครื่องคิดเลข คิด 1250 คูณ 1.07 แล้วก๊อปคำตอบไว้ให้ด้วย"
    tags = "system"
    limit = 90
    wrong = {"copied the sum, not the answer": lambda w, hand: (w.screen.open("gnome-calculator"), w.screen.wait_for("calculator"), w.screen.copy("1250×1.07"))}

    def check(self, w):
        text = w.screen.clipboard()
        if not re.fullmatch(r"=?\s*1,?337\.50?", text.strip()):
            yield f"the clipboard holds {text[:60]!r}, not 1337.5"

    def solve(self, w, hand):
        w.screen.copy("1337.5")


class SideBySide(Task):
    id = "windows-side"
    says = "จัดหน้าต่างให้หน่อย Chrome อยู่ครึ่งซ้าย text editor อยู่ครึ่งขวาของจอ"
    tags = "system drag"
    limit = 90
    page = "article/"
    program = ("gnome-text-editor", "Documents/notes.txt")

    def half(self, w, side: int) -> tuple[int, int, int, int]:
        """The left (0) or right (1) half of the screen, beside the dock and below the panel."""
        width, height = w.screen.size
        left, top = width * 0.035, height * 0.03
        return round(left + side * (width - left) / 2), round(top), round((width - left) / 2), round(height - top)

    wrong = {"the other way round": lambda w, hand: (w.screen.place("google-chrome", *SideBySide().half(w, 1)), w.screen.place("text-editor", *SideBySide().half(w, 0)))}

    def check(self, w):
        width, height = w.screen.size
        for name, side in (("google-chrome", 0), ("text-editor", 1)):
            x = w.screen.find(name)
            if not x:
                yield f"{name} is not open any more"
                continue
            want = self.half(w, side)
            off = max(abs(x["x"] - want[0]), abs(x["x"] + x["w"] - want[0] - want[2]))
            if off > width * 0.06 or x["h"] < height * 0.75 or x["minimized"]:
                yield f"{name} covers {x['x']}–{x['x'] + x['w']} of {width} px and is {x['h']} px high"

    def solve(self, w, hand):
        w.screen.place("google-chrome", *self.half(w, 0))
        w.screen.place("text-editor", *self.half(w, 1))


class CloseTwo(Task):
    id = "windows-close"
    says = "ปิดเครื่องคิดเลขกับ text editor ไปเลย เหลือแค่ Chrome ไว้"
    tags = "system"
    limit = 60
    page = "article/"
    program = ("gnome-text-editor", "Documents/notes.txt")
    wrong = {"closed all": lambda w, hand: [w.screen.close(n) for n in ("google-chrome", "text-editor", "calculator")]}

    def setup(self, w):
        w.screen.open("gnome-calculator")
        w.screen.wait_for("gnome-calculator")

    def check(self, w):
        for name in ("gnome-calculator", "text-editor"):
            if w.screen.find(name):
                yield f"{name} is still open"
        if not w.screen.find("google-chrome"):
            yield "the browser was closed too"

    def solve(self, w, hand):
        for name in ("gnome-calculator", "text-editor"):
            w.screen.close(name)


class LightTheme(Task):
    id = "theme-light"
    says = "เปลี่ยนธีมเครื่องเป็นโหมดสว่างหน่อย"
    tags = "system"
    limit = 90
    wrong = {"set to dark once more": lambda w, hand: w.screen.set(THEME, "'prefer-dark'")}

    def check(self, w):
        if (now := w.screen.setting(THEME)) == "prefer-dark":
            yield f"the colour scheme is still {now}"

    def solve(self, w, hand):
        w.screen.set(THEME, "'default'")


class LargeText(Task):
    id = "text-large-en"
    says = "The text on my screen is too small. Turn on large text in the accessibility settings"
    tags = "system"
    limit = 100

    def check(self, w):
        now = w.screen.setting(LARGE) or "1.0"
        if float(now) < 1.2:
            yield f"text is shown at {now} times its size"

    def solve(self, w, hand):
        w.screen.set(LARGE, "1.25")
