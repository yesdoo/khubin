"""Fetching large files from their makers: exactly these files, checked, and going on where the line broke, also at the next start.

Whoever fetches something here cancels the task to put it off. What has arrived stays, as NAME.part.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import shutil
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import aiohttp

from .ways.net import trusted, way_out

AGENT = {"User-Agent": "local-model-setup"}         # says nothing about the person or the computer
MB = 1_000_000


class FetchError(Exception):
    """code: no_room   the disk is too full; .missing is what is missing, in bytes
          network   a file could not be fetched
          damaged   a file is not what it should be, twice in a row
    ways/local_programs.py has more of them."""

    def __init__(self, code: str, message: str = "", missing: int = 0):
        super().__init__(message or code, missing)
        self.code, self.missing = code, missing

    def __str__(self) -> str:
        return str(self.args[0])


@dataclass(frozen=True)
class File:
    name: str                       # in our folder
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Progress:
    what: str                       # the file or the model that is on its way
    done: int                       # bytes
    total: int                      # 0: not known yet
    per_second: float = 0.0

    @property
    def share(self) -> float:
        return self.done / self.total if self.total else 0.0

    @property
    def seconds_left(self) -> float | None:
        return (self.total - self.done) / self.per_second if self.total and self.per_second > 1 else None


OnProgress = Callable[[Progress], None] | None


class Teller:
    """Passes progress on, at most five times a second, with the speed of the last ten seconds."""

    def __init__(self, what: str, to: OnProgress):
        self.what, self.to = what, to
        self._last, self._marks = 0.0, deque([(time.monotonic(), 0)], maxlen=60)
        self._begun = False

    def __call__(self, done: int, total: int, last: bool = False) -> None:
        now = time.monotonic()
        if not self._begun:                         # what was there already has not come at any speed
            self._begun = True
            self._marks = deque([(now, done)], maxlen=60)
        if not self.to or not last and now - self._last < 0.2:
            return
        self._last = now
        while len(self._marks) > 2 and now - self._marks[0][0] > 10:
            self._marks.popleft()
        t0, d0 = self._marks[0]
        self._marks.append((now, done))
        self.to(Progress(self.what, done, total, max(0.0, (done - d0) / (now - t0)) if now - t0 > 0.05 else 0.0))


TRIES = 6                           # in a row without a single new byte
SPARE = 300 * MB                    # so much of the disk stays free


async def download(f: File, folder: Path, on_progress: OnProgress = None, *, session: aiohttp.ClientSession | None = None,
                   nap: float = 1.0) -> Path:
    """Fetch one file, or what is missing of it. The checksum decides whether it is right."""
    path, part = folder / f.name, folder / (f.name + ".part")
    await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
    if await asyncio.to_thread(is_right, path, f):
        return path
    tell, idle, afresh = Teller(f.name, on_progress), 0, False
    timeout = aiohttp.ClientTimeout(total=None, sock_connect=20, sock_read=40)
    own = session or aiohttp.ClientSession(timeout=timeout, headers=AGENT, connector=aiohttp.TCPConnector(ssl=trusted()), proxy=way_out(f.url))
    try:
        while True:
            have = part.stat().st_size if part.exists() else 0
            if f.size and (missing := f.size - have + SPARE - shutil.disk_usage(folder).free) > 0:
                raise FetchError("no_room", f"{f.name} needs {f.size / 1e9:.1f} GB", missing)
            why = ""
            if not f.size or have < f.size:
                try:
                    await _more(own, f, part, have, tell)
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                    if isinstance(e, OSError) and e.errno == 28:
                        raise FetchError("no_room", f"{f.name}: the disk is full", f.size - have) from e
                    if isinstance(e, aiohttp.ClientResponseError) and e.status in (401, 403, 404, 410):
                        raise FetchError("network", f"{f.name}: the server refuses it ({e.status})") from e
                    why = repr(e)
            now = part.stat().st_size if part.exists() else 0
            if now and not why and (not f.size or now >= f.size):
                if await asyncio.to_thread(checksum, part) == f.sha256:
                    os.replace(part, path)
                    await asyncio.to_thread(remember, path, f)
                    tell(now, now, last=True)
                    return path
                part.unlink()
                if afresh:
                    raise FetchError("damaged", f.name)
                afresh, idle = True, 0              # once more from the beginning: an old piece may have been broken
                continue
            idle = 0 if now > have else idle + 1
            if idle >= TRIES:
                raise FetchError("network", f"{f.name}: {why}")
            await asyncio.sleep(min(15, nap * 2 ** idle))
    finally:
        if own is not session:
            await own.close()


async def _more(s: aiohttp.ClientSession, f: File, part: Path, have: int, tell: Teller) -> None:
    async with s.get(f.url, headers={"Range": f"bytes={have}-"} if have else {}) as r:
        if r.status == 416:                         # there is nothing behind what we have
            return
        r.raise_for_status()
        goes_on = have and r.status == 206 and r.headers.get("Content-Range", "").startswith(f"bytes {have}-")
        have = have if goes_on else 0
        total = f.size or have + (r.content_length or 0)
        with part.open("ab" if goes_on else "wb") as out:
            async for piece in r.content.iter_chunked(1 << 20):
                await asyncio.to_thread(out.write, piece)
                have += len(piece)
                tell(have, total)
                if f.size and have > f.size:
                    raise FetchError("damaged", f"{f.name}: the server sends another file than expected")


def checksum(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def remember(path: Path, f: File) -> None:
    """To read several gigabytes again at every start would take seconds: note that this very file has been checked."""
    s = path.stat()
    path.with_name(path.name + ".checked").write_text(json.dumps([f.sha256, s.st_size, s.st_mtime_ns]))


def is_right(path: Path, f: File) -> bool:
    try:
        s = path.stat()
    except OSError:
        return False
    if f.size and s.st_size != f.size:
        return False
    with contextlib.suppress(OSError, ValueError):
        if json.loads(path.with_name(path.name + ".checked").read_text()) == [f.sha256, s.st_size, s.st_mtime_ns]:
            return True
    if checksum(path) != f.sha256:
        return False
    with contextlib.suppress(OSError):
        remember(path, f)
    return True
