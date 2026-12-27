"""Where the text of a button ends: surfaces, lines, letters, labels, dialogs.

    Surfaces   what can be reached from a point without crossing an edge: the inside of a button, a menu, a page
    View       the picture around the point, with the surface the point is on
    Strip      one line on that surface; everything that differs from the surface is ink, and columns of ink are letters
    Label      letters that belong together, because no wide gap, no bar and no other colour divides them
    panel_of   the dialog or card that a button stands on

All of this works on colours and distances. Nothing here knows what the letters say.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .eyes_nets import Box, runs

EDGE = 8                # difference of colour between neighbouring css pixels that ends a surface
WIDE = .62              # the same on a button that has a colour of its own: there it is one label
GAP = .46               # font sizes: a wider gap separates two labels
SMALL = .565            # height of the small letters as a share of the font size
FLAT = .64              # the same when nothing is taller: capitals (.71), but also words like ลบ and "more" (.55)
LINE = 1.55             # what the network marks, in font sizes


def angle(a: np.ndarray, b: np.ndarray) -> float:
    n = float(np.linalg.norm(a) * np.linalg.norm(b))
    return 0. if n == 0 else float(np.degrees(np.arccos(np.clip(a @ b / n, -1, 1))))


def most(d: np.ndarray) -> np.ndarray:
    return np.maximum(np.maximum(d[..., 0], d[..., 1]), d[..., 2])


def cuts(a: np.ndarray, edge: int) -> np.ndarray:
    """Where a new stretch of colour begins, along the second axis."""
    out = np.zeros(a.shape[:2], bool)
    out[:, 0] = True
    out[:, 1:] = most(np.abs(a[:, 1:] - a[:, :-1])) > edge
    d = most(np.abs(a[:, 2:] - a[:, :-2]))              # over two pixels: the soft edge at the round corner of a pale button ...
    calm = np.minimum(d[:, :-4], d[:, 4:])              # ... but not a steady gradient, which is as steep on both sides
    two = d[:, 2:-2] > np.maximum(edge + 2, 2 * calm)
    out[:, 3:-3] |= two
    out[:, 4:-2] |= two
    return out


@dataclass
class Region:
    """What can be reached from a point without crossing an edge: the surface of a button, a menu, a page."""
    mask: np.ndarray
    box: Box
    closed: bool        # it ends inside the picture on every side

    def share(self, x0: int, y0: int, x1: int, y1: int) -> float:
        m = self.mask[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
        return float(m.mean()) if m.size else 0.


class Surfaces:
    def __init__(self, a: np.ndarray, edge: int = EDGE):
        h, w = a.shape[:2]
        a = a.astype(np.int16)
        self.shape = (h, w)
        self.row = np.cumsum(cuts(a, edge).ravel(), dtype=np.int32).reshape(h, w) - 1
        self.col = (np.cumsum(cuts(a.transpose(1, 0, 2), edge).ravel(), dtype=np.int32).reshape(w, h) - 1).T
        self.rows, self.cols = np.bincount(self.row.ravel()), np.bincount(self.col.ravel())

    def at(self, x: int, y: int, reach: int = 4) -> Region:
        h, w = self.shape
        x, y = min(max(0, x), w - 1), min(max(0, y), h - 1)
        y0, x0 = max(0, y - reach), max(0, x - reach)
        part = np.s_[y0:y + reach + 1, x0:x + reach + 1]
        free = self.rows[self.row[part]] * self.cols[self.col[part]]
        sy, sx = divmod(int(free.argmax()), free.shape[1])
        m = np.zeros((h, w), bool)
        m[y0 + sy, x0 + sx] = True
        n = 1
        for _ in range(16):
            hit = np.zeros(len(self.rows), bool)
            hit[self.row[m]] = True
            m = hit[self.row]
            hit = np.zeros(len(self.cols), bool)
            hit[self.col[m]] = True
            m = hit[self.col]
            if (k := int(m.sum())) == n:
                break
            n = k
        ys, xs = np.flatnonzero(m.any(axis=1)), np.flatnonzero(m.any(axis=0))
        b = Box(int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1)
        return Region(m, b, b.x0 > 0 and b.y0 > 0 and b.x1 < w and b.y1 < h)


@dataclass
class Size:
    """Where the small letters of a line stand, and how large the font is."""
    top: int
    bottom: int
    em: float
    ink: tuple[int, int]
    foot: int           # where most letters end
    head: int           # where the tallest ordinary letters begin

    @property
    def flat(self) -> bool:
        return self.ink[1] - self.ink[0] < 1.15 * (self.bottom - self.top)

    @property
    def middle(self) -> float:
        return (self.top + self.bottom) / 2 - (.03 if self.flat else .07) * self.em


def size_of(mask: np.ndarray, tall: float) -> Size | None:
    """Measured in three ways, because each of them fails for some words; the middle one of the three counts."""
    rows = mask.sum(axis=1)
    r = np.convolve(rows.astype(float), [.25, .5, .25], "same")
    ys = np.flatnonzero(rows > 1)
    if not len(ys):
        return None
    ink = (int(ys[0]), int(ys[-1]) + 1)
    # 1. The densest stretch of rows.
    dense = max(runs(r > .42 * np.percentile(r[r > 0], 85)), key=lambda q: q[1] - q[0])
    # 2. The line most letters stand on, and the lowest line on which a fair share of them begins.
    marks = []
    for a, b in runs(mask.any(axis=0)):
        q = np.flatnonzero(mask[:, a:b].any(axis=1))
        marks.append((int(q[0]), int(q[-1]) + 1, min(b - a, tall)))
    near = max(1.5, .04 * tall)
    foot = max(marks, key=lambda m: sum(w for _, b, w in marks if abs(b - m[1]) <= near))[1]
    heads = sorted(((a, w) for a, b, w in marks if abs(b - foot) <= 2 * near), reverse=True)
    total = sum(w for _, w in heads)
    stand = dense
    for a, _ in heads:
        same = [(q, w) for q, w in heads if abs(q - a) <= near]
        if sum(w for _, w in same) >= .22 * total and foot - a > .25 * tall:
            stand = (round(sum(q for q, _ in same) / len(same)), foot)
            break

    def em(q: tuple[int, int]) -> float:
        return (q[1] - q[0]) / (FLAT if ink[1] - ink[0] < 1.15 * (q[1] - q[0]) else SMALL)
    size = sorted((em(dense), em(stand), tall / LINE))[1]
    top, bottom = min((dense, stand), key=lambda q: abs(em(q) - size))
    tops = sorted((a, w) for a, b, w in marks)
    seen, head = 0., tops[0][0]
    for a, w in tops:                                   # a bar between two links is no letter: leave out the topmost tenth
        head, seen = a, seen + w
        if seen > .1 * sum(w for _, w in tops):
            break
    return Size(top, bottom, size, ink, foot, head)


@dataclass
class Word:
    x0: int
    x1: int
    letters: list[tuple[int, int]]      # columns of the letters or strokes that stand apart
    diff: np.ndarray
    colour: np.ndarray

    @property
    def parts(self) -> int:
        return len(self.letters)

    def like(self, other: "Word") -> bool:
        if float(np.abs(self.colour - other.colour).max()) < 40:
            return True
        a, b = float(np.linalg.norm(self.diff)), float(np.linalg.norm(other.diff))
        return angle(self.diff, other.diff) < 14 and min(a, b) > .6 * max(a, b)


@dataclass
class Label:
    x0: int
    x1: int
    middle: float
    em: float
    ink: tuple[int, int]
    foot: int
    rows: tuple[int, int]       # as the network marked them
    words: list[Word] = field(default_factory=list)
    before: "Label | None" = None       # the label right before it, if only a gap a little too wide for a space divides them


@dataclass
class Strip:
    """A stretch of one line: how much each pixel differs from what the letters stand on."""
    x0: int
    y0: int
    colour: np.ndarray
    diff: np.ndarray
    ink: np.ndarray
    mask: np.ndarray = None
    gap: float = GAP            # a wider one divides two labels; `words` adapts it to this line
    walls: list[int] = field(default_factory=list)

    def letters(self, em: float) -> list[tuple[int, int]]:
        """Column ranges of letters and icons. What ends the line (a button's edge, a bar, another button) goes to `walls`."""
        faint = self.ink > 24
        self.mask = np.zeros_like(faint)
        solid = []
        for a, b in runs(faint.any(axis=0)):
            m = faint[:, a:b]
            if m.mean(axis=0).max() > .92 or (b - a > 1.6 * em and m.mean() > .75):        # no letter is a stroke as tall as the band
                solid.append((a, b))
        self.walls = [a for a, _ in solid]
        top = self.ink.max(axis=0)
        ends = [0, *(q for w in solid for q in w), faint.shape[1]]
        for a, b in zip(ends[::2], ends[1::2]):
            if b - a > 2:
                # Letters are what is much darker than its surroundings; pale text beside a dark button must not get lost.
                r = int(1.2 * em)
                around = np.lib.stride_tricks.sliding_window_view(np.pad(top[a:b], r), 2 * r + 1).max(axis=1)
                self.mask[:, a:b] = self.ink[:, a:b] > np.maximum(24., .4 * around)
        tall = len(self.mask)
        for a, b in runs(self.mask.any(axis=0)):
            if b - a > 1.2 * em:
                self.drop_underline(a, b, em)
            lines = runs(self.mask[:, a:b].any(axis=1))         # what reaches in from above or below is no letter of this line
            if lines and lines[0][0] == 0 and lines[0][1] < .45 * tall:
                self.mask[:lines[0][1], a:b] = False
            if lines and lines[-1][1] == tall and lines[-1][0] > .55 * tall:
                self.mask[lines[-1][0]:, a:b] = False
        return runs(self.mask.any(axis=0))

    def drop_underline(self, a: int, b: int, em: float) -> None:
        """A line under the text would hide the gaps between the letters."""
        part = self.mask[:, a:b]
        for y0, y1 in runs(part.mean(axis=1) > .93):
            if y1 - y0 <= max(3, .16 * em) and y0 > .45 * len(part):
                part[max(0, y0 - 1):y1 + 1] = False     # with its soft edges

    def labels(self, box: Box) -> list[Label] | None:
        """What stands on this line, left to right. None when the letters could not be told apart."""
        blobs = self.letters(box.tall / LINE)
        here = np.zeros(self.mask.shape[1], bool)
        for a, b in blobs:
            if b + self.x0 > box.x0 - 4 and a + self.x0 < box.x1 + 4:
                here[a:b] = True
        size = size_of(self.mask[:, here], box.tall) if here.any() else None
        if size is None:
            return None
        words = self.words(blobs, size)
        out = self.chained([[w] for w in words], lambda a, b: b[0].x0 - a[-1].x1 <= self.gap * size.em)
        out = [c for run in self.chained([[c] for c in out], one_space_apart) for c in typed_together(run)]
        labels = []
        for words in out:
            own = size_of(self.mask[:, words[0].x0:words[-1].x1], box.tall)
            if own is None or not .75 < own.em / size.em < 1.33:
                own = size
            for w in words:
                w.x0 += self.x0
                w.x1 += self.x0
            labels.append(Label(words[0].x0, words[-1].x1, self.y0 + own.middle, own.em, (self.y0 + own.ink[0], self.y0 + own.ink[1]), self.y0 + own.bottom, (box.y0, box.y1), words))
        for a, b in zip(labels, labels[1:]):
            if b.x0 - a.x1 < .62 * b.em and a.words[-1].like(b.words[0]) and not self.between(a.x1 - self.x0, b.x0 - self.x0):
                b.before = a
        return labels

    def more_ink(self, x0: int, x1: int, em: float) -> bool:
        """Does something stand in this part of the line, although no letters were found there? The network's marks often reach
        over empty places between two labels, so that they alone prove nothing. Nor does a text that is hardly to be seen."""
        faint = max(14., .2 * float(np.percentile(self.ink[self.mask], 75))) if self.mask.any() else 14.
        return x1 - x0 > .95 * em and int((self.ink[:, max(0, x0 + 2 - self.x0):x1 - self.x0].max(axis=0, initial=0) > faint).sum()) > .3 * em

    def words(self, blobs: list[tuple[int, int]], size: Size) -> list[Word]:
        em = size.em
        gaps = [(b[0] - a[1]) / em for a, b in zip(blobs, blobs[1:])]
        apart = len(gaps) > 3 and min(gaps) > .28 and max(gaps) < .8                 # every single letter: D e l e t e
        close = gaps if apart else [g for g in gaps if g < .35]
        spaced = float(np.median(close)) if len(close) > 2 else .08                  # letters set apart have words set further apart
        inside = max(.16, 1.5 * spaced)
        least = self.gap
        self.gap = least + max(0., spaced - .06) + 1.5 * max(0., spaced - .12)
        found: list[list[tuple[int, int]]] = []
        for i, (a, b) in enumerate(blobs):
            before = (a - blobs[i - 1][1]) / em if i else 9.
            after = (blobs[i + 1][0] - b) / em if i + 1 < len(blobs) else 9.
            if self.is_bar(a, b, size, before, after, max(.22, spaced + .12)) or (b - a > 1.6 * em and self.mask[:, a:b].mean(axis=1).max() > .97):
                self.walls.append(a)                    # a bar, or a piece of another surface
            elif found and a - found[-1][-1][1] < inside * em and not self.between(found[-1][-1][1], a):
                found[-1].append((a, b))
            else:
                found.append([(a, b)])
        spaces = [g for g in ((b[0][0] - a[-1][1]) / em for a, b in zip(found, found[1:])) if max(.24, inside + .02) < g < self.gap]
        if spaces and least == GAP:                     # the words of one label stand about equally far apart
            self.gap = min(self.gap, max(GAP - .04, 1.62 * min(spaces)))
        out = []
        for letters in found:
            a, b = letters[0][0], letters[-1][1]
            m, v = self.mask[:, a:b], self.ink[:, a:b]
            if m.sum() >= .015 * em * em:
                strongest = v >= np.percentile(v[m], 60)
                out.append(Word(a, b, letters, self.diff[:, a:b][strongest].mean(axis=0), self.colour[:, a:b][strongest].mean(axis=0)))
        return out

    def chained(self, chains: list[list], together: Callable[[list, list], bool]) -> list[list]:
        """Join neighbours that belong together, unless their colours differ or something stands between them."""
        out = chains[:1]
        for c in chains[1:]:
            last, first = letters_and_words(out[-1])[1][-1], letters_and_words(c)[1][0]
            if last.like(first) and not self.between(last.x1, first.x0) and together(out[-1], c):
                out[-1] = out[-1] + c
            else:
                out.append(c)
        return out

    def between(self, a: int, b: int) -> bool:
        return any(a <= w < b for w in self.walls)

    def is_bar(self, a: int, b: int, size: Size, before: float, after: float, free: float) -> bool:
        """A bar or slash between two links: a single straight stroke with room on both sides."""
        m, em = self.mask[:, a:b], size.em
        ys = np.flatnonzero(m.any(axis=1))
        top, low = ys[0], ys[-1] + 1
        if b - a < .16 * em:
            if low - top < .6 * em or m[top:low].mean() < .65 or min(before, after) < free:
                return False
            # The word "I" looks the same, but it stands on the line and begins a label.
            return low > size.foot + .08 * em or (max(before, after) < 1.2 and (before < GAP or low - top > .82 * em))
        if not .3 * em < b - a < .65 * em or low - top < .65 * em or m.mean() > .45 or min(before, after) < .5 * free:
            return False
        middle = np.array([np.flatnonzero(m[y]).mean() for y in ys])
        return bool(middle.std() > 0 and np.corrcoef(ys, middle)[0, 1] < -.985)


@dataclass
class View:
    """The picture around the point, and the surface the point is on."""
    rgb: np.ndarray
    grey: np.ndarray
    small: np.ndarray   # css px, a window of the picture
    region: Region
    x0: int             # of the window, css px
    y0: int
    scale: int

    def share(self, b: Box) -> float:
        k = self.scale
        return self.region.share(b.x0 // k - self.x0, b.y0 // k - self.y0, b.x1 // k - self.x0, b.y1 // k - self.y0)

    def filled(self) -> bool:
        """Is this a button with a colour of its own? Then everything on it is one label, however wide its spaces are."""
        q = self.region.box
        if not self.region.closed or q.tall > 60:
            return False
        h, w = self.small.shape[:2]
        y0, y1, x0, x1 = max(0, q.y0 - 6), min(h - 1, q.y1 + 5), max(0, q.x0 - 6), min(w - 1, q.x1 + 5)
        ring = np.concatenate([self.small[y0, x0:x1], self.small[y1, x0:x1], self.small[y0:y1, x0], self.small[y0:y1, x1]])
        return float(np.abs(np.median(ring, axis=0) - np.median(self.small[self.region.mask], axis=0)).max()) > 16

    def drawing(self, at: Box, texts: list[Box]) -> Box | None:
        """What is drawn at a place of the window, as far as it holds together; the given texts do not count. In css px."""
        ink = ~self.region.mask
        for b in texts:
            ink[max(0, b.y0 // self.scale - self.y0):max(0, b.y1 // self.scale - self.y0), max(0, b.x0 // self.scale - self.x0):max(0, b.x1 // self.scale - self.x0)] = False
        old, b, near = None, at, 0
        while b != old and b.tall < 130 and b.x1 - b.x0 < 130:
            old, x, y = b, max(0, b.x0 - near), max(0, b.y0 - near)
            part = ink[y:max(0, b.y1 + near), x:max(0, b.x1 + near)]
            ys, xs = np.flatnonzero(part.any(axis=1)), np.flatnonzero(part.any(axis=0))
            if not len(ys):
                return None
            b, near = Box(x + int(xs[0]), y + int(ys[0]), x + int(xs[-1]) + 1, y + int(ys[-1]) + 1), 4
        return b if b == old else None

    def strip(self, box: Box, reach: int) -> Strip | None:
        """The line of a box, with its letters told apart from what they stand on. None on a picture."""
        k, q = self.scale, self.region.box
        y0, y1 = max(0, box.y0 - box.tall // 10), min(self.rgb.shape[0], box.y1 + box.tall // 10)
        x0, x1 = max(0, box.x0 - reach), min(self.rgb.shape[1], box.x1 + reach)
        if self.share(box) < .3:
            return self.on_picture(x0, x1, y0, y1)
        if (q.x0 + self.x0 - 5) * k > box.x0 or (q.x1 + self.x0 + 5) * k < box.x1:
            return None                                 # the surface ends in the middle of the line: a picture
        y0, y1 = max(y0 // k, q.y0 + self.y0), min(-(-y1 // k), q.y1 + self.y0)     # css px from here
        x0, x1 = max(x0 // k, q.x0 + self.x0), min(-(-x1 // k), q.x1 + self.x0)
        if y1 - y0 < 5 or x1 - x0 < 3:
            return None
        c = np.s_[y0 - self.y0:y1 - self.y0, x0 - self.x0:x1 - self.x0]
        m = self.region.mask[c]
        inner = m[:, max(0, box.x0 // k - x0):box.x1 // k - x0]
        if inner.size and min(inner[:3].any(axis=0).mean(), inner[-3:].any(axis=0).mean()) < .8:
            return None                                 # above and below the letters there should be nothing but the surface
        paper = paper_of(self.small[c], m)
        if paper is None:
            return None
        part = self.rgb[y0 * k:y1 * k, x0 * k:x1 * k].astype(np.int16)
        diff = part - (np.repeat(paper, k, axis=0) if len(paper) > 1 else paper)[None]
        ink = most(np.abs(diff))
        if self.region.closed:                          # what lies beyond a round end of the button is no ink of ours
            first, last = m.argmax(axis=0), m.shape[0] - m[::-1].argmax(axis=0)
            rows, cols = np.arange(m.shape[0])[:, None], np.arange(m.shape[1]) + x0 - self.x0
            end = (cols < q.x0 + q.tall // 2) | (cols >= q.x1 - q.tall // 2)
            ink = np.where(np.repeat(np.repeat(((rows < first) | (rows >= last)) & end, k, axis=0), k, axis=1), 0, ink)
        return Strip(x0 * k, y0 * k, part, diff, ink, gap=WIDE if self.filled() else GAP)

    def on_picture(self, x0: int, x1: int, y0: int, y1: int) -> Strip | None:
        """Without a surface to follow, the rows above and below the letters tell what they stand on."""
        part = self.rgb[y0:y1, x0:x1].astype(np.int16)
        h, w = part.shape[:2]
        rim = np.concatenate([part[:max(2, h // 9)], part[-max(2, h // 9):]])
        edges = np.linspace(0, w, max(1, round(w / max(8, h * .6))) + 1).astype(int)
        med = np.array([np.median(rim[:, a:b].reshape(-1, 3), axis=0) for a, b in zip(edges[:-1], edges[1:])])
        middle, cols = (edges[:-1] + edges[1:]) / 2, np.arange(w)
        paper = np.stack([np.interp(cols, middle, med[:, i]) for i in range(3)], axis=1)
        if (most(np.abs(rim - paper)) < 14).mean() < .9:
            return None
        diff = part - paper[None]
        return Strip(x0, y0, part, diff, most(np.abs(diff)))


def panel_of(coarse: np.ndarray, v: View, x: int, y: int) -> tuple[Box, np.ndarray, int, bool]:
    """The dialog or card with the button at x, y. All in pixels of `coarse`, which shows two css px as one.

    Returns the part to read, the surfaces that belong to it, where the strip with the button begins, and whether it is no
    dialog at all but the open page.
    """
    h, w = coarse.shape[:2]
    surfaces = Surfaces(coarse)
    q = v.region.box
    x0, y0, x1, y1 = (n // 2 for n in (q.x0 + v.x0, q.y0 + v.y0, q.x1 + v.x0, q.y1 + v.y0))

    def is_page(r: Region) -> bool:
        return r.box.y0 <= 0 or r.box.tall > .8 * h or (r.box.x0 <= 0 and r.box.x1 >= w and r.box.y1 >= h)
    # The question stands above a button, or beside it on the same surface.
    place = ((x0 + x1) // 2, y0 - 3, 1) if v.region.closed and y1 - y0 <= 40 else (x, y, 4)
    panel = surfaces.at(*place)
    if is_page(panel):                                  # a white dialog on a very light page runs out at its soft corners
        b = Surfaces(coarse, EDGE // 2).at(*place)
        if not is_page(b) and b.box.tall > 30 and b.box.x1 - b.box.x0 > 60 and b.share(b.box.x0, b.box.y0, b.box.x1, b.box.y1) > .6:
            inside = np.zeros_like(panel.mask)          # a finer look finds the outline, but frays around the letters
            inside[b.box.y0:b.box.y1, b.box.x0:b.box.x1] = True
            panel = Region(panel.mask & inside, b.box, True)
    low, q, page = min(h, max(y1, y) + 6), panel.box, is_page(panel)
    top, left, right = max(q.y0, low - 120) if page else q.y0, q.x0, q.x1       # of a page only what stands right above the button
    mask, tall, up, strip = panel.mask, q.tall, panel, top
    for _ in range(2):                                  # the buttons often have a strip of their own below the question
        if tall > 40 or is_page(up):
            break
        up = surfaces.at((left + right) // 2, top - 3, 1)
        if up.box.y0 >= top:
            break
        mask = mask | up.mask
        tall = min(top - up.box.y0, 110)
        top -= tall
    return Box(left, top, right, low), mask, strip, page


def paper_of(s: np.ndarray, m: np.ndarray) -> np.ndarray | None:
    """The colour of a surface along a line: one, or one per column on a gradient."""
    if not m.any():
        return None
    one = np.median(s[m], axis=0)
    if (np.abs(s[m] - one).max(axis=1) < 12).mean() > .85:
        return one[None]
    n = m.sum(axis=0)
    mean = (s * m[..., None]).sum(axis=0) / np.maximum(n, 1)[:, None]
    have = np.flatnonzero(n > 0)
    paper = np.stack([np.interp(np.arange(m.shape[1]), have, mean[have, i]) for i in range(3)], axis=1)
    even = (np.abs(s - paper[None]).max(axis=2)[m] < 14).mean()
    return paper if even > .9 else None                 # a picture shines through


def letters_and_words(part: list) -> tuple[list[float], list[Word]]:
    """The middles of all letters, and the words, of a list of words or of lists of words."""
    words = [w for p in part for w in (p if isinstance(p, list) else [p])]
    return [(x0 + x1) / 2 for w in words for x0, x1 in w.letters], words


def one_space_apart(a: list, b: list) -> bool:
    """In a typewriter face every letter and every space is equally wide, so that one space looks like a wide gap."""
    first, second = letters_and_words(a)[0], letters_and_words(b)[0]
    steps = np.concatenate([np.diff(first), np.diff(second)])
    return len(steps) > 1 and abs((second[0] - first[-1]) / float(np.median(steps)) - 2) < .16


def typed_together(run: list[list[Word]]) -> list[list[Word]]:
    """Join the longest stretches that are set in a typewriter face."""
    out, i = [], 0
    while i < len(run):
        end = next((j for j in range(len(run), i + 1, -1) if typed(run[i:j])), i + 1)
        out.append(sum(run[i:end], []))
        i = end
    return out


def typed(run: list[list[Word]]) -> bool:
    """Are these really set in a typewriter face? In other faces the distances from letter to letter vary much more."""
    steps = np.diff(letters_and_words(run)[0])
    steps = steps / float(np.median(steps))
    off = np.minimum(np.abs(steps - 1), np.abs(steps - 2))
    return bool((off < .15).mean() > .85) if len(steps) > 7 else bool((off < .1).all() and len(steps) > 3)


def whole(box: Box) -> Label:
    em = box.tall / LINE
    middle = (box.y0 + box.y1) / 2 - .02 * em
    return Label(box.x0, box.x1, middle, em, (box.y0, box.y1), int(middle + .35 * em), (box.y0, box.y1))


def wholes(row: list[Box]) -> list[Label]:
    """The boxes of a line as they are; where two of them touch, they are words of one label."""
    out: list[Box] = []
    for b in sorted(row, key=lambda b: b.x0):
        if out and b.x0 - out[-1].x1 < .2 * b.tall and abs(b.y0 + b.y1 - out[-1].y0 - out[-1].y1) < .7 * b.tall:
            out[-1] = Box(out[-1].x0, min(out[-1].y0, b.y0), max(out[-1].x1, b.x1), max(out[-1].y1, b.y1))
        else:
            out.append(b)
    return [whole(b) for b in out]


def seen_by_people(grey: np.ndarray, lines: list[Label]) -> list[Label]:
    """Without the rows in nearly the colour of the button: the networks read them, nobody else does."""
    def contrast(lab: Label) -> float:
        part = grey[lab.rows[0]:lab.rows[1], lab.x0:lab.x1].astype(float)
        return float(np.percentile(np.abs(part - np.median(part)), 98)) if part.size else 0.
    strong = [contrast(lab) for lab in lines]
    return [lab for lab, c in zip(lines, strong) if c > .15 * max(strong)]


def one_text(lines: list[Label]) -> bool:
    """Is this one text that was broken over several rows? The rows of a menu stand further apart."""
    em = sum(l.em for l in lines) / len(lines)
    for a, b in zip(lines, lines[1:]):
        if b.foot - a.foot > 1.7 * em or max(a.em, b.em) > 1.6 * min(a.em, b.em):
            return False
        if a.rows[1] - b.rows[0] > .5 * min(a.rows[1] - a.rows[0], b.rows[1] - b.rows[0]):
            return False                                # an icon and the text beside it are no two rows
        if min(abs(a.x0 - b.x0), abs(a.x0 + a.x1 - b.x0 - b.x1) / 2, abs(a.x1 - b.x1)) > .9 * em:
            return False
        if a.words and b.words:                         # an explanation below a title is paler
            one, two = float(np.linalg.norm(a.words[0].diff)), float(np.linalg.norm(b.words[0].diff))
            if min(one, two) < .78 * max(one, two):
                return False
    return True


def is_title(a: Label, b: Label) -> bool:
    """Is `b` only an explanation of `a`? It begins at the same place, and is smaller or paler."""
    if abs(a.x0 - b.x0) > .8 * a.em or not a.words or not b.words:
        return False
    return a.em > 1.1 * b.em or float(np.linalg.norm(b.words[0].diff)) < .78 * float(np.linalg.norm(a.words[0].diff))


def goes_on(above: list[Box], below: list[Box], right: int) -> bool:
    """Is the line below the continuation of the one above? Then the one above is full: not even a word more would fit before
    `right`. Lines that stand for themselves, and rows of a table, must not be run together."""
    a, b = above[0], below[0]
    return (len(above) + len(below) == 2 and .8 < a.tall / b.tall < 1.25 and b.y0 + b.y1 - a.y0 - a.y1 < 2.6 * a.tall and a.x1 > right - 3.5 * a.tall
            and min(abs(a.x0 - b.x0), abs(a.x0 + a.x1 - b.x0 - b.x1) / 2) < .5 * a.tall)


def in_rows(boxes: list[Box]) -> list[list[Box]]:
    """Put boxes that stand on one line together. An icon beside two lines belongs to neither."""
    rows: list[list[Box]] = []
    for b in sorted(boxes, key=lambda b: b.y0 + b.y1):
        if rows and all(abs(b.y0 + b.y1 - q.y0 - q.y1) < .7 * min(b.tall, q.tall) for q in rows[-1]):
            rows[-1].append(b)
        else:
            rows.append([b])
    return rows
