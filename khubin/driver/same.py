"""Is a place on the screen still what the AI saw in its picture?

Between the picture and a click lies a second or two, and often a few steps of our own. A click must not land on what has
come there since: a dialog, the next row of a list that has moved up, a box that somebody has ticked meanwhile. No matter
are another light (a page that lay in the shade of a dialog, a marked row), a hover colour, a blinking caret, a button that
has moved by a hair, and our own drawings. So the light is evened out first, and what counts is how much of the letters
and edges is different.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, Iterable

import numpy as np
from PIL import Image

from .own import Own
from .pictures import Shot

if TYPE_CHECKING:
    from .system import Rect, Screen

NEAR = (30, 15)                 # css px to each side of the point: about the size of a button
LINES = (200, 10), (500, 10)    # and of the line in which it stands: in a list every row has the same buttons
WHOLE = 2000                    # and all of that line in its window: the name of a row may stand far away from its buttons
NUDGE = (8, 4)                  # css px that a button may have moved: the click still meets it
INK = 24                        # of 255 in brightness; so far away from the background is a letter, an edge or a picture
COLOUR = 34                     # of 255 in one colour; a hover highlight stays below
ALIKE = 0.8                     # the same thing in another light has a correlation above this
PIECE = 40                      # css px of a line that are judged together
FEW, MANY = 40, 120             # css px² that have to be different near the point, and that a line must have to be judged
STROKE = 12, 60                 # of 255: neighbouring pixels that differ less belong to no letter; what differs more counts no more
SAME_ROW, GONE = 0.985, 0.02    # of 1: so alike is a line to itself, whatever light falls on it; and so much of it has to be gone from its place
ELSEWHERE = 12, 0.9             # css px that a row has moved at least, and how alike it is to itself there. Measured: other rows are 0.95 at most
FAR = 250                       # css px to each side; what the mouse changes below it is seldom wider than twice as much
SOMETHING = 15                  # css px² of a letter or a small icon; with less the place is empty
ROW = 12                        # css px above and below a button that a person has said yes to: the whole row, as wide as the window
ANOTHER, CLOCK = 4, 48          # css px of its width that look new: more than a caret is another row; a running clock is no more than 48
FLIGHT = 240                    # css px around its place in the picture in which a thing that moves is looked for
FOUND = 0.84                    # of 1, see _likeness. Measured: a thing has at least 0.867 with itself, a cross 0.811 with a star of the same size
SHADE = 10                      # of 255 in one colour; the same thing drawn once more differs by less
PALE = 40                       # letters and icons that may have become paler or darker, all others being as they were
LIT, EVEN, BESIDE = 60, 8, 10   # of 255: what a thing below the mouse may be lighter or darker, everywhere by as much; css px around the place where it was pressed
LEVELS = np.array([0.114, 0.587, 0.299], np.float32)


@dataclass
class Patch:
    """The surroundings of a point in half size, as wide as the longest line."""
    at: tuple[int, int]                 # the point, in this patch
    pixels: np.ndarray                  # height, width, 3
    hidden: np.ndarray                  # height, width: our own bar and drawings, below which we do not see


def _rect(screen: Screen, x: int, y: int, scale: float) -> tuple[int, int, int, int]:
    w, h = screen.size()
    dx, dy = round(WHOLE * scale), round((NEAR[1] + NUDGE[1]) * scale)
    return max(0, x - dx) & ~1, max(0, y - dy) & ~1, max(8, min(w, x + dx)) & ~1, max(8, min(h, y + dy)) & ~1


def now(screen: Screen, own: Own, x: int, y: int, scale: float) -> Patch:
    x0, y0, x1, y1 = _rect(screen, x, y, scale)
    rect = (x0, y0, x1 - x0, y1 - y0)
    return Patch(((x - x0) // 2, (y - y0) // 2), _half(screen.part(rect)), screen.hidden(own, rect))


def _half(pixels: np.ndarray) -> np.ndarray:
    h, w = pixels.shape
    return np.asarray(Image.frombuffer("RGBX", (w, h), pixels, "raw", "RGBX", 0, 1).reduce(2))[..., :3]


def then(screen: Screen, shot: Shot, x: int, y: int, scale: float) -> Patch | None:
    """The same place in the picture. None when the screen had another size, or nothing is known of the picture."""
    w, h = screen.size()
    if shot.half is None or shot.half.shape[:2] != ((h + 1) // 2, (w + 1) // 2):
        return None
    x0, y0, x1, y1 = (v // 2 for v in _rect(screen, x, y, scale))
    return Patch((x // 2 - x0, y // 2 - y0), shot.half[y0:y1, x0:x1, :3], _hidden(shot, x0, y0, x1, y1))


def leave_out(screen: Screen, patch: Patch, x: int, y: int, scale: float, window: Rect | None, moving: np.ndarray, cell: int) -> None:
    """What lies outside the window of the button, and what moves there all the time (a film, a ticker), says nothing about
    its line. moving: squares of the screen, `cell` screen px wide."""
    x0, y0, x1, y1 = _rect(screen, x, y, scale)
    if window:
        left, right = max(0, window[0] - x0) // 2, max(0, window[0] + window[2] - x0) // 2
        patch.hidden[:, :left] = patch.hidden[:, right:] = True
    if moving.any():
        rows, cols = (np.minimum(np.arange(a, b, 2) // cell, n - 1) for a, b, n in ((y0, y1, moving.shape[0]), (x0, x1, moving.shape[1])))
        beside = np.abs(np.arange(x0, x1, 2) - x) > NEAR[0] * scale           # what is right at the button is judged elsewhere
        patch.hidden |= (moving[np.ix_(rows, cols)] & beside)[:patch.hidden.shape[0], :patch.hidden.shape[1]]


def _hidden(shot: Shot, x0: int, y0: int, x1: int, y1: int) -> np.ndarray:
    hidden = np.zeros((y1 - y0, x1 - x0), bool)
    for (rx, ry), mask in shot.hidden:
        mh, mw = mask.shape
        a0, b0, a1, b1 = max(x0, rx), max(y0, ry), min(x1, rx + mw), min(y1, ry + mh)
        if a0 < a1 and b0 < b1:
            hidden[b0 - y0:b1 - y0, a0 - x0:a1 - x0] |= mask[b0 - ry:b1 - ry, a0 - rx:a1 - rx]
    return hidden


@dataclass
class Row:
    """All of the line in which a button stands, from one side of its window to the other, in half size."""
    rect: Rect
    pixels: np.ndarray
    hidden: np.ndarray


def row_now(screen: Screen, own: Own, x: int, y: int, scale: float) -> Row:
    """As the program has drawn it, so that neither the closing card nor a notification that comes just now makes another
    row of it. As it is on the screen when that is not possible."""
    (sw, sh), dy = screen.size(), round(ROW * scale)
    window = screen.describe(screen.top_at(x, y, own.windows))
    left, up, w, h = window.rect if window else (0, 0, sw, sh)
    x0, x1, y0, y1 = max(0, left + 1) & ~1, min(sw, left + w) & ~1, max(0, up + 1, y - dy) & ~1, min(sh, up + h, y + dy) & ~1
    rect = (x0, y0, max(2, x1 - x0), max(2, y1 - y0))
    return place_now(screen, own, rect)


def window_then(picture: np.ndarray, rect: Rect, ours: Iterable[Rect]) -> Row:
    """A window in a picture of the whole screen. ours: what lies in it that is not the program's."""
    x0, y0, x1, y1 = max(0, rect[0] + 1) & ~1, max(0, rect[1] + 1) & ~1, min(picture.shape[1], rect[0] + rect[2]) & ~1, min(picture.shape[0], rect[1] + rect[3]) & ~1
    hidden = np.zeros((max(0, y1 - y0) // 2, max(0, x1 - x0) // 2), bool)
    for x, y, w, h in ours:
        hidden[max(0, y - y0) // 2:max(0, y + h - y0 + 1) // 2, max(0, x - x0) // 2:max(0, x + w - x0 + 1) // 2] = True
    return Row((x0, y0, x1 - x0, y1 - y0), _half(np.ascontiguousarray(picture[y0:y1, x0:x1])) if hidden.size else np.zeros((0, 0, 3), np.uint8), hidden)


def place_now(screen: Screen, own: Own, rect: Rect) -> Row:
    """rect: its corners have even numbers."""
    if (drawn := screen.programs(own, rect)) is None:
        return Row(rect, _half(screen.part(rect)), screen.hidden(own, rect))
    half = _half(drawn)
    return Row(rect, half, np.zeros(half.shape[:2], bool))


def windows_now(screen: Screen, own: Own, ids: Iterable[int]) -> list[Row]:
    """These windows from edge to edge, as far as they are on the screen. 0, the desktop, is all of it."""
    (sw, sh), out = screen.size(), []
    for id in dict.fromkeys(ids):
        w = screen.describe(id) if id else None
        if id and not w:
            continue
        x, y, wide, high = w.rect if w else (0, 0, sw, sh)
        x0, y0, x1, y1 = max(0, x) & ~1, max(0, y) & ~1, min(sw, x + wide) & ~1, min(sh, y + high) & ~1
        if x1 > x0 and y1 > y0:
            out.append(place_now(screen, own, (x0, y0, x1 - x0, y1 - y0)))
    return out


def unchanged(before: Row, now: Row, scale: float, pressed: Iterable[tuple[int, int]], moving: np.ndarray, cell: int) -> bool:
    """Is all of this place as it was? Much stricter than a look before a click: one digit less in "12 files selected" is another thing.
    pressed: places on the screen. The thing right there may be a little lighter or darker, because it knows of the mouse (Files does that), as long as
    it says the same. Another row that is marked now, or no longer, does not hang together with it.
    What moves all the time (see leave_out) says nothing. Whoever asks again and again meets a caret that blinks in the state in which it was."""
    by = now.pixels.astype(np.int16) - before.pixels
    different = (np.abs(by).max(axis=2) > SHADE) & ~before.hidden & ~now.hidden
    x, y = now.rect[:2]
    if moving.any():
        rows, cols = (np.minimum(np.arange(n) * 2 + at, 10 ** 6) // cell for n, at in zip(different.shape, (y, x)))
        different &= ~moving[np.ix_(np.minimum(rows, moving.shape[0] - 1), np.minimum(cols, moving.shape[1] - 1))]
    for px, py in pressed:
        if not different.any():
            break
        thing = _hangs_together(different, (px - x) // 2, (py - y) // 2, round(BESIDE * scale / 2))
        if thing.any():
            light, (rows, cols) = np.median(by[thing], axis=0), np.nonzero(thing)
            if np.abs(light).max() <= LIT:
                part = np.s_[rows.min():rows.max() + 1, cols.min():cols.max() + 1]          # also what its letters cut off
                different[part] &= ~((by[part] >= np.minimum(light, 0) - EVEN) & (by[part] <= np.maximum(light, 0) + EVEN)).all(axis=2)
    return _only_paler(before.pixels, now.pixels, different)


def _only_paler(before: np.ndarray, now: np.ndarray, spots: np.ndarray) -> bool:
    """Are these the same letters and icons on the same paper, only paler or darker? Finder wakes the buttons above the files as soon as one is marked, but
    not while its menu is open. A place where nothing was drawn before, or nothing is now, is never the same."""
    left = _wider(_wider(spots))
    for _ in range(PALE):
        if not left.any():
            return True
        rows, cols = np.nonzero(left)
        thing = _hangs_together(left, cols[0], rows[0], 1)
        left = left & ~thing
        rows, cols = np.nonzero(thing)
        part = np.s_[rows.min():rows.max() + 1, cols.min():cols.max() + 1]
        a, b, paper = before[part].astype(np.float32), now[part].astype(np.float32), ~thing[part] | ~_wider(spots)[part]
        if not paper.any():
            return False
        sheet = np.median(a[paper], axis=0), np.median(b[paper], axis=0)
        ink, inked = a - sheet[0], b - sheet[1]
        drawn = np.abs(ink).max(axis=2) > SHADE
        if np.abs(sheet[0] - sheet[1]).max() > SHADE or not drawn.any():
            return False
        darker = float((inked[drawn] * ink[drawn]).sum() / (ink[drawn] ** 2).sum())
        if darker < 0.2 or 0.8 < darker < 1.25 or np.abs(inked - darker * ink).max() > 0.15 * np.abs(inked).max():
            return False                                # hardly paler, and yet it differs: a 3 that has become an 8
    return False                                        # so many things at once: that is another page


def _wider(spots: np.ndarray) -> np.ndarray:
    out = spots.copy()
    out[1:] |= spots[:-1]
    out[:-1] |= spots[1:]
    across = out.copy()
    out[:, 1:] |= across[:, :-1]
    out[:, :-1] |= across[:, 1:]
    return out


def _hangs_together(spots: np.ndarray, x: int, y: int, reach: int) -> np.ndarray:
    """Those of the spots that one can reach from this point without leaving them."""
    out = np.zeros_like(spots)
    near = np.s_[max(0, y - reach):max(0, y + reach), max(0, x - reach):max(0, x + reach)]
    out[near] = spots[near]
    rows, cols = np.nonzero(spots)
    if not out.any():
        return out
    part = np.s_[rows.min():rows.max() + 1, cols.min():cols.max() + 1]
    all_, some = spots[part], out[part]                                         # what is written in here is written in `out`
    while True:
        wider = some.copy()
        wider[1:] |= some[:-1]
        wider[:-1] |= some[1:]
        wider[:, 1:] |= some[:, :-1]
        wider[:, :-1] |= some[:, 1:]
        wider &= all_
        if (wider == some).all():
            return out
        some[:] = wider


def row_then(shot: Shot, rect: Rect) -> Row:
    x, y, w, h = (v // 2 for v in rect)
    return Row(rect, shot.half[y:y + h, x:x + w, :3], _hidden(shot, x, y, x + w, y + h))


def new_in_row(now: Row, before: list[Row], scale: float) -> float:
    """How much of the row, in css px of its width, looks like none of the pictures from before."""
    new = ~now.hidden
    for b in before:
        if b.rect == now.rect and b.pixels.shape == now.pixels.shape:
            new &= (np.abs(now.pixels.astype(np.int16) - b.pixels).max(axis=2) > COLOUR) & ~b.hidden
    return int(new.any(axis=0).sum()) * 2 / scale


def differs(before: Patch, after: Patch, scale: float, restless: bool = False, line: bool = True) -> bool:
    """restless: on this page something moves all the time, so only great changes count.
    line: compare the line as well. Not when a click of ours in this line has just changed it: 3 pieces, 2 pieces."""
    if before.pixels.shape != after.pixels.shape:
        return True
    k = scale / 2                       # css px to pixels in half size
    a, b, seen = _cut(before, after, NEAR, k)
    if seen.mean() < 0.2:
        return False                    # our own drawings cover it, and there is nothing to go by
    d = _Difference(a, b, seen)
    if not d.alike and (np.abs(a.astype(np.int16) - b).max(axis=2) > COLOUR)[seen].mean() > 0.34:
        return not _only_moved(before, after, k)
    if restless:
        return False
    if d.much > FEW * k * k and d.share > 0.5:
        return not _only_moved(before, after, k)
    return line and any(_another_line(before, after, reach, k) for reach in LINES)      # in a list also where the row is empty


def covered(before: Patch, after: Patch, scale: float) -> bool:
    """The last look, when the mouse is on the place already: has something come in front of it, such as a dialog? What is
    different right there proves nothing now. A button lights up below the mouse, a picture grows, buttons appear on it. But a
    dialog changes the line far from there as well: other words, or the same ones in the shade."""
    if before.pixels.shape != after.pixels.shape:
        return True
    k = scale / 2
    a, b, seen = _cut(before, after, NEAR, k)
    if seen.mean() < 0.2 or _Difference(a, b, seen).alike:
        return False
    a, b, seen = _cut(before, after, (WHOLE, LINES[0][1]), k)
    x, step, was, other = min(before.at[0], round(WHOLE * k)), round(PIECE * k), 0, 0
    for left in range(0, seen.shape[1], step):
        piece = np.s_[:, left:left + step]
        if abs(left + step / 2 - x) > FAR * k and seen[piece].mean() > 0.6 and (d := _Difference(a[piece], b[piece], seen[piece])).before >= SOMETHING * k * k:
            was, other = was + d.before, other + d.before * d.other_words
    return other > 0.5 * was


def _another_line(before: Patch, after: Patch, reach: tuple[int, int], k: float) -> bool:
    """Are there other words now in place of those that were in this line? It is judged piece by piece: a part of it may
    lie outside of the page, in another light. Where a list of suggestions has only closed there are no words now."""
    a, b, seen = _cut(before, after, reach, k)
    was = other = 0
    for x in range(0, seen.shape[1], step := round(PIECE * k)):
        piece = np.s_[:, x:x + step]
        if seen[piece].mean() < 0.6:
            continue
        d = _Difference(a[piece], b[piece], seen[piece])
        if d.before >= SOMETHING * k * k:
            was += d.before
            other += d.before if d.other_words else 0
    return was > MANY * k * k and other > 0.65 * was


def column(screen: Screen, shot: Shot, x: int, y: int, scale: float, window: Rect | None) -> tuple[np.ndarray, np.ndarray, int]:
    """The window from top to bottom, as wide as a patch, in the picture and now; and in which line of it the point is."""
    x0, _, x1, _ = _rect(screen, x, y, scale)
    h = screen.size()[1]
    up, down = (max(0, window[1]) & ~1, min(h, window[1] + window[3]) & ~1) if window else (0, h & ~1)
    return shot.half[up // 2:down // 2, x0 // 2:x1 // 2, :3], _half(screen.part((x0, up, x1 - x0, down - up))), (y - up) // 2


def moved_on(before: Patch, after: Patch, whole: Callable[[], tuple[np.ndarray, np.ndarray, int]], scale: float, worked: bool = False) -> bool:
    """Has the list moved on, so that another row stands in the line of the point? The name of a row may stand far away from
    its buttons, and most of its words may be the same in every row. On the other hand a few other words make no other row: a
    price changes, or what we have just chosen for this row has come. So another row it is when the one that was here has
    gone to a place further up or down, or when the one that is here has come from there.
    whole: see column(). It is asked only when something is different.
    worked: we have done something in this window ourselves since the picture. Then both have to be true: where we have just
    filled in a row, the next empty one looks as this one did."""
    if before.pixels.shape != after.pixels.shape:
        return True
    k, (x, y) = scale / 2, before.at
    high, near, hair = round(LINES[0][1] * k), round(NEAR[0] * k), round(NUDGE[1] * k)
    line = np.s_[max(0, y - high):y + high]
    seen = ~(before.hidden | after.hidden)[line].any(axis=0)
    was, is_ = _strokes(before.pixels), _strokes(after.pixels)
    for lines in (was, is_):
        seen &= (lines[line] > 0).mean(axis=0) < 0.9                            # no letter is as high as the line: the border of a box, or of a light
    beside, enough = seen.copy(), MANY * k * k / 2
    beside[max(0, x - near):x + near] = False                                   # right at the point the button may look different below the mouse
    if (was[line][:, beside] > 0).sum() >= enough:
        seen = beside
    was, is_ = was[:, seen], is_[:, seen]
    if was.shape[0] < 2 * high or (was[line] > 0).sum() < enough:
        return False                                                            # there is nothing by which one could know the row
    here = float(_along(was[line], is_)[max(0, y - high - hair):y - high + hair + 1].max())
    if here > SAME_ROW:
        return False
    picture, screen, at = whole()
    picture, screen = _strokes(picture)[:, seen], _strokes(screen)[:, seen]

    def is_elsewhere(row: np.ndarray, place: np.ndarray, there: np.ndarray, earlier: np.ndarray) -> bool:
        if not row.any() or (np.minimum(row, place) * row).sum() > (1 - GONE) * (row * row).sum():
            return False                                                        # all of it is here still, and only something new has come beside it
        alike = _along(row, there)
        alike[max(0, at - high - round(ELSEWHERE[0] * k)):max(0, at - high + round(ELSEWHERE[0] * k))] = 0
        # What stood there before as well is only another row that looks the same.
        return any(_along(row, earlier[i:i + len(row)])[0] < alike[i] - GONE for i in np.flatnonzero(alike > max(ELSEWHERE[1], (1 + here) / 2)))
    has_gone = is_elsewhere(was[line], is_[line], screen, picture)
    if worked and not has_gone or has_gone and not worked:
        return has_gone
    return is_elsewhere(is_[line], was[line], picture, screen)                  # it has come from there


def _strokes(pixels: np.ndarray) -> np.ndarray:
    """The strokes of letters and the borders of things, in whatever light: how much each pixel differs from the one beside it."""
    light = np.asarray(Image.fromarray(pixels).convert("L")).astype(np.int16)    # which colour weighs more does not matter here
    out = np.zeros(light.shape, np.float32)
    out[:, 1:] = np.minimum(np.abs(light[:, 1:] - light[:, :-1]), STROKE[1])
    out[out < STROKE[0]] = 0
    return out


def _along(line: np.ndarray, tall: np.ndarray) -> np.ndarray:
    """How alike the line is to each line of the tall one, 1 at most."""
    n, rows = line.shape[0], tall.shape[0] - line.shape[0] + 1
    products, at = line @ tall.T, np.arange(max(0, rows))
    power = np.convolve((tall * tall).sum(axis=1), np.ones(n, np.float32), "valid")[:len(at)]
    return sum(products[r, at + r] for r in range(n)) / np.sqrt(np.maximum(1.0, (line * line).sum() * power))


def has_something(patch: Patch, scale: float) -> bool:
    """Is there anything to press at this place, or is it empty?"""
    a, _, seen = _cut(patch, patch, NEAR, scale / 2)
    return _Difference(a, a, seen).before >= SOMETHING * (scale / 2) ** 2


def where_now(screen: Screen, own: Own, shot: Shot, x: int, y: int, scale: float) -> tuple[int, int] | None:
    """Where on the screen is the thing now that was at this point in the picture? For what moves all the time, as in a game.
    None when nothing near there looks like it."""
    w, h = screen.size()
    nx, ny, far = (round(v * scale) for v in (*NEAR, FLIGHT))
    left, up = max(0, x - nx) & ~1, max(0, y - ny) & ~1                         # the corner of the thing, and of where it may be
    x0, y0, x1, y1 = max(0, left - far) & ~1, max(0, up - far) & ~1, min(w, x + nx + far) & ~1, min(h, y + ny + far) & ~1
    rect = (x0, y0, x1 - x0, y1 - y0)
    if (pixels := screen.programs(own, rect)) is None:                          # without our own arrow
        pixels = screen.part(rect)
    around = _soft(_half(pixels))
    thing = _soft(shot.half[up // 2:min(h, y + ny) // 2, left // 2:min(w, x + nx) // 2, :3])
    if thing.std() < 4:
        return None                                                             # there is nothing by which one could know it
    rough = _likeness(_smaller(around), _smaller(thing))                        # in a quarter of the size, which is quick
    rows, cols = np.indices(rough.shape, np.float32)
    rough -= 0.1 * np.hypot(4 * cols + x0 - left, 4 * rows + y0 - up) / far     # of two that look the same the nearer one
    for _ in range(3):
        row, col = np.unravel_index(np.argmax(rough), rough.shape)
        if rough[row, col] < FOUND / 2:
            break
        r0, c0 = max(0, 2 * int(row) - 3), max(0, 2 * int(col) - 3)
        fine = _likeness(around[r0:r0 + thing.shape[0] + 6, c0:c0 + thing.shape[1] + 6], thing)
        r, c = np.unravel_index(np.argmax(fine), fine.shape)
        if fine[r, c] >= FOUND:
            return x + x0 + 2 * (c0 + int(c)) - left, y + y0 + 2 * (r0 + int(r)) - up
        rough[max(0, row - 3):row + 4, max(0, col - 3):col + 4] = -1
    return None


def _soft(pixels: np.ndarray) -> np.ndarray:
    """Its brightness, a little out of focus: a letter that has moved by half a pixel is drawn differently."""
    a = pixels.astype(np.float32) @ LEVELS
    return (a[:-1, :-1] + a[1:, :-1] + a[:-1, 1:] + a[1:, 1:]) / 4


def _smaller(a: np.ndarray) -> np.ndarray:
    h, w = a.shape[0] & ~1, a.shape[1] & ~1
    return a[:h, :w].reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))


def _likeness(picture: np.ndarray, thing: np.ndarray) -> np.ndarray:
    """For every place in the picture that has room for it: how much it looks like the thing there, in whatever light (the
    correlation, 1 at most)."""
    (h, w), (rows, cols) = thing.shape, picture.shape
    t, p = thing - thing.mean(), picture - picture.mean()
    products = np.fft.irfft2(np.fft.rfft2(p) * np.conj(np.fft.rfft2(t, p.shape)), p.shape)[:rows - h + 1, :cols - w + 1]

    def sums(a: np.ndarray) -> np.ndarray:
        c = np.pad(a.astype(np.float64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        return c[h:, w:] - c[:-h, w:] - c[h:, :-w] + c[:-h, :-w]
    spread = np.sqrt(np.maximum(sums(p * p) - sums(p) ** 2 / t.size, 0))
    return np.where(spread > 2 * np.sqrt(t.size), products / np.maximum(spread * np.sqrt((t * t).sum()), 1e-6), 0)


class _Difference:
    """Two pictures of a place, compared after the light has been evened out."""

    def __init__(self, a: np.ndarray, b: np.ndarray, seen: np.ndarray):
        x, y = (a.astype(np.float32) @ LEVELS)[seen], (b.astype(np.float32) @ LEVELS)[seen]
        mx, my, sx, sy = x.mean(), y.mean(), x.std(), y.std()
        together = ((x - mx) * (y - my)).mean()
        # In the shade of a dialog that has come since then it is not the same: that one has to be dealt with first.
        # A marked row may turn dark letters into light ones, with a little less contrast.
        self.alike = bool(sx >= 2 and sy >= (0.8 if together > 0 else 0.5) * sx and abs(together) > ALIKE * sx * sy)
        if self.alike:
            x = together / (sx * sx) * (x - mx) + my
        different, was, is_ = np.abs(x - y) > INK, np.abs(x - np.median(x)) > INK, np.abs(y - np.median(y)) > INK
        self.much, self.before, self.after = int(different.sum()), int(was.sum()), int(is_.sum())       # pixels
        self.share = self.much / max(1, int((was | is_).sum()))                 # of everything that can be made out there
        self.other_words = not self.alike and self.share > 0.5 and self.after > 0.4 * self.before


def _cut(before: Patch, after: Patch, reach: tuple[int, int], k: float, dx: int = 0, dy: int = 0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The same part of both, or of the second one a little further on. The third says which pixels can be seen in both."""
    h, w = before.hidden.shape
    (x, y), rx, ry = before.at, round(reach[0] * k), round(reach[1] * k)
    x0, x1, y0, y1 = max(0, x - rx, -dx), min(w, x + rx, w - dx), max(0, y - ry, -dy), min(h, y + ry, h - dy)
    here, there = np.s_[y0:y1, x0:x1], np.s_[y0 + dy:y1 + dy, x0 + dx:x1 + dx]
    return before.pixels[here], after.pixels[there], ~(before.hidden[here] | after.hidden[there])


def _only_moved(before: Patch, after: Patch, k: float) -> bool:
    """Is it the same button, a few pixels further on?"""
    nx, ny = round(NUDGE[0] * k), round(NUDGE[1] * k)
    for dy, dx in sorted(((dy, dx) for dy in range(-ny, ny + 1) for dx in range(-nx, nx + 1) if dx or dy), key=lambda s: s[0] ** 2 + s[1] ** 2):
        a, b, seen = _cut(before, after, NEAR, k, dx, dy)
        if seen.mean() >= 0.2:
            d = _Difference(a, b, seen)                         # letters that have moved by half a pixel are drawn differently
            if d.before >= SOMETHING * k * k and d.alike:
                return True
    return False
