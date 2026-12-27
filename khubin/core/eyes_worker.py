"""Reads the text of a button from its picture. A process of its own, started and stopped by eyes.py.

    python -m khubin.core.eyes_worker FOLDER_WITH_MODELS

How a button is read, in about 30 ms:

1. `Surfaces`: from the point on, the surface of the button (or menu, or page) is followed until its colour changes. What
   stands on another surface is not the text of this button.
2. `Finder`: a small network marks where text is, 160 css px around the point. Its boxes are rough: they join neighbours and
   take icons for text.
3. `Strip`: on the marked line, everything that differs from the surface is ink. Gaps, bars and changes of colour divide the
   labels, icons are left out. The text of an icon may stand beside or below it. On a photo there is no surface to follow;
   there the box of the network has to do.
4. `Recogniser`: two readers of different make read the label. Where they disagree, the one that sees a risky word wins: a
   question too many is better than a mail sent by mistake.
5. A button that says nothing by itself (OK, ตกลง), or shows no text at all, also needs the text around it: the dialog or
   card it stands on is found by its surface and read from the button upwards.
6. A number only counts when both readers agree on it. The person is asked about amounts on the strength of what stands here.
"""
from __future__ import annotations

import io
import logging
import re
import sys
import time
import unicodedata
from dataclasses import replace
from pathlib import Path

import numpy as np
from PIL import Image

from ..wire import Conn
from .eyes_layout import (
    LINE, Label, Region, Surfaces, View, Word, goes_on, in_rows, is_title, one_text, panel_of, seen_by_people, whole, wholes)
from .eyes_nets import Box, Finder, Read, Recogniser, letters_of, on_white
from .eyes_text import FIGURE, LONG_FIGURE, THAI, best_of, checked, joined, lookalikes, mended, trust
from .words import JUST_NO, JUST_YES, clean, kind_of_label, on_button

WINDOW = (700, 160)     # css px around the point in which the button is looked for
FIND = 320              # css px: how wide the network looks
BESIDE = 320            # css px: on an open page, a line belongs to the text around a button when it comes this near to the point
SHORTCUT = re.compile(r"(?:(?:ctrl|control|shift|alt|super|cmd)\s*[+–-]\s*)+\S{1,10}$", re.I)
NUMBER = re.compile(r"\W*(?:[0-9][0-9.,:]*|…)\s?(?:%|บาท|THB)?\W*$")                 # nothing else


class Reader:
    def __init__(self, folder: Path):
        self.find = Finder(folder / "find.onnx")
        self.sure = Recogniser(folder / "read.onnx", letters_of(folder / "read.yml"))
        self.quick = Recogniser(folder / "quick.onnx", [c for c in (folder / "quick.txt").read_text("utf-8").split("\n") if c])

    def read(self, picture: bytes, point: tuple[int, int], scale: int, until: float, question: bool = False) -> tuple[str, str, bool]:
        img = Image.open(io.BytesIO(picture)).convert("RGB")
        w, h = img.size
        px, py = min(max(0, point[0]), w - 1), min(max(0, point[1]), h - 1)
        rgb, grey = np.asarray(img), np.asarray(img.convert("L"))
        ww, wh = min(w // scale, WINDOW[0]), min(h // scale, WINDOW[1])
        x0, y0 = min(max(0, px // scale - ww // 2), w // scale - ww), min(max(0, py // scale - wh // 2), h // scale - wh)      # of the window, in css px
        small = np.asarray(img.reduce(scale, box=(x0 * scale, y0 * scale, (x0 + ww) * scale, (y0 + wh) * scale))) if scale > 1 else rgb[y0:y0 + wh, x0:x0 + ww]
        cx, cy = min(px // scale - x0, ww - 1), min(py // scale - y0, wh - 1)
        surfaces = Surfaces(small)
        for reach in (0, 4, 14):                        # further away only when the point is on or inside a letter or an icon
            region = surfaces.at(cx, cy, reach)
            if region.box.x1 - region.box.x0 >= 26 and region.box.tall >= 14:
                break
        v = View(rgb, grey, small, region, x0, y0, scale)
        fx = min(max(0, cx - FIND // 2), max(0, ww - FIND))
        boxes = self.find.on(small[:, fx:fx + FIND], x0 + fx, y0, scale)
        labels, row = self.look(v, surfaces, boxes, px, py)
        at = self.said(grey, labels)
        if not at and scale > 1:                        # look again, closer: a short word on a picture is easily overlooked
            a, b = min(max(0, px - 160), max(0, w - 320)), min(max(0, py - 64), max(0, h - 128))
            labels, row = self.look(v, surfaces, self.find.on(rgb[b:b + 128, a:a + 320], a, b, 1), px, py, True)
            at = self.said(grey, labels, .8)
        if SHORTCUT.match(at) and (first := self.first_on(v, row)) and first[0].x0 < labels[0].x0:
            labels = first                              # "Ctrl+S" at the end of a menu's row
            at = self.said(grey, first)
        elif len(labels) == 1:
            at = self.with_words(v, labels[0], at)
        at = at if clean(at) else ""                    # a lone "…" or "•" says nothing
        if at and not question and not JUST_YES.search(on_button(at)) and not JUST_NO.search(on_button(at)):
            return at, "", True
        near, all_ = self.around(img, v, px, py, until)
        return at, near, all_ and bool(near)

    def look(self, v: View, surfaces: Surfaces, boxes: list[Box], px: int, py: int, closer: bool = False) -> tuple[list[Label], list[Box]]:
        """The label that belongs to the point, among the boxes that the network has marked."""
        hit = [q for q in boxes if q.x0 - 4 <= px <= q.x1 + 4 and q.y0 - 4 <= py <= q.y1 + 4]
        near, large, labels = hit if closer else boxes, v.region, []
        small = (self.small_surface(v, surfaces, b, px, py) for b in hit if b.x0 <= px <= b.x1 or v.share(b) > .05)
        if one := next(filter(None, small), None):
            v.region = one
            labels, row = self.choose(v, surfaces, near, px, py)
        if sum(c.isalnum() for c in self.said(v.grey, labels)) < 2:         # none, or it was a stroke of an icon
            v.region = large
            labels, row = self.choose(v, surfaces, near, px, py)
        if not labels or (len(labels) == 1 and labels[0].x1 - labels[0].x0 < 2 * (labels[0].ink[1] - labels[0].ink[0])):
            chosen, v.region = v.region, large
            if under := self.below(v, boxes, labels, px, py):
                labels, row = under
            else:
                v.region = chosen
        return [self.part_at(v, labels[0], px)] if len(labels) == 1 else labels, row

    def said(self, grey: np.ndarray, labels: list[Label], least: float = .5) -> str:
        return joined([self.text_of(grey, l, least) for l in labels])

    def with_words(self, v: View, lab: Label, at: str) -> str:
        """Texts that say too little without what stands beside them."""
        verb = lab.before
        if verb and at and not THAI.match(at) and not kind_of_label(at) and verb.x1 - verb.x0 < 2.7 * verb.em:
            text = self.text_of(v.grey, verb)           # "ลบ report.docx": in some Thai faces a space looks like a gap
            if THAI.match(text[-1:]) and kind_of_label(f"{text} {at}"):
                return f"{text} {at}"
        q = v.region.box
        if NUMBER.match(at) and v.region.closed and q.tall <= 130:
            # A price or a counter on a button belongs to the text before it, or else to the one after it.
            k, top = v.scale, max(q.y0, min(int(lab.middle) // v.scale - v.y0 - 24, q.y1 - 48))
            boxes = [b for b in self.find.on(v.small[top:top + 48, q.x0:q.x1], v.x0 + q.x0, v.y0 + top, k) if b.y0 < lab.middle < b.y1]
            others = {g.x0: g for b in boxes for g in self.texts_on(v, [b], (b.x0 + b.x1) // 2) if g.x1 <= lab.x0 or g.x0 >= lab.x1}
            for g in sorted(others.values(), key=lambda g: (g.x0 > lab.x0, abs(g.x0 - lab.x0))):
                text = self.text_of(v.grey, self.without_icons(v.grey, g))
                if text and not NUMBER.match(text):
                    return f"{text} {at}"               # the words first: that is where a Thai verb is looked for
        return at

    # ------------------------------------------------------------ the question a button answers

    def around(self, img: Image.Image, v: View, px: int, py: int, until: float) -> tuple[str, bool]:
        """The text of the dialog or card that the button stands on, up to the button itself, and whether that is all of it.
        What stands on the line of the button itself, like its row of a list, comes last and on a line of its own."""
        if time.monotonic() > until:
            return "", False
        k, (h, w) = 2 * v.scale, v.grey.shape
        area, mask, strip, page = panel_of(np.asarray(img.reduce(k)), v, px // k, py // k)
        x0, y0, x1, y1 = area.x0 * k, area.y0 * k, min(w, area.x1 * k), min(h, area.y1 * k)      # its last column may be a part of one
        part = np.asarray(img.reduce(v.scale, box=(x0, y0, x1, y1))) if v.scale > 1 else v.rgb[y0:y1, x0:x1]
        above, below = (not 0 <= y < len(mask) or float(mask[y, area.x0:area.x1].mean()) > .3 for y in (area.y0 - 1, area.y1))        # does it go on there?
        boxes = [b for b in self.find.on(part, area.x0 * 2, area.y0 * 2, v.scale)
                 if not (above and b.y0 <= y0 + v.scale) and not (below and b.y1 >= y1 - v.scale)          # these lines are cut in two
                 and float(mask[b.y0 // k:b.y1 // k + 1, b.x0 // k:b.x1 // k + 1].mean()) > .3]
        q = v.region.box

        def beside(b: Box) -> bool:
            if v.region.closed and q.tall <= 60:
                return q.y0 + v.y0 <= (b.y0 + b.y1) / 2 / v.scale <= q.y1 + v.y0
            return abs(b.y0 + b.y1 - 2 * py) < 1.2 * b.tall
        if page:                                        # what stands right above the button, whole ("8,500.00" is no part of "48,500.00") and with its name
            near = [b for b in boxes if beside(b) or b.x1 > px - BESIDE * v.scale and b.x0 < px + BESIDE * v.scale]
            boxes = near + [a for a in boxes if a not in near and any(0 < b.x0 - a.x1 < BESIDE // 3 * v.scale and abs(a.y0 + a.y1 - b.y0 - b.y1) < .7 * b.tall for b in near)]
        # A dialog wider than the picture loses the beginning or the end of its question.
        all_there = page or not any(any(cut_off(b, w)) and b.x1 - b.x0 > 1.5 * b.tall for b in boxes)       # the x that closes it is no line
        out, own, last, on_strip = "", "", None, True
        right = x0 + x1 - min((b.x0 for b in boxes), default=0)                 # where the lines of a paragraph end
        for row in reversed(in_rows(boxes)):            # from the button upwards, in case the time runs out
            if on_strip and row[0].y1 < strip * k:
                if len(out + own) > 24:
                    break                               # the strip with the button has a question of its own
                on_strip = False                        # it has not: then the whole text above it counts, not only its last line
            if time.monotonic() > until:
                all_there = False
                break
            text = " ".join(filter(None, (self.line(v.grey, b, until) for b in sorted(row, key=lambda b: b.x0))))
            if beside(row[0]):
                own = f"{text} {own}"
                continue
            out = text + ("" if last and goes_on(row, last, right) and THAI.match(text[-1:]) and THAI.match(out[:1]) else " ") + out
            last = row
        if not page and len(out + own) < 14 and (area.x0 <= 0 or x1 >= w):
            all_there = False                           # the question must be on the part of the dialog that we do not see
        if time.monotonic() > until:
            all_there = False                           # the last numbers were not checked
        out, own = (mended(" ".join(t.split())) for t in (out, own))
        return out + ("\n" + own if own else ""), all_there

    def line(self, grey: np.ndarray, box: Box, until: float) -> str:
        """One line of the text around a button. A number that the border of the picture may have cut in two is left out."""
        text, (before, behind) = self.whole_line(grey, box, until), cut_off(box, grey.shape[1])
        text = re.sub(r"^\s*\S*\d\S*", "…", text) if before else text
        return re.sub(r"\S*\d\S*\s*$", "…", text) if behind else text

    def whole_line(self, grey: np.ndarray, box: Box, until: float) -> str:
        """The line with its numbers checked. Cells of a table that were marked as one are set apart."""
        one, em = self.quick(on_white(grey[box.y0:box.y1, box.x0:box.x1])), box.tall / LINE
        text = one.text
        if len(text.strip()) == 1 and self.sure(self.cut(grey, whole(box), 1.3)).text.strip() != text.strip():
            return ""                                   # an icon: each of them sees another letter in it, or a digit
        for i in reversed(range(1, len(text))):
            if one.at[i] - one.at[i - 1] > 1.6 * em:
                text = text[:i] + "  " + text[i:]
        found = list(FIGURE.finditer(one.text))
        if not found:
            return text
        if time.monotonic() > until:
            return FIGURE.sub(lambda m: "…" if len(m.group()) > 1 else m.group(), text)
        a, b = one.at[found[0].start()] - 3 * em, one.at[found[-1].end() - 1] + 3 * em         # with the currency beside them
        part = self.cut(grey, whole(box), 1.3, Box(max(box.x0, int(box.x0 + a)), 0, min(box.x1, int(box.x0 + b)), 0))
        sure = self.sure(part)
        done = checked(text, [one.text], sure, part)
        return done if "…" not in done else checked(text, [one.text, self.quick(part).text], sure, part)

    # ------------------------------------------------------------ which text belongs to the point

    def choose(self, v: View, surfaces: Surfaces, boxes: list[Box], px: int, py: int) -> tuple[list[Label], list[Box]]:
        """The label at the point, in several pieces when it is broken over several rows; and all that stands on its row."""
        k, edge = v.scale, 2 * v.scale
        cx, cy = px // k - v.x0, py // k - v.y0         # in the window
        hit = [b for b in boxes if b.x0 - edge <= px <= b.x1 + edge and b.y0 - edge <= py <= b.y1 + edge
               and (b.x0 <= px <= b.x1 or v.share(b) > .05)]            # not what begins right behind the edge of a menu
        on = [b for b in boxes if v.share(b) > .3]
        q = v.region.box
        if not on and not hit and v.region.closed and q.x1 - q.x0 <= 64 and q.tall <= 64:
            # The point is inside an icon with a surface of its own. Its text, if any, stands on the surface around it.
            around = [surfaces.at(x, y) for x, y in ((q.x0 - 5, (q.y0 + q.y1) // 2), (q.x1 + 4, (q.y0 + q.y1) // 2), ((q.x0 + q.x1) // 2, q.y1 + 4))]
            if v.region.share(q.x0, q.y0, q.x1, q.y1) > .8:     # else it is a piece of a picture
                around = [r for r in around if r.box.x0 < q.x0 and r.box.x1 > q.x1 and r.box.y0 <= q.y0 and r.box.y1 >= q.y1]
            if not around:                              # like the arrow of a split button, whose text belongs to the other half
                return [], []
            v.region = max(around, key=lambda r: (r.closed, (r.box.x1 - r.box.x0) * r.box.tall))
            on = [b for b in boxes if v.share(b) > .3]
            q = v.region.box
        # An empty place in a menu or a list: the whole row is the target, and its first text says what it does.
        empty = not hit and v.region.share(cx - 7, cy - 7, cx + 8, cy + 8) > .97
        bounded = 0 < q.x0 and q.x1 < v.small.shape[1]
        in_list = empty and bounded
        band = empty and not bounded and q.tall <= 64 and q.y0 > 0 and q.y1 < len(v.small)            # a button that is wider than the window?
        if q.x1 - q.x0 > FIND and (band or bounded and (empty or q.tall <= 130)):            # wider than what we have looked at
            top = min(max(0, cy - 32), max(0, len(v.small) - 64))
            along = [b for b in self.find.on(v.small[top:top + 64, q.x0:q.x1], v.x0 + q.x0, v.y0 + top, k) if v.share(b) > .3]
            if band and len(in_rows(along)) == 1 and max(b.x1 for b in along) - min(b.x0 for b in along) < .5 * k * (q.x1 - q.x0):
                widest = max(along, key=lambda b: b.x1 - b.x0)
                return self.label_at(v, along, (widest.x0 + widest.x1) // 2), along             # its only text
            on = along if bounded else on
        rows = in_rows(on + [b for b in hit if b not in on])
        if not rows:
            return [], []
        button = bool(on) and v.region.closed and q.tall <= 130
        if button and 1 < len(rows) <= 5:
            lines = [g for row in rows if (g := self.first_on(v, row) if in_list else self.texts_on(v, row, px))]
            if len(lines) > 1 and all(len(g) == 1 for g in lines):
                lines = seen_by_people(v.grey, [g[0] for g in lines])
                if len(lines) == 1:
                    return [self.without_icons(v.grey, lines[0])], rows[0]
                if one_text(lines):
                    return [self.without_icons(v.grey, g) for g in lines], rows[0]
                if is_title(lines[0], lines[1]):
                    return [self.without_icons(v.grey, lines[0])], rows[0]
        if not hit and not v.region.closed and not bounded:
            return self.close_to(v, rows, px, py)

        def off(row: list[Box]) -> float:
            return max(min(b.y0 for b in row) - py, py - max(b.y1 for b in row), 0)

        def aside(row: list[Box]) -> float:
            return min(max(b.x0 - px, px - b.x1, 0) for b in row)
        row = next((r for r in rows if any(b in hit for b in r)), None) or min(rows, key=lambda r: (off(r), aside(r)))
        if off(row) > .7 * max(b.tall for b in row) and not (button and len(rows) == 1):
            return [], []                               # not on this line
        if in_list and aside(row) > .8 * row[0].tall:
            return self.first_on(v, row), row
        return self.label_at(v, row, px) or (self.first_on(v, row) if in_list else []), row        # a button without edges: above or below its text

    @staticmethod
    def small_surface(v: View, surfaces: Surfaces, b: Box, px: int, py: int) -> Region | None:
        """The button around this text, when it was too small to be taken for one: "ลบ" on a card or in a row."""
        k, middle = v.scale, (b.x0 + b.x1) // 2 // v.scale - v.x0
        for x, y in ((px // k - v.x0, py // k - v.y0), (middle, (b.y0 + b.tall // 4) // k - v.y0), (middle, (b.y1 - b.tall // 4) // k - v.y0)):
            r = surfaces.at(x, y, 1)
            if r.closed and r.box.x1 - r.box.x0 > .55 * (b.x1 - b.x0) / k and .55 * b.tall / k < r.box.tall < .8 * v.region.box.tall:
                return r
        return None

    def close_to(self, v: View, rows: list[list[Box]], px: int, py: int) -> tuple[list[Label], list[Box]]:
        """For an empty place of a page: the text beside it on the same line, rather the one at its left, which may mean it
        like the label of a check box; or the one right above or below; or else one that is not far away."""
        found, k = [], v.scale
        icon = v.drawing(Box(px // k - v.x0 - 9, py // k - v.y0 - 9, px // k - v.x0 + 10, py // k - v.y0 + 10), [b for row in rows for b in row])
        for row in rows:
            for b in row:
                off, left, right = max(b.y0 - py, py - b.y1), px - b.x1, b.x0 - px
                if off > .7 * b.tall or left > 6 * b.tall or right > 3 * b.tall:
                    continue
                if icon and max((icon.x0 + v.x0) * k - b.x1, b.x0 - (icon.x1 + v.x0) * k) > b.tall:
                    continue                            # not empty: this icon has no text right beside it
                if max(left, right) <= 0:
                    found.append((1, off, b, row))
                else:                                   # twice as far away on the left is still as likely
                    found.append((0 if abs(b.y0 + b.y1 - 2 * py) < .76 * b.tall else 2, 2 * max(off, 0) + max(left, 2 * right), b, row))
        if not found:
            return [], []
        kind, _, box, row = min(found, key=lambda f: f[:2])
        if kind == 2:                                   # texts that begin at the same place are the rows of a list: the nearer row counts, not the longer one
            box, row = min(((b, r) for _, _, b, r in found if abs(b.x0 - box.x0) < box.tall), key=lambda f: abs(f[0].y0 + f[0].y1 - 2 * py))
        return self.label_at(v, [box], min(max(px, box.x0), box.x1)), row

    def below(self, v: View, boxes: list[Box], labels: list[Label], px: int, py: int) -> tuple[list[Label], list[Box]] | None:
        """An icon has its text below it: centred, close, and hardly larger than the icon. Not when `labels`, what was found
        at the point itself, is a word."""
        k = v.scale
        rows = in_rows([b for b in boxes if b.y0 + b.y1 > 2 * py and v.share(b) > .3])
        for i, row in enumerate(rows):
            texts = [b for r in rows[i:] for b in r]
            for lab in self.labels_on(v, row, px):
                em, middle, top = lab.em / k, (lab.x0 + lab.x1) / 2 / k - v.x0, lab.ink[0] // k - v.y0
                if not lab.x0 - .6 * lab.em <= px <= lab.x1 + .6 * lab.em:
                    continue
                icon = v.drawing(Box(int(middle - 6), int(top - 1.8 * em), int(middle + 7), top - 1), texts)
                if (icon and icon.y1 > top - 1.8 * em and icon.tall > .8 * em and icon.x1 - icon.x0 < 2 * icon.tall and abs((icon.x0 + icon.x1) / 2 - middle) < .8 * em
                        and (icon.y0 - 4 + v.y0) * k <= py and sum(c.isalnum() for c in self.quick(self.cut(v.grey, lab, 1.3)).text) > 1
                        and not (labels and self.is_word(v.grey, labels[0]))):
                    return [self.without_icons(v.grey, lab)], row
        return None

    def is_word(self, grey: np.ndarray, lab: Label) -> bool:
        one, two = self.marked(grey, lab), self.quick(self.cut(grey, lab, 1.3))
        return sum(c.isalnum() for c in one.text) > 1 and (min(one.sure, two.sure) > .9 or clean(one.text) == clean(two.text) and max(one.sure, two.sure) > .9)

    def texts_on(self, v: View, row: list[Box], px: int) -> list[Label]:
        """The labels that the boxes of this row really cover, without icons."""
        return [g for g in self.labels_on(v, row, px) if any(g.x0 < b.x1 and g.x1 > b.x0 for b in row)
                and not (len(g.words) == 1 and self.is_icon(v.grey, g, g.words[0]))]

    def first_on(self, v: View, row: list[Box]) -> list[Label]:
        """The first text of a row, not counting icons, handles and check boxes before it."""
        row = sorted(row, key=lambda b: b.x0)
        while len(row) > 1 and row[0].x1 - row[0].x0 < 1.5 * row[0].tall and row[1].x0 - row[0].x1 < 1.5 * row[0].tall:
            row = row[1:]                               # as wide as high and close to a text: an icon
        for b in row:
            for lab in self.texts_on(v, [b], b.x0 + b.tall // 2):
                lab = self.without_icons(v.grey, lab)
                if sum(c.isalnum() for c in self.quick(self.cut(v.grey, lab, 1.3)).text) > 1:
                    return [lab]
        return []

    def label_at(self, v: View, row: list[Box], px: int) -> list[Label]:
        got = self.labels_on(v, row, px)
        if not got:
            return []
        i = min(range(len(got)), key=lambda j: max(got[j].x0 - px, px - got[j].x1, 0))
        lab = got[i]
        if not lab.words:
            return [self.split(v.grey, lab, px)]
        if len(lab.words) == 1 and self.is_icon(v.grey, lab, lab.words[0]):
            # An icon: its text stands close beside it, or there is none.
            beside = [g for g in got[i + 1:i + 2] if g.x0 - lab.x1 < g.em] or [g for g in got[max(0, i - 1):i] if lab.x0 - g.x1 < g.em]
            if not beside:
                return []
            lab = beside[0]
        return [self.without_icons(v.grey, lab)]

    def labels_on(self, v: View, row: list[Box], px: int) -> list[Label]:
        """The labels on one line, left to right; those far from the point may be missing."""
        box = min(row, key=lambda b: max(b.x0 - px, px - b.x1, 0))
        for reach in (int(1.5 * box.tall), 9 * box.tall):
            s = v.strip(box, reach)
            got = s.labels(box) if s else None
            if got is None:
                return wholes(row)
            inside = [w for g in got for w in g.words if w.x1 > box.x0 and w.x0 < box.x1]
            if not inside or s.more_ink(box.x0, min(w.x0 for w in inside), got[0].em) or s.more_ink(max(w.x1 for w in inside), box.x1, got[0].em):
                return wholes(row)                      # the network saw more letters than we could tell apart
            lab = min(got, key=lambda g: max(g.x0 - px, px - g.x1, 0))
            if lab.x0 > s.x0 + lab.em and lab.x1 < s.x0 + s.mask.shape[1] - lab.em:
                break                                   # otherwise it may go on beyond what we looked at
        return got

    # ------------------------------------------------------------ reading it

    # The same text is looked at twice, cut out in two ways, so that a slip of the one is noticed.

    @staticmethod
    def cut(grey: np.ndarray, lab: Label, tall: float, part: Word | Box | None = None) -> np.ndarray:
        """The line as we have measured its letters, `tall` font sizes high."""
        a, b, m = round(lab.middle - tall * lab.em / 2), round(lab.middle + tall * lab.em / 2), round(.16 * lab.em)
        return on_white(grey[max(0, a):b, max(0, (part or lab).x0 - m):(part or lab).x1 + m])

    def marked(self, grey: np.ndarray, lab: Label, part: Word | None = None) -> Read:
        """The line as the network has marked it, read by the quick reader."""
        m = round(.16 * lab.em)
        return self.quick(on_white(grey[max(0, lab.rows[0]):lab.rows[1], max(0, (part or lab).x0 - m):(part or lab).x1 + m]))

    def is_icon(self, grey: np.ndarray, lab: Label, w: Word, gap: float | None = None) -> bool:
        """An icon does not read as a word when it is alone, or it reads as another one each time. `gap`: how far it stands
        from the text it belongs to, in font sizes; None when there is nothing else."""
        wide = (w.x1 - w.x0) / lab.em
        if not .2 < wide < 1.6 or w.parts > 2:
            return False
        one = self.marked(grey, lab, w)
        text, signs = one.text.strip(), [c for c in one.text if unicodedata.category(c)[0] in "LNM"]
        if text in ("I", "l") or (gap is not None and gap < .35 and signs and one.sure > .6 and signs[0].isalnum()):
            return False                                # "a", or a last letter that stands a little apart
        two = self.quick(self.cut(grey, lab, 1.3, w)) if wide > .5 else one
        if two.sure > .95 and sum(c.isalnum() for c in two.text) > 1:
            return False                                # a tiny "ลบ" is easily lost in the marks of the network
        if len(signs) < 2 or wide < .5:                 # a narrow one is a letter, or an arrow without any
            return not signs or (wide > .5 and (gap is not None or one.sure < .9))
        return clean(one.text) != clean(two.text) and max(one.sure, two.sure) < .85 and not kind_of_label(one.text) and not kind_of_label(two.text)

    def split(self, grey: np.ndarray, lab: Label, px: int) -> Label:
        """On a picture the words cannot be told apart by colour, so the recogniser says where they are."""
        off = max(0, lab.x0 - round(.16 * lab.em))
        at = self.quick(self.cut(grey, lab, 1.6)).at + off
        cut = [k + 1 for k in range(len(at) - 1) if at[k + 1] - at[k] > 1.75 * lab.em]
        if cut:
            a, b = min(zip([0, *cut], [*cut, len(at)]), key=lambda q: max(at[q[0]] - px, px - at[q[1] - 1], 0))
            if a:
                lab.x0 = int((at[a - 1] + at[a]) / 2)
            if b < len(at):
                lab.x1 = int((at[b - 1] + at[b]) / 2)
        return lab

    def without_icons(self, grey: np.ndarray, lab: Label) -> Label:
        """Take off one icon at either end."""
        for end in (0, -1):
            if len(lab.words) > 1:
                w, nxt = lab.words[end], lab.words[1 if end == 0 else -2]
                gap = nxt.x0 - w.x1 if end == 0 else w.x0 - nxt.x1
                if gap > .2 * lab.em and self.is_icon(grey, lab, w, gap / lab.em):
                    lab.words.pop(end)
        if lab.words:
            lab.x0, lab.x1 = lab.words[0].x0, lab.words[-1].x1
        return lab

    def part_at(self, v: View, lab: Label, px: int) -> Label:
        """Thai puts no space between words, so a gap between two Thai words is more likely one between two labels. Which gaps
        these are is only known after reading."""
        gaps = [(i, (a.x1 + b.x0) / 2, (b.x0 - a.x1) / lab.em) for i, (a, b) in enumerate(zip(lab.words, lab.words[1:]), 1) if b.x0 - a.x1 > .38 * lab.em]
        if not gaps or v.filled():
            return lab
        read = self.marked(v.grey, lab)
        at, starts = read.at + max(0, lab.x0 - round(.16 * lab.em)), [0]
        for i, middle, gap in gaps:
            k = int(np.searchsorted(at, middle))
            thai = bool(THAI.match(read.text[:k].rstrip()[-1:])) + bool(THAI.match(read.text[k:].lstrip()[:1]))
            if thai == 2 or (thai == 1 and gap > .42):
                starts.append(i)
        part = lab.before
        for a, b in zip(starts, [*starts[1:], len(lab.words)]):
            words = lab.words[a:b]
            part = replace(lab, x0=words[0].x0, x1=words[-1].x1, words=words, before=part)
            if b == len(lab.words) or px < (words[-1].x1 + lab.words[b].x0) / 2:
                return part
        return lab

    def text_of(self, grey: np.ndarray, lab: Label, least: float = .5) -> str:
        line = self.cut(grey, lab, 1.3)
        one, two, sure = self.marked(grey, lab), self.quick(line), None
        reads = [lookalikes(one), lookalikes(two)]
        same = clean(reads[0].text) == clean(reads[1].text) and min(map(trust, reads)) > .95
        if same and (not THAI.search(reads[0].text) or kind_of_label(reads[0].text)):
            text = reads[0].text.strip()                # settled; only the small marks of Thai get lost in both now and then
        else:
            if lab.x1 - lab.x0 <= 26 * lab.em:          # longer lines are text, not buttons
                sure = self.sure(line)
                reads.append(lookalikes(sure))
            text = best_of(reads, least)
        return checked(text, [one.text, two.text], sure or self.sure(line), line) if LONG_FIGURE.search(text) else text


def cut_off(box: Box, wide: int) -> tuple[bool, bool]:
    """Does the line go on beyond the left or the right border of the picture?"""
    return box.x0 < 6, box.x1 > wide - 6


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(message)s")
    conn = Conn()
    reader = Reader(Path(sys.argv[1]))
    for m, data in conn.messages():
        if "id" not in m:
            continue
        p = m.get("p") or {}
        try:
            if m["m"] == "read":
                # Both processes see the same clock. The answer has to arrive before the core stops waiting.
                until = float(p["until"]) - .015
                at, near, complete = reader.read(data or b"", tuple(p["point"]), int(p["scale"]), until, bool(p.get("question")))
                conn.answer(m["id"], {"at": at, "near": near, "complete": complete})
            else:
                conn.answer(m["id"], {})
        except Exception as e:                          # a picture that cannot be read must not end the reader
            conn.fail(m["id"], "bad", repr(e))


if __name__ == "__main__":
    main()
