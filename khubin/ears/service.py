"""The ears as the core knows them: answers `hello`, listens when told to, and reports what it hears (docs/DESIGN.md)."""
from __future__ import annotations

import sys
import threading
import time
from functools import cached_property
from pathlib import Path

import numpy as np

from khubin import host
from khubin.wire import Conn

from .listener import Listener
from .mic import Mic, NoMic
from .recogniser import FILES, NAME
from .system import Recorder, choose, microphones
from .voice import FRAME, RATE, Meter, Voice
from .worker import Hears, Worker

VOICE = "silero_vad.onnx"
# One for each real core. With more, all of them wait for the slowest one when the computer is busy with other things.
THREADS = max(2, min(6, host.fast_processors()))
LEVEL_EVERY = 2 * FRAME     # samples: 64 ms, about 15 times a second
STUTTER = 1.0               # seconds without sound: whoever speaks did not stop, the line did
STEADY = 3.0                # seconds a microphone has to have worked to be tried again when it breaks off ...
AGAIN = 0.0, 0.3, 0.5, 0.7  # ... after these pauses, as long as it fails ...
AT_ONCE = 1.0               # ... within so many seconds: one that is open and says nothing will not get better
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
        self._turn, self._opened_at = 0, 0.0    # number of the present listening: a recorder of an earlier one has nothing to say
        self._mic = threading.Lock()            # for these three: recorders speak from threads of their own
        self._heard_at = 0.0
        self._half = b""                        # a sample whose second byte is still to come
        self._meter, self._for_meter = Meter(), _NOTHING

    def run(self) -> None:
        """Until the core closes the pipe."""
        if missing := [f for f in (*FILES, VOICE) if not (self._folder / f).is_file()]:
            self._error = f"the speech model is missing ({', '.join(missing)} in {self._folder}); to fetch it: {host.TEXTS['models_fix'][1]}"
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
        mics, denied = [], False
        try:
            mics = microphones()[0]
        except NoMic as e:
            print(f"microphones cannot be listed: {e}", file=sys.stderr)
            denied = e.denied
        with self._lock:
            self._greeted = True
            self._conn.answer(id_, {"ready": self._usable, "engine": NAME, "mics": [m._asdict() for m in mics], "denied": denied,
                                    "error": "engine" if self._error else None, "msg": self._error})

    def _event(self, name: str, p: dict, data: bytes | None) -> None:
        if name == "listen":
            self._listen(bool(p.get("on")), p.get("source") or "mic", p.get("mic") or "", bool(p.get("dropped")))
        elif name == "pcm":
            if self._source == "remote" and data:
                self._hear(data)
        elif name == "cancel":
            self._listener.cancel()
        elif name == "tune":
            self._listener.tune(p["end_ms"], p["sense"], p["sound"])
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
                self._record(self._turn, mic)
            except NoMic as e:
                self._no_sound(self._turn, "mic_denied" if e.denied else "no_mic", str(e))

    def _record(self, turn: int, mic: Mic, left: tuple[float, ...] | None = None) -> None:
        """left: it has worked already, and is opened again; if that fails, there are these pauses for more tries."""
        with self._mic:
            if turn != self._turn:
                return                          # switched off in the meantime
            self._opened_at, self._half, self._for_meter = time.monotonic(), b"", _NOTHING
            self._recorder = Recorder(mic, self._hear, lambda *how: self._lost(turn, mic, left, *how))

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

    def _lost(self, turn: int, mic: Mic, left: tuple[float, ...] | None, any_sound: bool, why: str, denied: bool = False) -> None:
        """The recorder ended without being told to, or could not begin. Comes from its thread, which should be gone soon."""
        with self._mic:
            if turn != self._turn:
                return
            self._recorder = None
            worked = time.monotonic() - self._opened_at
            pauses = AGAIN if any_sound and worked >= STEADY else left if left and not any_sound and worked < AT_ONCE else ()
            if pauses and not denied:
                self._listener.cut_off()        # words may be missing in the middle: what was half said approves nothing
                threading.Thread(target=self._again, args=(turn, mic, why, pauses), name="microphone", daemon=True).start()
                return
        self._no_sound(turn, "mic_denied" if denied else "no_mic" if left is None and not any_sound else "mic_lost", why)

    def _again(self, turn: int, mic: Mic, why: str, pauses: tuple[float, ...]) -> None:
        """Windows ends a recording also when it only sets the microphone up anew, for instance because a call begins, and a sound service that starts
        anew ends all of them. So the same one is looked for once more. Never another one: a headset hears one person, the next microphone the room."""
        print(f"the microphone broke off, looking whether it is still there: {why}", file=sys.stderr)
        for i, pause in enumerate(pauses):
            time.sleep(pause)
            try:
                if any(m.id == mic.id for m in microphones()[0]):
                    self._record(turn, mic, pauses[i + 1:])
                    return
            except NoMic as e:
                why = str(e)
                if e.denied:
                    self._no_sound(turn, "mic_denied", why)
                    return
            except Exception as e:              # a mistake of ours; the person has to hear of it as of any other trouble
                why = repr(e)
        self._no_sound(turn, "mic_lost", why)

    def _no_sound(self, turn: int, code: str, why: str) -> None:
        with self._mic:
            if turn == self._turn:
                self._source = ""
                self._listener.cut_off()
                self._worker.use(False)
                self._conn.event("trouble", code=code, msg=why)

    def _stop_recording(self) -> None:
        with self._mic:
            self._turn += 1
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
        return host.raised(lambda: Hearing(self._folder, THREADS, programs))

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

    def _tell(self, event: str, sound: np.ndarray | None = None, **p: str | int | bool) -> None:
        self._conn.event(event, None if sound is None else (sound * 32768).astype("<i2").tobytes(), **p)
