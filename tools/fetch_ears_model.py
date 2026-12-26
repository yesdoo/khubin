#!/usr/bin/env python3
"""Fetches what the ears need: the speech recogniser and the voice detector, about 665 MB, into the models folder.

    python tools/fetch_ears_model.py        (KHUBIN_MODELS=/some/folder puts them elsewhere)

Always these exact files: each is checked against its SHA-256. A download that breaks off goes on where it stopped,
also when the program is started again. Needs nothing but Python. Licences: khubin/ears/LICENCES.md
"""
from __future__ import annotations

import hashlib
import http.client
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from khubin.host import models_dir  # noqa: E402  (found only after the line above)

PRUKSA = "https://huggingface.co/geniustree/pruksa/resolve/93b82e508fd9ede460cafc64e3742362cc2be490/"
SILERO = "https://raw.githubusercontent.com/snakers4/silero-vad/63d4a2a7bfce8cd9bb39ed8fa0afcb5236d73e01/"


class File(NamedTuple):
    name: str
    url: str
    size: int
    sha256: str


FILES = (
    File("silero_vad.onnx", SILERO + "src/silero_vad/data/silero_vad.onnx", 2_204_103,
         "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31"),
    File("tokens.txt", PRUKSA + "onnx_int8/tokens.txt", 31_888, "4db0575d9abb9b053b4c1c4211865968e90c694fa4dfd9c21f0626d55b1dc94d"),
    File("PRUKSA_NOTICE", PRUKSA + "NOTICE", 2_261, "71afb150a9726860cafad5b1a0e91e03be9aeab5bb6b24572a605a0986bfd124"),
    File("decoder_joint_int8.onnx", PRUKSA + "onnx_int8/decoder_joint_int8.onnx", 10_309_883,
         "9b10408650ec5faba487dde779ea54c43def2cf0c12f9389d33f7c9dedf90c96"),
    File("encoder_int8.onnx", PRUKSA + "onnx_int8/encoder_int8.onnx", 652_467_408,
         "c368bfea959cd9527004c1ccba6ba02a5b93a39ef06b136a71955a3e5efa32b7"),
)
TRIES = 6                   # in a row without a single new byte
TIMEOUT = 30                # seconds without an answer
SMALL = 1_000_000           # here before anybody could read how far it is


class Failed(Exception):
    """The text is for the person."""


class Broken(Exception):
    """The line did not hold; worth another try."""


def is_right(path: Path, f: File) -> bool:
    if not path.is_file() or path.stat().st_size != f.size:
        return False
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() == f.sha256


class Progress:
    """One line that is written over on a terminal, a line now and then in a log."""

    def __init__(self, f: File, have: int):
        self.f, self.first, self.started, self.shown, self.live = f, have, time.monotonic(), 0.0, sys.stdout.isatty()

    def __call__(self, have: int) -> None:
        now = time.monotonic()
        if self.f.size < SMALL or have < self.f.size and now - self.shown < (0.2 if self.live else 10):
            return
        self.shown = now
        speed = (have - self.first) / max(now - self.started, 0.1) / 1e6
        text = f"  {self.f.name}: {100 * have // self.f.size} % of {self.f.size / 1e6:.0f} MB, {speed:.1f} MB/s"
        print(f"\r{text}   " if self.live else text, end="" if self.live and have < self.f.size else "\n", flush=True)


def _more(f: File, part: Path, progress: Progress) -> None:
    """Fetch what is missing in `part`, as far as the line holds."""
    have = part.stat().st_size if part.exists() else 0
    # Some servers name a different file every time; then the piece we have and the rest would not fit together. The
    # check at the end finds that out.
    ask = urllib.request.Request(f.url, headers={"User-Agent": "khubin-installer", **({"Range": f"bytes={have}-"} if have else {})})
    try:
        answer = urllib.request.urlopen(ask, timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404, 410):
            raise Failed(f"{f.name}: the server refuses it ({e.code} {e.reason})") from e
        raise Broken(f"{e.code} {e.reason}") from e
    except (OSError, http.client.HTTPException) as e:
        raise Broken(str(getattr(e, "reason", e))) from e
    with answer:
        goes_on = have and answer.status == 206 and answer.headers.get("Content-Range", "").startswith(f"bytes {have}-")
        if not goes_on:
            have = 0
        with part.open("ab" if goes_on else "wb") as out:
            while True:
                try:
                    piece = answer.read(1 << 18)
                except (OSError, http.client.HTTPException) as e:
                    raise Broken(str(e)) from e
                if not piece:
                    return
                out.write(piece)
                have += len(piece)
                if have > f.size:
                    raise Failed(f"{f.name}: the server sends another file than expected")
                progress(have)


def fetch(f: File, folder: Path) -> None:
    path, part = folder / f.name, folder / (f.name + ".part")
    if is_right(path, f):
        return
    have = part.stat().st_size if part.exists() else 0
    free = shutil.disk_usage(folder).free
    if free < f.size - have + 50_000_000:
        raise Failed(f"not enough room in {folder}: {f.name} needs {f.size / 1e6:.0f} MB, {free / 1e6:.0f} MB are free")
    progress, idle, afresh = Progress(f, have), 0, False
    while True:
        before = part.stat().st_size if part.exists() else 0
        why = ""
        if before < f.size:
            try:
                _more(f, part, progress)
            except Broken as e:
                why = str(e)
        have = part.stat().st_size if part.exists() else 0
        if have == f.size:
            if is_right(part, f):
                os.replace(part, path)
                return
            part.unlink()
            if afresh:
                raise Failed(f"{f.name}: arrives damaged (its checksum is wrong)")
            afresh, idle = True, 0          # once more from the beginning: an old piece may have been broken
            continue
        idle = 0 if have > before else idle + 1
        if idle >= TRIES:
            raise Failed(f"{f.name}: no connection ({why or 'the server sends nothing'})")
        time.sleep(min(2 ** idle, 20) if idle else 0.5)


def fetch_all(files: tuple[File, ...], folder: Path, ready: str, without: str) -> int:
    """What is there already stays. `ready` and `without` tell the person what it means that all of them are there, or not."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for f in files:
            fetch(f, folder)
    except Failed as e:
        print(f"\n{e}\n{without}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"\nCannot write to {folder}: {e} / เขียนไฟล์ลงโฟลเดอร์นี้ไม่ได้", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. / หยุดแล้ว", file=sys.stderr)
        return 130
    print(f"  {ready}  ({folder})")
    return 0


def main(files: tuple[File, ...] = FILES, folder: Path | None = None) -> int:
    return fetch_all(files, folder or models_dir() / "ears", "Speech recognition is ready. / ระบบฟังเสียงพร้อมแล้ว",
                     "Run this again later, it goes on where it stopped. / ลองใหม่ภายหลังได้ จะโหลดต่อจากที่ค้างไว้")


if __name__ == "__main__":
    sys.exit(main())
