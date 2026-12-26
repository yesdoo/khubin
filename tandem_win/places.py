"""Where the bar sits, in css px. Nothing here knows a window system: on Linux the same lines stand in tandem/ui/windows.py, and the
port should let all three systems use one copy."""
from __future__ import annotations

import math
from typing import NamedTuple


class Rect(NamedTuple):
    x: int
    y: int
    w: int
    h: int


WIDTH, HEIGHT = 584, 660                    # of the window, which is mostly empty
EDGE = 12                                   # between the capsule and the side of the screen, at the left and right end
SLOTS = {"left": 0.0, "center": 0.5, "right": 1.0}
ROOM = (460, 222)                           # what the capsule and the sentence below it may cover, from the top of the window on
CARD = 400                                  # its height when a question is open


def _overlap(a: Rect, b: Rect) -> int:
    return max(0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x)) * max(0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))


def ends(whole: Rect, free: Rect) -> tuple[float, float, float, int]:
    """Where our window has to be for a capsule at the left end, in the middle and at the right end, and its top."""
    return free.x, whole.x + (whole.w - WIDTH) / 2, free.x + free.w - WIDTH, free.y


def corner(at: float, whole: Rect, free: Rect) -> tuple[float, int]:
    """Where the window is when the bar is there. The page moves the capsule inside the window by the same share, so that a capsule
    at the left end grows to the right only, and one in the middle to both sides."""
    left, middle, right, top = ends(whole, free)
    return (left + (middle - left) * at * 2 if at < 0.5 else middle + (right - middle) * (at * 2 - 1)), top


def room(at: float, whole: Rect, free: Rect, card: bool = False) -> Rect:
    """What the bar and whatever opens below it may cover when it is there."""
    (x, y), (w, h) = corner(at, whole, free), ROOM
    return Rect(round(x + EDGE + at * (WIDTH - 2 * EDGE - w)), y, w, CARD if card else h)


def best(spots: list[Rect], home: float, whole: Rect, free: Rect, card: bool = False) -> float:
    """The end of the screen where we hide the least of these places. The nearest one when it makes no difference."""
    def hidden(at: float) -> float:
        r = room(at, whole, free, card)
        return sum(_overlap(r, q) / max(1, q.w * q.h) for q in spots)
    return min((home, *sorted(SLOTS.values(), key=lambda at: abs(at - home))), key=lambda at: round(hidden(at), 1))


def dragged(x: float, grip: float, width: float, whole: Rect, free: Rect) -> float:
    """Where along the top the bar is when the mouse, at x, holds a capsule of this width at `grip`."""
    spare = WIDTH - 2 * EDGE - width
    left, middle, right = (e + EDGE + share * spare for e, share in zip(ends(whole, free), SLOTS.values()))
    x = min(right, max(left, x - grip))
    return (x - left) / (middle - left) / 2 if x < middle else 0.5 + (x - middle) / (right - middle) / 2


def rounded(x: int, y: int, w: int, h: int, radius: int) -> list[Rect]:
    """A rectangle with round corners as a few plain ones, from top to bottom."""
    r = max(0, min(radius, w // 2, h // 2))
    top: list[Rect] = []
    bottom: list[Rect] = []
    start, inset = 0, None                  # rows of the top corner that are equally wide go together
    for row in range(r + 1):
        cut = 0 if row == r else r - round(math.sqrt(r * r - (r - row - 0.5) ** 2))
        if inset is None:
            inset = cut
        elif cut != inset:
            top.append(Rect(x + inset, y + start, w - 2 * inset, row - start))
            bottom.insert(0, Rect(x + inset, y + h - row, w - 2 * inset, row - start))
            start, inset = row, cut
    middle = Rect(x + inset, y + start, w - 2 * inset, h - 2 * start)
    return [q for q in (*top, middle, *bottom) if q.w > 0 and q.h > 0]
