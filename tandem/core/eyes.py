"""Reads the text of a button from its picture, so that the guard need not take the AI's word for what it clicks.

    eyes = Eyes()
    if await eyes.start():
        got = await eyes.read(jpeg, (700, 480), scale=2)     # got.at: the button, got.near: the question above it

The reading happens in a child process (eyes_worker.py) and not in a thread, for three reasons: finding the words
is partly plain Python and would hold the GIL, and with it the main loop, for some milliseconds; a run of the model
cannot be broken off, but a process that hangs can be ended; and a crash inside native code must not take Tandem
with it.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import sys
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from ..paths import models_dir
from ..wire import Child, WireError

log = logging.getLogger("tandem")
ROOT = Path(__file__).resolve().parents[2]
RESTARTS = 3                    # the worker may die this often in a minute before we give up on it
HANGS = 5.0                     # seconds without any sign of life, after an answer that came too late, before it is ended


@dataclass(frozen=True)
class ModelFile:
    name: str                   # in our folder
    repo: str                   # on huggingface.co
    revision: str               # a commit, so that the file can never change under us
    path: str
    size: int
    sha256: str


# All three are Apache-2.0: free for personal and commercial use. tools/fetch_eyes_model.py downloads them.
MODELS = (
    ModelFile("find.onnx", "PaddlePaddle/PP-OCRv6_tiny_det_onnx", "2ba1506c0380b8f0b03dd142459aac66d4421f6c", "inference.onnx",
              1780590, "193bab7a04fca699a6c82e6abb5b81bdb28177f0abd4062552b04908dafb19f8"),
    ModelFile("read.onnx", "PaddlePaddle/th_PP-OCRv5_mobile_rec_onnx", "1d4adbbafb1034a2fd6618498575b81ea7b69f69", "inference.onnx",
              7891015, "27618be66018f8598ac0a526a593f9f1cebf794e7eded93428e8fb016e537f5f"),
    ModelFile("read.yml", "PaddlePaddle/th_PP-OCRv5_mobile_rec_onnx", "1d4adbbafb1034a2fd6618498575b81ea7b69f69", "inference.yml",
              4667, "f6ba7fefc38ca1ff398ddafa75d67d16e0b3757c4e6c833adffee98a981766c9"),
    ModelFile("quick.onnx", "iapp/OpenThai2.2-OCR-Text-20261127", "81237a7e44cee9588ca31bea0f0abdf0653adcb1", "rec2.onnx",
              2392837, "6ec0f96f5ade665fc7eb33a9800ed055bc220870cbf963cf97c4750e64cd27ce"),
    ModelFile("quick.txt", "iapp/OpenThai2.2-OCR-Text-20261127", "81237a7e44cee9588ca31bea0f0abdf0653adcb1", "rec_dict.txt",
              1783, "259ef2636cec0eeae225ae9fd9a63fa9305285650c22d7ec34fe8a82b24c2f1a"),
)


def eyes_dir() -> Path:
    return models_dir() / "eyes"


def missing(folder: Path) -> list[str]:
    """Names of model files that are not there or are not what they should be."""
    out = []
    for m in MODELS:
        try:
            data = (folder / m.name).read_bytes()
        except OSError:
            out.append(m.name)
            continue
        if len(data) != m.size or hashlib.sha256(data).hexdigest() != m.sha256:
            out.append(m.name)
    return out


@dataclass(frozen=True)
class Reading:
    at: str = ""                # the text of the button or link at the point
    near: str = ""              # the text around it, only read when the button alone says nothing (OK, ตกลง), or on request
    ms: float = 0.0
    complete: bool = True       # False: something that was needed could not be read, so silence here means nothing


class Eyes:
    def __init__(self, folder: Path | None = None):
        self.folder = folder or eyes_dir()
        self._child: Child | None = None                # ready to read
        self._new: Child | None = None                  # still loading its models
        self._again: asyncio.Task | None = None
        self._asked: asyncio.Task | None = None         # whether it still lives
        self._turn = asyncio.Lock()                     # one picture at a time: the budget counts from its own start
        self._deaths: list[float] = []
        self._said: deque[str] = deque(maxlen=3)        # the last lines of the worker's log, for our own
        self._closed = False

    async def start(self) -> bool:
        """Load the models. False when they are not installed, damaged or cannot be used on this computer."""
        bad = await asyncio.to_thread(missing, self.folder)
        if bad:
            log.warning("eyes: missing or damaged in %s: %s", self.folder, ", ".join(bad))
            return False
        self._closed = False
        return await self._launch()

    async def _launch(self) -> bool:
        env = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1",      # numpy must not open threads of its own
               "PYTHONPATH": os.pathsep.join(filter(None, (str(ROOT), os.environ.get("PYTHONPATH"))))}
        child = self._new = Child("eyes", [sys.executable, "-m", "tandem.core.eyes_worker", str(self.folder)], env=env,
                                  on_exit=lambda code: self._died(child, code), on_log=self._heard)
        try:
            if not self._closed:
                await child.start()
            if not self._closed:
                await child.call("hello", timeout=20)
        except (WireError, OSError) as e:
            if not self._closed:
                log.warning("eyes: the reader did not start: %s (%s)", e, " | ".join(self._said))
                await child.stop(0.2)
                return False
        finally:
            self._new = None
        if self._closed:                                # meanwhile
            await child.stop(0.2)
            return False
        self._child = child
        return True

    def _heard(self, text: str) -> None:
        self._said.append(text)
        log.info("[eyes] %s", text)

    def _died(self, child: Child, code: int | None) -> None:
        if child is not self._child:
            return                                      # it never got ready; _launch reports that
        self._child = None
        now = time.monotonic()
        self._deaths = [t for t in self._deaths if now - t < 60] + [now]
        log.error("eyes: the reader ended with %s, %d times in the last minute (%s)", code, len(self._deaths), " | ".join(self._said))
        if not self._closed and len(self._deaths) <= RESTARTS:
            self._again = asyncio.create_task(self._launch())

    async def read(self, picture: bytes, point: tuple[int, int], scale: int, budget_ms: int = 250, question: bool = False) -> Reading:
        """Read the button at `point` (pixels of `picture`; `scale` of them make one css px).

        It answers as soon as it can, mostly long before `budget_ms` is over. What could not be read by then stays empty,
        and `complete` is False. With `question` the text around the button is read even when the button is clear.
        Never raises because of a picture.
        """
        async with self._turn:
            t0, child = time.monotonic(), self._child
            if child is None:
                self._another_chance()
                return Reading(complete=False)
            try:
                r = await child.call("read", picture, point=list(point), scale=scale, question=question, until=t0 + budget_ms / 1000,
                                     timeout=budget_ms / 1000)
            except WireError as e:
                if e.code not in ("timeout", "gone"):
                    log.warning("eyes: %s", e)
                if e.code == "timeout" and (self._asked is None or self._asked.done()):
                    self._asked = asyncio.create_task(self._still_there(child))
                return Reading(ms=(time.monotonic() - t0) * 1000, complete=False)
            return Reading(r["at"], r["near"], (time.monotonic() - t0) * 1000, r["complete"])

    def _another_chance(self) -> None:
        """It has died too often. By now that may be over, for instance because there is memory again."""
        now = time.monotonic()
        if self._closed or not self._deaths or now - self._deaths[-1] < 60 or self._again and not self._again.done():
            return
        self._deaths = [now]                            # when it does not even start, nobody tries again for another minute
        self._again = asyncio.create_task(self._launch())

    async def _still_there(self, child: Child) -> None:
        """It was too slow. On a busy computer it answers this as soon as it is done with what it has; when it hangs, it never
        would, and every later click would go without it. Then it is ended, and _died starts another one."""
        try:
            await child.call("hello", timeout=HANGS)
        except WireError as e:
            if e.code == "timeout":
                log.error("eyes: the reader hangs")
                child.kill()

    async def close(self) -> None:
        self._closed = True                             # a start that is under way gives up at its next step
        child, self._child = self._child, None
        if child:
            await child.stop(0.5)
        if self._new:
            self._new.kill()                            # not stop(): that would leave _launch waiting for an answer
        if self._asked:
            self._asked.cancel()
        await asyncio.gather(*filter(None, (self._asked, self._again)), return_exceptions=True)
