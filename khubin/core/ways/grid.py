"""For models that point on a grid of 0 to 1000 over the picture, whatever size that has: Gemini, Qwen3 and later, and what was made of them.

They are told to do that, and here their numbers become pixels of the picture again while the line is still being written; what we tell them
about places goes the other way. Nobody else ever sees the grid.
"""
from __future__ import annotations

import re
from contextlib import aclosing
from typing import AsyncIterator, Callable, Sequence

from ..actions import VERBS, is_action
from ..prompt import WANTS

# How many numbers follow a word of the action language: at least two, at most these. They always come in pairs, across and down.
PLACES = {w: 2 for w in ("click", "double", "double_click", "doubleclick", "triple", "right", "right_click", "rightclick", "middle", "move", "hover",
                         "scroll", "text")} | {w: 4 for w in ("drag", "zoom", "guide", "circle", "box", "arrow")}
_WORD = re.compile(r"[\s`]*(?:[-*]\s+)?(?:\d+[.)]\s+)?[!\s]*([a-z_]+)\b:?")
_MAYBE_WORD = re.compile(r"[\s`]*(?:[-*]?\s*)?(?:\d+[.)]?\s*)?[!\s]*[a-z_]*:?")
# What may follow it: x=512 or "x": 512, a plain number, words in quotes, signs around numbers, other words. A quote alone is one that is still open.
_TOKEN = re.compile(r"""["']?(?P<name>[xywh]\d?|r[xy])["']?\s*[=:]\s*(?P<named>-?\d+(?:\.\d+)?)(?![\w%])
    | (?P<number>-?\d+(?:\.\d+)?)(?![\w%]) | (?P<quoted>"(?:[^"\\]|\\.)*") | (?P<sign>[(\[<{,;)\]>}]|\s+) | (?P<open>") | (?P<word>[^\s"(\[<{,;)\]>}]+)""", re.X)
_IN_TEXT = re.compile(r"\b(" + "|".join(sorted(PLACES, key=len, reverse=True)) + r")\s+(-?\d{1,4})\s+(-?\d{1,4})(?:\s+(\d{1,4})(?:\s+(\d{1,4}))?)?(?![\d%])")
_PATH = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|-?\d*\.?\d+(?:[eE][-+]?\d+)?")


class Grid:
    """Between pixels of a picture and the 0 to 1000 of the model. One step is 1.5 px on a picture 1456 px wide: far less than a button."""

    def __init__(self, size: tuple[int, int]):
        self.size = size

    def _to(self, n: float, across: bool) -> int:
        return max(0, min(1000, round(n * 1000 / self.size[not across])))

    def _back(self, n: float, across: bool) -> int:
        """The right lower corner, 1000 of 1000, is one pixel too far and is taken back. What lies further out stays outside, and the driver
        refuses it: pushed to the edge, 1400 20 would press the button that closes the window."""
        px = round(n * self.size[not across] / 1000)
        return px - 1 if px == self.size[not across] else px

    def pairs(self, nums: Sequence[float], back: bool) -> list[int]:
        f = self._back if back else self._to
        return [f(n, i % 2 == 0) for i, n in enumerate(nums)]

    def path(self, d: str) -> str:
        """What it has written -> pixels, for an SVG path, in which some letters are followed by something else than pairs."""
        out: list[str] = []
        letter, i = "M", 0
        for t in _PATH.findall(d):
            if t.isalpha():
                letter, i = t, 0
                out.append(t)
                continue
            big, across = letter.upper(), i % 2 == 0
            if big in "HV":
                across = big == "H"
            elif big == "A":                            # rx ry turn large sweep x y
                k = i % 7
                if k in (2, 3, 4):
                    out.append(t)
                    i += 1
                    continue
                across = k in (0, 5)
            n = float(t)
            out.append(str(round(n * self.size[not across] / 1000)))
            i += 1
        return " ".join(out)

    # ---- what we write

    def _say(self, nums: Sequence[float]) -> str:
        return " ".join(map(str, self.pairs(nums, back=False)))

    def lines(self, text: str) -> str:
        """Action lines in the words of others: what was carried out, what was not. Nothing in quotes is touched, and a quote ends
        with its line at the latest: the instructions have a lonely one."""
        return "\n".join(map(self._line, text.split("\n")))

    def _line(self, text: str) -> str:
        def one(m: re.Match) -> str:
            nums = [float(n) for n in m.groups()[1:1 + PLACES[m[1]]] if n is not None]
            rest = [n for n in m.groups()[1 + PLACES[m[1]]:] if n is not None]
            return " ".join([m[1], self._say(nums), *rest])

        parts = re.split(r'("(?:[^"\\]|\\.)*")', text)
        return "".join(p if i % 2 else _IN_TEXT.sub(one, p) for i, p in enumerate(parts))

    def message(self, text: str) -> str:
        """The text that goes with a picture (prompt.turn_text and full_text), with every place in it on the grid. What the
        person said and what stands in titles and names stays as it is."""
        out, part = [], ""
        for line in text.split("\n"):
            if line.startswith("CONTROLS in front"):
                part = "controls"
            elif line.startswith("DONE SO FAR"):
                part = "done"
            elif re.match(r"(REQUEST|SCREEN|RESULT|EARLIER)\b", line):
                part = ""
            if line.startswith("SCREEN:"):
                line = re.sub(r"Mouse at (-?\d+) (-?\d+)\.$", lambda m: f"Mouse at {self._say([int(m[1]), int(m[2])])}.", line)
            elif line.startswith("RESULT:"):
                line = " Not done: ".join(self.lines(p) for p in line.split(" Not done: "))
            elif line.startswith("The person clicked"):
                line = re.sub(r"at (\d+) (\d+)\.$", lambda m: f"at {self._say([int(m[1]), int(m[2])])}.", line)
            elif part == "done" or line.startswith(("Already carried out", "Done since then")):
                line = self.lines(line)
            elif part == "controls" and (m := re.fullmatch(r"(.*\S) (-?\d+) (-?\d+)", line)):
                line = f"{m[1]} {self._say([int(m[2]), int(m[3])])}"
            out.append(line)
        return "\n".join(out)

    def system(self, text: str) -> str:
        """The standing instructions for an AI that points on the grid."""
        text, mark, theirs = text.partition(WANTS)          # their own words stay as they are: "PO box 12 345"
        text, explained = re.subn(r"\(x y are pixels of the newest picture, from the top left\)", "(" + SHORT + ")", text)
        text = self.lines(re.sub(r"(a picture of the screen) \(\d+x\d+\)", r"\1", text))
        return text + mark + theirs + (RULES if explained else "\n" + SHORT + "." + RULES)


SHORT = "x and y go from 0 to 1000 over the newest picture: x first, 0 at its left edge and 1000 at its right edge, then y, 0 at its top and 1000 at its bottom"
RULES = """
PLACES
All numbers for places and sizes, yours and those in the messages, are on this grid of 0 to 1000, never pixels: the middle of the screen is \
500 500, the top right corner 1000 0. Always x before y, also for widths before heights. Point at the middle of a thing.
You have no tools and call no functions. The action lines are plain text: no JSON, no code block, no comment.
"""


class Places:
    """What the model writes, with pixels instead of the grid, passed on without delay: a click is ready as soon as its second number is
    complete, long before the name of the button, because that is when the mouse sets off."""

    def __init__(self, grid: Grid):
        self.grid = grid
        self.strays = 0                                 # lines with numbers beyond the grid: perhaps it writes pixels after all
        self._new_line()
        self._held = False                              # in the middle of a text to type that has a real line break in it

    def _new_line(self) -> None:
        self._left = ""                                 # of this line, not passed on yet
        self._whole = ""                                # this line as it was written
        self._through = False                           # nothing more to change in it

    def feed(self, piece: str) -> str:
        out = []
        while "\n" in piece:
            end, piece = piece.split("\n", 1)
            self._left += end
            self._whole += end
            out += [self._end_of_line(), "\n"]
        self._left += piece
        self._whole += piece
        if self._held:
            return "".join(out)
        if not self._through and (ready := self._convert(self._left, ended=False)) is not None:
            self._left, self._through = ready, True
        if self._through:
            out.append(self._left)
            self._left = ""
        return "".join(out)

    @property
    def open(self) -> bool:
        """In the middle of a line, or of a text with a line break in it."""
        return bool(self._whole) or self._held

    def finish(self) -> str:
        """What is left when the answer has ended by itself."""
        return self._end_of_line() if self._left else ""

    def _end_of_line(self) -> str:
        line = self._whole
        if self._held:
            # The reader of the lines takes a complete action for one even here, and everything else for more of the text: also
            # "right now we are ten", which begins like one but has no place.
            action = not _open_quote(line) and (m := _WORD.match(line)) and m[1] in VERBS
            text = self._convert(line, ended=True) if action else line
            action = action and (text != line if m[1] in PLACES else is_action(line))
            self._held = not action and not _open_quote(line)
        else:
            text = self._left if self._through else self._convert(self._left, ended=True)
            self._held = bool(re.match(r"[\s`*!-]*type\b", line)) and _open_quote(line)
        self._new_line()
        return text or ""

    def _convert(self, s: str, ended: bool) -> str | None:
        """The line with pixels, or None while it cannot be told yet. As parse_line does, it takes the first numbers outside quotes for
        the place, wherever they stand: click 450 120 "Save", click ctrl 450 120, click "Save" 450 120, click (450, 120)."""
        if re.fullmatch(r"\s*```\w*\s*", s):            # a frame around the answer: ```text would be taken for an action that lacks its place
            return "" if ended else None
        m = _WORD.match(s)
        if not m or m.end() == len(s) and not ended:
            return None if not ended and _MAYBE_WORD.fullmatch(s) else s
        word, at = m[1], m.end()
        if word == "draw":
            return re.sub(r'"([^"]*)"', lambda q: '"' + self.grid.path(q[1]) + '"', s, count=1) if ended else None
        if word not in PLACES:
            return s
        nums: list[float] = []
        names: list[str] = []
        others: list[str] = []
        while len(nums) < PLACES[word]:
            t = _TOKEN.match(s, at)
            if not t or t["open"]:                      # the end, or a name that is still being written (or whose quote was forgotten)
                break
            if n := t["number"] or t["named"]:
                if not ended and s[t.end():] in ("", "."):
                    return None                         # 45 may become 450
                nums.append(float(n))
                names.append(t["name"] or "")
            elif not t["sign"]:
                others.append(t[0])
            at = t.end()
        if len(nums) < PLACES[word] and not ended:
            return None
        if len(nums) < 2:
            return s
        for i in range(0, len(nums) - 1, 2):            # y=120 x=450
            if re.match("y|h|ry", names[i]) and re.match("x|w|rx", names[i + 1]):
                nums[i], nums[i + 1] = nums[i + 1], nums[i]
        self.strays += max(nums) > 1000
        px = self.grid.pairs(nums, back=True)
        return " ".join([s[:m.end()], *map(str, px), *others, s[at:].lstrip(" ,;)]}>")]).rstrip(" " if ended else "")


def _open_quote(s: str) -> bool:
    return len(re.findall(r'(?<!\\)"', s)) % 2 == 1


async def in_pixels(answer: AsyncIterator[str], grid: Grid, wanted: Callable[[], bool]) -> AsyncIterator[str]:
    """An answer on the grid -> the same in pixels. wanted: False once nobody waits for it any more."""
    places = Places(grid)
    async with aclosing(answer) as pieces:              # type: ignore[type-var]
        async for piece in pieces:
            if piece := places.feed(piece):
                yield piece
    if wanted() and (piece := places.finish()):         # half a line of a stopped answer is worth nothing
        yield piece
