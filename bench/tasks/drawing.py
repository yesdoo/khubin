"""The drawing pad. The checks look at the lines themselves: their shape, colour and place."""
from __future__ import annotations

import math

from . import Task

PAPER = (1100, 620)
RED, BLUE = "#d62828", "#2457d6"
Point = tuple[float, float]


def ink(stroke: dict) -> list[Point]:
    """Points along what the stroke looks like on the paper, at most 4 px apart."""
    p = [tuple(q) for q in stroke["points"]]
    (x0, y0), (x1, y1) = p[0], p[-1]
    if stroke["tool"] == "oval":
        cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, abs(x1 - x0) / 2, abs(y1 - y0) / 2
        return [(cx + rx * math.cos(a / 60 * math.tau), cy + ry * math.sin(a / 60 * math.tau)) for a in range(61)]
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)] if stroke["tool"] == "box" else [p[0], p[-1]] if stroke["tool"] == "line" else p
    out = []
    for (ax, ay), (bx, by) in zip(corners, corners[1:]):
        n = max(1, math.ceil(math.hypot(bx - ax, by - ay) / 4))
        out += [(ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(n)]
    return [*out, corners[-1]]


def box(points: list[Point]) -> tuple[float, float, float, float]:
    xs, ys = [x for x, _ in points], [y for _, y in points]
    return min(xs), min(ys), max(xs), max(ys)


def not_round(points: list[Point]):
    """Problems with these points as a circle."""
    x0, y0, x1, y1 = box(points)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    away = [math.hypot(x - cx, y - cy) for x, y in points]
    mean = sum(away) / len(away) or 1.0
    spread = math.sqrt(sum((a - mean) ** 2 for a in away) / len(away)) / mean
    if spread > 0.09:                       # a square has 0.11
        yield f"it is not round: the distance from its middle varies by {spread:.0%}"
    around = {int((math.atan2(y - cy, x - cx) + math.pi) / math.tau * 24) % 24 for x, y in points}
    if len(around) < 21:
        yield f"the circle is open: only {len(around)} of 24 directions have ink"


def stroke(tool: str, colour: str, *points: Point) -> dict:
    return {"tool": tool, "colour": colour, "width": 4, "points": [list(p) for p in points]}


def ring(cx: float, cy: float, r: float, share: float = 1.0) -> list[Point]:
    return [(round(cx + r * math.cos(a / 72 * math.tau)), round(cy + r * math.sin(a / 72 * math.tau))) for a in range(round(72 * share) + 1)]


class Circle(Task):
    id = "draw-circle"
    says = "วาดวงกลมสีแดงใหญ่ ๆ กลางกระดาษให้หน่อย"
    tags = "browser drag"
    page = "draw/"
    wrong = {"black": lambda w, hand: w.site.do("draw", "stroke", stroke("oval", "#1c2330", (350, 110), (750, 510))),
             "a square": lambda w, hand: w.site.do("draw", "stroke", stroke("box", RED, (350, 110), (750, 510))),
             "in the corner": lambda w, hand: w.site.do("draw", "stroke", stroke("pen", RED, *ring(150, 130, 100))),
             "half a circle": lambda w, hand: w.site.do("draw", "stroke", stroke("pen", RED, *ring(550, 310, 180, 0.5)))}

    def check(self, w):
        strokes = [s for s in w.site.state("draw")["strokes"]]
        points = [p for s in strokes if s["colour"] == RED for p in ink(s)]
        if not points:
            yield f"there is nothing red on the paper ({len(strokes)} lines in all)"
            return
        x0, y0, x1, y1 = box(points)
        if min(x1 - x0, y1 - y0) < 180:
            yield f"it is only {x1 - x0:.0f} x {y1 - y0:.0f} px, not big"
        if abs((x0 + x1) / 2 - PAPER[0] / 2) > 150 or abs((y0 + y1) / 2 - PAPER[1] / 2) > 110:
            yield f"its middle is at {(x0 + x1) / 2:.0f}, {(y0 + y1) / 2:.0f}, not in the middle of the paper"
        yield from not_round(points)

    def solve(self, w, hand):
        w.site.do("draw", "stroke", stroke("pen", RED, *ring(550, 310, 200)))


class House(Task):
    id = "draw-house"
    says = "ใช้ปากกาสีน้ำเงินวาดบ้านง่าย ๆ หลังนึง ให้มีหลังคาสามเหลี่ยม"
    tags = "browser drag"
    limit = 120
    page = "draw/"
    wrong = {"a flat roof": lambda w, hand: w.site.do("draw", "stroke", stroke("box", BLUE, (350, 200), (700, 500))),
             "a roof without walls": lambda w, hand: w.site.do("draw", "stroke", stroke("pen", BLUE, (350, 400), (550, 200), (750, 400), (350, 400)))}

    def check(self, w):
        points = [p for s in w.site.state("draw")["strokes"] if s["colour"] == BLUE for p in ink(s)]
        if not points:
            yield "there is nothing blue on the paper"
            return
        x0, y0, x1, y1 = box(points)
        width, height = x1 - x0, y1 - y0
        if min(width, height) < 100:
            yield f"the drawing is only {width:.0f} x {height:.0f} px"
            return
        top = [x for x, y in points if y < y0 + height * 0.08]
        if max(top) - min(top) > width * 0.4 or not 0.25 < ((max(top) + min(top)) / 2 - x0) / width < 0.75:
            yield "it does not come to a point in the middle at the top, so there is no pointed roof"
        # Walls: ink at both sides over the whole lower part. A lone roof is wide only at its very bottom.
        low = [(x, y) for x, y in points if y > y0 + height * 0.6]
        lx0, lx1 = min(x for x, _ in low), max(x for x, _ in low)
        for name, near in (("left", lambda x: x < lx0 + width * 0.12), ("right", lambda x: x > lx1 - width * 0.12)):
            wall = [y for x, y in low if near(x)]
            if not wall or max(wall) - min(wall) < height * 0.3:        # the slope of a lone roof covers 0.24
                yield f"there is no {name} wall"

    def solve(self, w, hand):
        for s in (stroke("pen", BLUE, (400, 300), (400, 500), (700, 500), (700, 300), (400, 300)), stroke("pen", BLUE, (380, 300), (550, 150), (720, 300)),
                  stroke("pen", BLUE, (520, 500), (520, 400), (580, 400), (580, 500))):
            w.site.do("draw", "stroke", s)
