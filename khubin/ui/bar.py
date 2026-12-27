"""The bar: where it sits, how it glides and makes room, and which parts of its window take the mouse."""
from __future__ import annotations

import math
from typing import Callable

from .page import Page
from .system import Kit, Rect, System, Timer

FRAME = 16                                  # ms between two looks at the mouse while something follows it
SETTLED = 400                               # ms after which a system has made up its mind about a screen that has changed


def when_screen_changes(kit: Kit, fit: Callable[[], None]) -> None:
    """Call `fit` when the resolution, the scale or the monitors have changed: at once, and again a little later. GNOME, macOS and Windows
    work out the free part of the new screen only after that, and nobody tells us when they have."""
    def changed() -> None:
        fit()
        kit.after(SETTLED, fit)

    kit.on_change(changed)


def _overlap(a: Rect, b: Rect) -> int:
    return max(0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x)) * max(0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))


def rounded(x: int, y: int, w: int, h: int, radius: int) -> list[Rect]:
    """A rectangle with round corners as a few plain ones, because that is all an input shape can hold."""
    r = max(0, min(radius, w // 2, h // 2))
    out: list[Rect] = []
    start, inset = 0, None                  # rows of the top corner that are equally wide go together
    for row in range(r + 1):
        cut = 0 if row == r else r - round(math.sqrt(r * r - (r - row - 0.5) ** 2))
        if inset is None:
            inset = cut
        elif cut != inset:
            out.append(Rect(x + inset, y + start, w - 2 * inset, row - start))
            out.append(Rect(x + inset, y + h - row, w - 2 * inset, row - start))
            start, inset = row, cut
    out.append(Rect(x + inset, y + start, w - 2 * inset, h - 2 * start))
    return [q for q in out if q.w > 0 and q.h > 0]


class Bar:
    """A window of one fixed size, mostly empty. Only the parts that show something take the mouse."""

    WIDTH, HEIGHT = 584, 660
    EDGE = 12                               # between the capsule and the side of the screen, at the left and right end
    SLOTS = {"left": 0.0, "center": 0.5, "right": 1.0}
    ROOM = (460, 222)                       # what the capsule and the sentence below it may cover, from the top of the window on
    CARD = 400                              # its height when a question is open
    GLIDE = 11                              # pictures that the bar takes to its other place
    BACK_AFTER = 3000                       # ms after the last drawing has gone; in a lesson the next one often comes soon

    def __init__(self, kit: Kit, system: System, receive: Callable[[str, dict], None], lost: Callable[[], None], on_place: Callable[[str], None],
                 on_keyboard: Callable[[bool], None] = lambda on: None):
        """on_place: the person has moved it to this place. on_keyboard: it has the keyboard now, or no longer."""
        self._kit, self._on_place, self._on_keyboard = kit, on_place, on_keyboard
        self.at = 0.5                       # where along the top: 0 is the left end, 1 the right end
        self.slot = "center"                # the place it remembers
        self.corner = (0, 0)                # where its window is
        self.rects: list[dict] = []         # the parts of the window that take the mouse
        self._home: float | None = None     # where it belongs while it makes room for a drawing
        self._gliding: Timer | None = None
        self._returning: Timer | None = None
        self.page = Page(kit, system.View, "bar", receive, lost, exact=True)
        self.host = system.BarHost(kit, self.page.view, (self.WIDTH, self.HEIGHT), self._on_focus)
        when_screen_changes(kit, self.fit)
        self.take_input([])
        self.place()

    # ---- showing

    def show(self) -> None:
        if not self.host.visible():
            self.place()
            self.host.show()

    def fit(self) -> None:
        """The screen has changed, or it is another one."""
        self.place()
        self.take_input(self.rects)         # with the new scale

    def take_input(self, rects: list[dict]) -> None:
        self.rects = rects
        self.host.take_input(rects)

    def covered(self) -> list[dict]:
        """The parts of the screen that it covers now."""
        x, y = self.corner
        return [{**r, "x": r["x"] + x, "y": r["y"] + y} for r in self.rects]

    def _on_focus(self, on: bool, back: bool) -> None:
        """back: the keyboard is gone only for a moment."""
        self.page.send("focused", on=on, back=back)
        self._on_keyboard(on)

    # ---- where it sits

    def put(self, slot: str) -> None:
        """Go to one of the three places. A bar that was dragged a little beside its place stays where it is."""
        if slot != self.slot and slot in self.SLOTS:
            self._stay()
            self.slot, self.at = slot, self.SLOTS[slot]
            self.place()

    def _ends(self) -> tuple[float, float, float, int]:
        """Where our window has to be for a capsule at the left end, in the middle and at the right end, and its top.
        It never leaves the free part of the screen, because GNOME would push it back. The middle is the middle of the
        screen, below the clock."""
        whole, free = self._kit.area()
        return free.x, whole.x + (whole.w - self.WIDTH) / 2, free.x + free.w - self.WIDTH, free.y

    def place(self) -> None:
        """Just below the panel. The page moves the capsule inside the window by the same share, so that a capsule at
        the left end grows to the right only, and one in the middle to both sides."""
        self.corner = self._corner(self.at)
        self.host.move(*self.corner)
        self.page.send("anchor", at=self.at)

    def _corner(self, at: float) -> tuple[int, int]:
        """Where the window is when the bar is there."""
        left, middle, right, top = self._ends()
        return round(left + (middle - left) * at * 2 if at < 0.5 else middle + (right - middle) * (at * 2 - 1)), top

    # ---- making room for a drawing

    def room(self, at: float, card: bool = False) -> Rect:
        """What the bar and whatever opens below it may cover when it is there."""
        (x, y), (w, h) = self._corner(at), self.ROOM
        return Rect(round(x + self.EDGE + at * (self.WIDTH - 2 * self.EDGE - w)), y, w, self.CARD if card else h)

    def make_room(self, spots: list[Rect], card: bool = False) -> Rect:
        """These places are pointed at, so the person has to see them, and may have to click there. Go to that end of the screen
        where we hide the least of them. Returns what we may cover there."""
        def hidden(at: float) -> float:
            r = self.room(at, card)
            return sum(_overlap(r, q) / max(1, q.w * q.h) for q in spots)
        home = self.at if self._home is None else self._home
        best = min((home, *sorted(self.SLOTS.values(), key=lambda at: abs(at - home))), key=lambda at: round(hidden(at), 1))
        if self._returning:
            self._returning.cancel()
            self._returning = None
        if best != self.at:
            self._home = home if best != home else None
            self._glide(best)
        return self.room(best, card)

    def come_back(self) -> None:
        """Nothing is drawn any more."""
        if self._home is not None and not self._returning:
            self._returning = self._kit.after(self.BACK_AFTER, self._go_home)

    def _go_home(self) -> None:
        self._returning, home, self._home = None, self._home, None
        self._glide(home)

    def _glide(self, to: float) -> None:
        if self._gliding:
            self._gliding.cancel()
            self._gliding = None
        start, steps = self.at, iter(range(1, self.GLIDE + 1))
        if not self.host.visible() or not self._kit.animates():
            steps = iter([self.GLIDE])

        def step() -> bool:
            if self._kit.pointer().pressed:     # never away from under a hand: the page would take that for dragging, and not for a click
                return True
            p = next(steps, self.GLIDE) / self.GLIDE
            self.at = to if p == 1 else start + (to - start) * p * p * (3 - 2 * p)
            self.place()
            if p == 1:
                self._gliding = None
            return p < 1
        if step():
            self._gliding = self._kit.every(FRAME, step)

    def _stay(self) -> None:
        """They have moved it themselves."""
        for timer in (self._gliding, self._returning):
            if timer:
                timer.cancel()
        self._gliding = self._returning = None
        self._home = None

    def drag(self, grip: float, width: float) -> None:
        """Follow the mouse along the top until the button is let go; then remember the nearest place."""
        self._stay()
        spare = self.WIDTH - 2 * self.EDGE - width
        # where the left side of the capsule is on the screen at the three places
        left, middle, right = (x + self.EDGE + share * spare for x, share in zip(self._ends(), self.SLOTS.values()))

        def follow() -> bool:
            p = self._kit.pointer()
            x = min(right, max(left, p.x - grip))
            self.at = (x - left) / (middle - left) / 2 if x < middle else 0.5 + (x - middle) / (right - middle) / 2
            if not p.pressed:
                self.slot, there = min(self.SLOTS.items(), key=lambda s: abs(s[1] - self.at))
                if abs(there - self.at) < 0.05:
                    self.at = there         # close enough: sit exactly in the place
                self._on_place(self.slot)
            self.place()
            return p.pressed

        self._kit.every(FRAME, follow)
