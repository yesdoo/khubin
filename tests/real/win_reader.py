"""Stands in for the AI of win_use.py. It has no wits, but it lives on what a real one gets, and nothing else: the picture, the lines beside it and the
answers to its own lines. For each request that it knows there is a small play: a generator that writes action lines and gets back what came next.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import re
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat

from khubin.core.ways import look_test
from tests.ways.fake_openai import Answer, StandIn, Trouble

LINE = re.compile(r'(.+?) "((?:[^"\\]|\\.)*)"(.*?) (-?\d+) (-?\d+)$')


@dataclass
class Seen:
    """One message for the AI."""
    text: str
    picture: bytes = b""
    front: str = ""
    controls: list[tuple[str, str, str, int, int]] = field(default_factory=list)      # role, name, state, x, y

    @classmethod
    def of(cls, body: dict) -> "Seen":
        what, text, picture = body["messages"][-1]["content"], "", b""
        for part in what if isinstance(what, list) else [{"type": "text", "text": what}]:
            if part["type"] == "text":
                text += part["text"]
            elif part["type"] == "image_url":
                picture = base64.b64decode(part["image_url"]["url"].partition(",")[2])
        s = cls(text, picture)
        if m := re.search(r"^SCREEN: (.*?) is in front\.", text, re.M):
            s.front = m[1]
        _, _, rows = text.partition("CONTROLS in front")
        for row in rows.splitlines()[1:]:
            if m := LINE.match(row):
                s.controls.append((m[1], m[2], m[3].strip(), int(m[4]), int(m[5])))
        return s

    def find(self, *names: str, role: str = "") -> tuple[int, int] | None:
        """The middle of the first control whose name begins so; the first name counts more than the second."""
        for name in names:
            for r, n, _state, x, y in self.controls:
                if n.lower().startswith(name.lower()) and role in r:
                    return x, y
        return None

    @property
    def undone(self) -> str:
        return self.text.partition("Not done: ")[2].partition("\n")[0]


def look_test_answer(s: Seen) -> str:
    """Reads the twelve buttons off the picture: where the dark frames are, and which of the names stands in each."""
    names = re.search(r"click (.+), in this order", s.text)[1].split(", ")
    im = Image.open(io.BytesIO(s.picture)).convert("L")
    w, h = im.size
    cw, ch, font, found = (w - 120) / look_test.COLUMNS, (h - 150) / look_test.ROWS, ImageFont.load_default(15), {}
    for i in range(look_test.ASKED):
        left, top = round(60 + cw * (i % look_test.COLUMNS)), round(90 + ch * (i // look_test.COLUMNS))
        cell = im.crop((left, top, round(left + cw), round(top + ch)))
        box = cell.point(lambda v: 255 if v < 190 else 0).getbbox()
        button = cell.crop(box)

        def unlike(name: str) -> float:
            mine = Image.new("L", button.size, 241)
            ImageDraw.Draw(mine).text((button.width // 2, button.height // 2), name, fill=40, font=font, anchor="mm")
            inner = (6, 4, button.width - 6, button.height - 4)
            return ImageStat.Stat(ImageChops.difference(mine.crop(inner), button.crop(inner))).mean[0]
        found[min(names, key=unlike)] = left + (box[0] + box[2]) // 2, top + (box[1] + box[3]) // 2
    return "".join(f'click {found[n][0]} {found[n][1]} "{n}"\n' for n in names if n in found) + 'done "clicked"\n'


Play = Iterator[str]            # yields lines, is sent the Seen that follows


class Reader:
    """plays: (words that the request contains, a play). mood: what it does with every question instead, for the accidents."""

    def __init__(self, out: Path, plays: dict[str, Callable[[Seen], Play]], first: float = 0.3):
        self.out, self.plays, self.first = out, plays, first
        self.mood: Callable[[Seen], Any] | None = None
        self.said: list[tuple[float, Seen, str]] = []
        self._play: Play | None = None
        self._request = ""
        self._loop = asyncio.new_event_loop()
        self.stand = StandIn(self._answer, key="sk-test", models=[{"id": "eyes-1"}, {"id": "eyes-2"}])
        threading.Thread(target=self._loop.run_forever, daemon=True).start()
        self.port = 0
        self.come()

    def come(self) -> None:
        self._wait(self.stand.start(self.port))
        self.port = int(self.stand.address.split(":")[2].partition("/")[0])

    def go(self) -> None:
        """The service is gone: nobody answers at its address."""
        self._wait(self.stand.stop())

    def _wait(self, work: Any) -> None:
        asyncio.run_coroutine_threadsafe(work, self._loop).result(10)

    def _answer(self, body: dict) -> Any:
        s = Seen.of(body)
        try:
            a = self.mood(s) if self.mood and "in this order" not in s.text else self._think(s)
        except Exception:
            traceback.print_exc()
            a = 'fail "the stand-in has made a mistake"\n'
        n = len(self.said)
        text = a if isinstance(a, str) else a.text if isinstance(a, Answer) else f"({a.status})"
        self.said.append((time.monotonic(), s, text))
        if s.picture:
            (self.out / f"ai-{n:03}.jpg").write_bytes(s.picture)
        with open(self.out / "ai.txt", "a", encoding="utf-8") as f:
            f.write(f"\n=== {n} at {time.monotonic():.2f}\n{s.text}\n--- answer\n{text}")
        return Answer(a, first=self.first, size=12) if isinstance(a, str) else a

    def _think(self, s: Seen) -> str:
        if "in this order" in s.text:
            return look_test_answer(s)
        requests = re.findall(r"^REQUEST \(.*?\): (.*)$", s.text, re.M)
        if not s.picture or not requests and not self._play:
            return 'done "ok"\n'
        new = requests and (requests[-1] != self._request or "DONE SO FAR" not in s.text and "RESULT" not in s.text)
        try:
            if new:
                self._request = requests[-1]
                play = next((p for words, p in self.plays.items() if words in self._request), None)
                if not play:
                    return f'done "I do not know: {self._request[:60]}"\n'
                self._play = play(s)
                return next(self._play)
            return self._play.send(s)
        except StopIteration:
            self._play = None
            return 'done "ok"\n'


def until_there(s: Seen, find: Callable[[Seen], Any], tries: int = 8) -> Iterator[str]:
    """Looks again until it finds something. Returns (what, the picture in which it was)."""
    for n in range(tries):
        if at := find(s):
            return at, s
        s = yield f"wait {600 + n}\nlook\n"
    print(f"        the stand-in does not find it. In front: {s.front}; {[c[:2] for c in s.controls][:60]}", file=sys.stderr, flush=True)
    s = yield f'fail "not found in {s.front[:40]}"\n'.replace('""', '"')
    return None, s


def steps(s: Seen, lines: Callable[[Seen], str | None], tries: int = 6) -> Iterator[str]:
    """Carries out lines, and writes them again for the new picture when the screen had changed. Returns the picture after it."""
    for n in range(tries):
        text = lines(s)
        if text is None:
            s = yield f"wait {600 + n}\nlook\n"
            continue
        s = yield text + "look\n"
        if not s.undone:
            return s
    print(f"        the stand-in gives up: {s.undone or 'never found'}; in front: {s.front}; {[c[:2] for c in s.controls][:60]}", file=sys.stderr, flush=True)
    s = yield 'fail "it does not work"\n'
    return s


def quoted(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


__all__ = ["Answer", "Trouble", "Reader", "Seen", "Play", "steps", "until_there", "quoted"]
