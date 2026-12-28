"""Hears whether somebody is speaking (Silero VAD), whether somebody may have shouted, and how loud it is."""
from __future__ import annotations

from pathlib import Path

import numpy as np

RATE = 16000
FRAME = 512                 # samples the detector takes at a time: 32 ms
_BEFORE = 64                # it also wants to see the end of the frame before


class Voice:
    """How likely each frame is to hold speech, from 0 to 1. Remembers what came before, so frames must be in order."""

    def __init__(self, file: Path):
        import onnxruntime as ort

        ort.disable_telemetry_events()              # the variable in __main__.py does not count everywhere

        o = ort.SessionOptions()
        o.intra_op_num_threads = o.inter_op_num_threads = 1
        self._net = ort.InferenceSession(str(file), o, providers=["CPUExecutionProvider"])
        self._rate = np.array(RATE, np.int64)
        self.forget()

    def forget(self) -> None:
        self._state = np.zeros((2, 1, 128), np.float32)
        self._tail = np.zeros((1, _BEFORE), np.float32)

    def __call__(self, frame: np.ndarray) -> float:
        x = np.concatenate([self._tail, frame[None]], axis=1)
        self._tail = x[:, -_BEFORE:]
        p, self._state = self._net.run(None, {"input": x, "state": self._state, "sr": self._rate})
        return float(p[0, 0])


def _decibels(sound: np.ndarray) -> float:
    return 20 * float(np.log10(np.sqrt(np.mean(np.square(sound, dtype=np.float32))) + 1e-5))


class Shout:
    """Notices a loud, short sound. The voice detector takes a shouted "stop!" for noise about one time in ten, and that
    is the word that must not be missed; so whoever uses this lets the recogniser decide."""

    LOUD, LEAST = 20.0, -35.0               # decibels above the noise of the room, and at all
    FRAMES, GAP, LONGEST = 6, 3, 45         # 0.2 to 1.4 s long; the "s-t" in "stop" has a hole of up to 0.1 s

    def __init__(self) -> None:
        self._floor = self.db = -50.0           # db: how loud the last frame was
        self.forget()

    def forget(self) -> None:
        self._long = self._loud = self._gap = 0

    @property
    def going_on(self) -> int:
        """How many frames ago the loud sound began that is not over yet; 0: there is none."""
        return self._long + self._gap if self._long else 0

    def __call__(self, frame: np.ndarray) -> int:
        """When such a sound has just ended: how many frames ago it began. Otherwise 0."""
        db = self.db = _decibels(frame)
        self._floor = max(-80.0, min(db, self._floor + 0.06))       # down at once, up by 2 dB a second
        if db > max(self._floor + self.LOUD, self.LEAST):
            self._long, self._loud, self._gap = self._long + self._gap + 1, self._loud + 1, 0
        elif self._long:
            self._gap += 1
            if self._gap >= self.GAP:
                long, loud = self._long + self._gap, self._loud
                self.forget()
                return long if loud >= self.FRAMES and long <= self.LONGEST else 0
        return 0


class Meter:
    """Turns loudness into what the bar shows, 0 to 1, whatever the microphone's own strength.

    Ears work in decibels, so the meter does too. Its zero is the noise of the room, which it follows down at once and
    up slowly; its top is the loudest of the last seconds, at least 24 dB above that."""

    def __init__(self) -> None:
        self._floor, self._top, self._shown = -50.0, -20.0, 0.0

    def __call__(self, sound: np.ndarray) -> float:
        db = _decibels(sound)
        self._floor = max(-75.0, min(db, self._floor + 0.15))       # about 2 dB a second at 15 values a second
        self._top = max(db, self._top - 0.3, self._floor + 24)
        now = min(1.0, max(0.0, (db - self._floor - 4) / (self._top - self._floor - 4)))
        # Up at once, down in steps: a meter that falls as fast as speech does looks nervous.
        self._shown = max(now, self._shown * 0.72)
        return round(self._shown, 3)
