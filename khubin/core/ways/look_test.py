"""Can this AI work for us? One question when a service is connected tells: does it write our lines, does it find small buttons, and in which
numbers does it point?

The picture is drawn here and shows nothing of the person's: twelve buttons of the usual size at places chosen by lot, so nothing can be guessed or
remembered. Twelve, not five: a good model that misses one button in twenty would fail "five of five" every fourth time, but gets "ten of twelve" 98
times in 100; one that misses every second button gets it twice in 100. It is a first look and no measurement.
"""
from __future__ import annotations

import asyncio
import io
import random
import re
import time
from dataclasses import dataclass
from typing import AsyncIterator, Callable, Sequence

from ..actions import Action, BadLine, LineReader, parse_line
from ..brain import Both

SIZE = (1456, 819)
BUTTON = (112, 26)
NAMES = ("Alpha Bravo Charlie Delta Foxtrot Golf Hotel India Juliett Kilo Lima Mike November Oscar Papa Quebec Romeo Sierra Tango "
         "Uniform Victor Whiskey Yankee Zulu").split()
COLUMNS, ROWS = 4, 3
ASKED = COLUMNS * ROWS
ENOUGH = 10
PATIENCE = 60.0                     # seconds for the whole answer
THOUGHTS = ("</think>", "</thinking>", "</thought>", "[/THINK]")
REQUEST = "REQUEST (typed): click {names}, in this order. Nothing on this screen changes, so write all the clicks at once and then done."

Point = tuple[float, float]


@dataclass
class Verdict:
    hits: int                       # of twelve
    first_line: float | None        # seconds until the first complete line
    says: Both = ("", "")           # why not, for the person
    other_way: bool = False         # it would have hit them if its numbers had been taken for the other kind: pixels, or 0 to 1000

    @property
    def good(self) -> bool:
        return self.hits >= ENOUGH and self.says == ("", "")


def draw(seed: int | None = None) -> tuple[bytes, dict[str, tuple[int, int]]]:
    """A plain window with twelve buttons -> (JPEG, the middle of each button, in the order in which they are asked for)."""
    from PIL import Image, ImageDraw, ImageFont         # only needed here, and it takes a while to load

    r, (w, h) = random.Random(seed), SIZE
    im = Image.new("RGB", SIZE, "#dfe3e8")
    d, font = ImageDraw.Draw(im), ImageFont.load_default(15)
    d.rectangle((40, 40, w - 40, h - 40), fill="#ffffff", outline="#9aa4b0")
    d.text((60, 54), "Settings", fill="#20262d", font=font)
    cw, ch, spots = (w - 120) / COLUMNS, (h - 150) / ROWS, {}
    for i, name in enumerate(r.sample(NAMES, ASKED)):
        x = round(60 + cw * (i % COLUMNS + .5) + r.uniform(-.5, .5) * (cw - BUTTON[0] - 16))
        y = round(90 + ch * (i // COLUMNS + .5) + r.uniform(-.5, .5) * (ch - BUTTON[1] - 16))
        spots[name] = (x, y)
        box = (x - BUTTON[0] // 2, y - BUTTON[1] // 2, x + BUTTON[0] // 2, y + BUTTON[1] // 2)
        d.rounded_rectangle(box, 5, fill="#eef1f5", outline="#7c8794")
        d.text((x, y), name, fill="#20262d", font=font, anchor="mm")
    out = io.BytesIO()
    im.save(out, "JPEG", quality=80)
    order = list(spots.items())
    r.shuffle(order)
    return out.getvalue(), dict(order)


def inside(p: Point, q: tuple[int, int]) -> bool:
    return abs(p[0] - q[0]) <= BUTTON[0] / 2 and abs(p[1] - q[1]) <= BUTTON[1] / 2


def _hits(points: Sequence[tuple[Point, tuple[int, int]]], across: float = 1, down: float = 1) -> int:
    return len({q for (x, y), q in points if inside((x * across, y * down), q)})


async def check(ask: Callable[[str, Sequence[bytes]], AsyncIterator[str]], seed: int | None = None, patience: float = PATIENCE) -> Verdict:
    """`ask` is Brain.ask of the candidate, started with our usual instructions. Errors of the service (no credit, wrong key) are raised as they
    are."""
    jpeg, spots = draw(seed)
    names, order = {n.lower(): q for n, q in spots.items()}, list(spots.values())
    reader, points, first, begin = LineReader(), [], None, time.monotonic()
    leaks = late = False

    def take(text: str) -> None:
        nonlocal first, leaks
        leaks = leaks or any(t in text for t in THOUGHTS)
        try:
            a = parse_line(text)
        except BadLine:
            a = None
        if a is None:
            return
        first = first if first is not None else time.monotonic() - begin
        if a.verb == "click" and len(points) < 3 * ASKED:
            # By its name; a model that clicks in the order of reading finds its buttons all the same.
            if q := names.get(a.label.strip().lower()) or (order[len(points)] if len(points) < ASKED else None):
                points.append((_exact(text, a), q))

    answer = ask(REQUEST.format(names=", ".join(spots)), [jpeg])
    try:
        async with asyncio.timeout(patience):
            async for piece in answer:
                for text in reader.feed(piece):
                    take(text)
        for text in reader.finish():
            take(text)
    except TimeoutError:
        late = True
    finally:
        await answer.aclose()                           # type: ignore[attr-defined]

    n = _hits(points)
    if leaks:                                           # its next thought may look like a step, and we would take it
        return Verdict(n, first, ("โมเดลนี้เขียนความคิดปนมากับคำตอบ", "This model mixes its thoughts into the answer"))
    if late:
        return Verdict(n, first, ("โมเดลนี้ช้าเกินไป", "This model is too slow"))
    if not points:
        return Verdict(0, first, ("โมเดลนี้ไม่ตอบในรูปแบบที่คู่บินใช้ได้", "This model does not answer in the form that Khubin needs"))
    if n >= ENOUGH:
        return Verdict(n, first)
    w, h = SIZE
    other = max(_hits(points, w / 1000, h / 1000), _hits(points, 1000 / w, 1000 / h)) >= ENOUGH
    return Verdict(n, first, (f"โมเดลนี้กดปุ่มเล็กถูก {n} จาก {ASKED} ปุ่ม ยังไม่แม่นพอ", f"This model hit {n} of {ASKED} small buttons. That is not enough"), other)


def _exact(text: str, a: Action) -> Point:
    """parse_line rounds, and a model that counts from 0 to 1 would seem to click at 1 0."""
    nums = re.findall(r"-?\d*\.?\d+", text.split('"', 1)[0])
    return (float(nums[0]), float(nums[1])) if len(nums) >= 2 else (a.x or 0, a.y or 0)
