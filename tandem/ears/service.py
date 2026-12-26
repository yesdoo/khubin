"""The ears as the core knows them: answers `hello`, listens when told to, and reports what it hears (docs/DESIGN.md)."""
from __future__ import annotations

import os
import sys
import threading
import time
from functools import cached_property
from pathlib import Path

import numpy as np

from tandem.wire import Conn

from .listener import Listener
from .microphone import NoMic, Recorder, choose, microphones
from .priority import raised
from .recogniser import FILES, NAME
from .voice import FRAME, RATE, Meter, Voice
from .worker import Hears, Worker

VOICE = "silero_vad.onnx"
# One for each real core. With more, all of them wait for the slowest one when the computer is busy with other things.
THREADS = max(2, min(6, (os.cpu_count() or 4) // 2))
LEVEL_EVERY = 2 * FRAME     # samples: 64 ms, about 15 times a second
STUTTER = 1.0               # seconds without sound: whoever speaks did not stop, the line did
_NOTHING = np.zeros(0, np.float32)


class LaterVoice:
    """The voice detector, loaded when the first sound arrives: `hello` must not wait for it."""

    def __init__(self, file: Path):
        self._file = file

    @cached_property
    def _voice(self) -> Voice:
        return Voice(self._file)

    def __call__(self, frame: np.ndarray) -> float:
        return self._voice(frame)

    def forget(self) -> None:
        if "_voice" in self.__dict__:
            self._voice.forget()


class Service:
    def __init__(self, conn: Conn, folder: Path):
        self._conn, self._folder = conn, folder
        self._listener = Listener(LaterVoice(folder / VOICE), self._tell, lambda urgent: self._worker.wake(urgent))
        self._worker = Worker(self._load, self._listener, self._ready, self._failed)
        self._lock = threading.Lock()           # for the next three: `hello` is answered before anything else is said
        self._greeted = False
        self._usable = False                    # stays so while the recogniser is put away: it comes back by itself
        self._error = ""
        self._source = ""                       # where sound comes from now: "mic", "remote" or nowhere
        self._recorder: Recorder | None = None
        self._heard_at = 0.0
        self._half = b""                        # a sample whose second byte is still to come
        self._meter, self._for_meter = Meter(), _NOTHING

    def run(self) -> None:
        """Until the core closes the pipe."""
        if missing := [f for f in (*FILES, VOICE) if not (self._folder / f).is_file()]:
            self._error = f"the speech model is missing ({', '.join(missing)} in {self._folder}); run install.sh to fetch it"
            print(self._error, file=sys.stderr)
        else:
            self._worker.start()
        for m, data in self._conn.messages():
            if "e" in m:
                self._event(m["e"], m.get("p") or {}, data)
            elif m.get("m") == "hello":
                self._hello(m["id"])
            else:
                self._conn.fail(m.get("id", 0), "unknown", str(m.get("m")))
        self._stop_recording()

    # ---------------------------------------------------------------- the core speaks

    def _hello(self, id_: int) -> None:
        try:
            mics = microphones()[0]
        except NoMic as e:
            print(f"microphones cannot be listed: {e}", file=sys.stderr)
            mics = []
        with self._lock:
            self._greeted = True
            self._conn.answer(id_, {"ready": self._usable, "engine": NAME, "mics": [m._asdict() for m in mics],
                                    "error": "engine" if self._error else None, "msg": self._error})

    def _event(self, name: str, p: dict, data: bytes | None) -> None:
        if name == "listen":
            self._listen(bool(p.get("on")), p.get("source") or "mic", p.get("mic") or "", bool(p.get("dropped")))
        elif name == "pcm":
            if self._source == "remote" and data:
                self._hear(data)
        elif name == "cancel":
            self._listener.cancel()
        else:
            print(f"unknown event {name}", file=sys.stderr)

    def _listen(self, on: bool, source: str, wanted: str, dropped: bool = False) -> None:
        self._stop_recording()
        if self._source:
            # A tap on the button ends a sentence; a phone that has gone away, or a line that is dead for a while, has cut it off.
            (self._listener.cut_off if dropped or time.monotonic() - self._heard_at >= STUTTER else self._listener.finish)()
            self._conn.event("level", v=0)
        self._source, self._half, self._for_meter = "", b"", _NOTHING
        if not on:
            self._worker.use(False)
            return
        if self._error:
            self._conn.event("trouble", code="engine", msg=self._error)
            return
        self._source, self._heard_at = source, time.monotonic()
        self._worker.use(True)
        if source == "mic":
            try:
                mic = choose(wanted)
                self._conn.event("mic", id=mic.id, name=mic.name, missing=wanted if wanted and wanted != mic.id else "")
                self._recorder = Recorder(mic, self._hear, self._lost)
            except NoMic as e:
                self._lost(False, str(e))

    # ---------------------------------------------------------------- sound

    def _hear(self, data: bytes) -> None:
        self._heard_at = time.monotonic()
        data = self._half + data
        self._half = data[len(data) // 2 * 2:]
        sound = np.frombuffer(data, "<i2", len(data) // 2).astype(np.float32) / 32768
        self._for_meter = np.concatenate([self._for_meter, sound])
        while len(self._for_meter) >= LEVEL_EVERY:
            self._conn.event("level", v=self._meter(self._for_meter[:LEVEL_EVERY]))
            self._for_meter = self._for_meter[LEVEL_EVERY:]
        try:
            self._listener.feed(sound)
        except Exception as e:                  # the voice detector cannot be loaded: without it nothing works
            self._source = ""
            self._failed(f"the voice detector does not work: {e!r}")

    def _lost(self, any_sound: bool, why: str) -> None:
        """The recorder ended without being told to (then this comes from its thread), or could not begin."""
        self._source, self._recorder = "", None
        self._listener.cut_off()
        self._worker.use(False)
        self._conn.event("trouble", code="mic_lost" if any_sound else "no_mic", msg=why)

    def _stop_recording(self) -> None:
        recorder, self._recorder = self._recorder, None
        if recorder:
            recorder.close()

    # ---------------------------------------------------------------- the recogniser's thread

    def _load(self) -> Hears:
        from .hearing import Hearing
        from .names import installed

        try:
            programs = installed()
        except Exception as e:                  # only means that their names get no help
            print(f"names of installed programs are not known: {e!r}", file=sys.stderr)
            programs = []
        return raised(lambda: Hearing(self._folder, THREADS, programs))

    def _ready(self) -> None:
        with self._lock:
            news, self._usable, self._error = not self._usable, True, ""
            if news and self._greeted:          # otherwise the answer to `hello` will say it
                self._conn.event("ready")

    def _failed(self, why: str) -> None:
        print(why, file=sys.stderr)
        with self._lock:
            self._usable, self._error = False, why
            if self._greeted:
                self._conn.event("trouble", code="engine", msg=why)

    def _tell(self, event: str, **p: str | bool) -> None:
        self._conn.event(event, **p)
