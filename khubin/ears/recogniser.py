"""The speech recogniser itself: Pruksa v3.0 by Genius-Tree Co., Ltd. (Thai and English, see LICENCES.md).

Two networks in ONNX form. The encoder turns the whole piece of sound into one row of numbers for every 80 ms; the
decoder says for such a row which piece of text comes next, given the pieces before it. search.py puts those together.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .split import part

RATE = 16000
FILES = ("encoder_int8.onnx", "decoder_joint_int8.onnx", "tokens.txt")
NAME = "Pruksa v3.0"
_BANDS, _WINDOW, _HOP = 80, 512, 160            # what the network was trained on: 80 mel bands, a step of 10 ms
_SOUND, _TEXT, _BOTH = "/joint/enc/Add_output_0", "/joint/pred/Add_output_0", "/joint/Add_output_0"     # places in the decoder
_WIDE = 640                                     # numbers at each of these places


class Interrupted(Exception):
    """The work was told to break off."""


class Recogniser:
    """Not for several threads at once, except `break_off`."""

    def __init__(self, folder: Path, threads: int):
        import onnxruntime as ort

        ort.disable_telemetry_events()              # the variable in __main__.py does not count everywhere

        def network(model: str | bytes, threads: int = 1):
            o = ort.SessionOptions()
            o.intra_op_num_threads, o.inter_op_num_threads = threads, 1
            # Without this, every thread keeps a processor busy for a while after each run, waiting for more to do.
            o.add_session_config_entry("session.intra_op.allow_spinning", "0")
            # Keeping memory for the next run saves no time here, but half a gigabyte: every sound has another length.
            o.enable_cpu_mem_arena = False
            # Processors without VNNI (most PCs from before 2021) overflow in the text network and are 1 % off; this has it computed exactly.
            o.add_session_config_entry("session.x64quantprecision", "1")
            return ort.InferenceSession(model, o, providers=["CPUExecutionProvider"])

        self.pieces, self.blank = _read_pieces(folder / FILES[2])
        decoder = (folder / FILES[1]).read_bytes()
        states = {"input_states_1": (), "input_states_2": ()}
        self._from_sound = network(part(decoder, {"encoder_outputs": ()}, {_SOUND: ("b", "t", _WIDE)}))
        self._from_text = network(part(decoder, {"targets": (), **states},
                                       {_TEXT: ("b", "u", _WIDE), "output_states_1": (), "output_states_2": ()}))
        self._join = network(part(decoder, {_BOTH: ("n", _WIDE)}, {"outputs": ("n", "pieces")}))
        self._encoder = network(str(folder / FILES[0]), threads)
        self._new_run, self._run = ort.RunOptions, ort.RunOptions()
        self._mel = _mel_bands()
        self._window = np.pad(np.hanning(400), 56).astype(np.float32)
        hints, state = self.text([self.blank], np.zeros((1, 4, _WIDE), np.float32))
        self._begin = hints[0], state[0]

    # ---------------------------------------------------------------- sound

    def ready(self) -> None:
        """From now on, `break_off` means the next `encode` and `join`."""
        self._run = self._new_run()

    def break_off(self) -> None:
        """From another thread: end what is running with Interrupted."""
        self._run.terminate = True

    def encode(self, sound: np.ndarray) -> np.ndarray:
        """16 kHz mono sound, -1 to 1 -> a row for every 80 ms."""
        x, run = self._features(sound), self._run
        try:
            out, length = self._encoder.run(None, {"audio_signal": x, "length": np.array([x.shape[2]], np.int64)}, run)
        except Exception:
            if run.terminate:
                raise Interrupted from None
            raise
        return self._from_sound.run(None, {"encoder_outputs": out[:, :, :int(length[0])]})[0][0]

    def _features(self, sound: np.ndarray) -> np.ndarray:
        """The loudness of 80 bands every 10 ms, each band brought to the same mean and spread."""
        x = np.concatenate([sound[:1], sound[1:] - 0.97 * sound[:-1]])
        x = np.pad(x, _WINDOW // 2)
        n = 1 + (len(x) - _WINDOW) // _HOP
        rows = np.lib.stride_tricks.as_strided(x, (n, _WINDOW), (_HOP * x.strides[0], x.strides[0])) * self._window
        power = np.square(np.abs(np.fft.rfft(rows, axis=1))).T.astype(np.float32)
        bands = np.log(self._mel @ power + 2.0 ** -24)
        return ((bands - bands.mean(1, keepdims=True)) / (bands.std(1, ddof=1, keepdims=True) + 1e-5))[None].astype(np.float32)

    # ---------------------------------------------------------------- text (see search.Net)

    def begin(self) -> tuple[np.ndarray, np.ndarray]:
        return self._begin

    def text(self, last: list[int], state: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """What follows from the last piece of each reading. state: 4 rows for each: two for either layer."""
        s = state.transpose(1, 0, 2)
        hint, a, b = self._from_text.run(None, {"targets": np.array(last, np.int32)[:, None], "input_states_1": s[:2], "input_states_2": s[2:]})
        return hint[:, 0], np.concatenate([a, b]).transpose(1, 0, 2)

    def join(self, rows: np.ndarray) -> np.ndarray:
        if self._run.terminate:
            raise Interrupted
        return self._join.run(None, {_BOTH: rows})[0]


def _read_pieces(file: Path) -> tuple[dict[int, str], int]:
    """The text of every piece ("▁" is a space), and the number that stands for "nothing comes"."""
    pieces, blank = {}, -1
    for line in file.read_text(encoding="utf-8").splitlines():
        text, _, number = line.rpartition(" ")
        if text == "<blk>":
            blank = int(number)
        elif text and not (text.startswith("<") and text.endswith(">")):
            pieces[int(number)] = text.replace("▁", " ")
    if blank < 0 or len(pieces) < 1000:
        raise ValueError(f"{file.name} is not the list of pieces")
    return pieces, blank


def _mel_bands() -> np.ndarray:
    """Weights of the 80 bands on the mel scale, normalised by their width (Slaney), as NeMo makes them."""
    def hertz(m: np.ndarray) -> np.ndarray:
        return np.where(m < 15, m * 200 / 3, 1000 * np.exp(np.log(6.4) / 27 * (m - 15)))

    top = 15 + 27 * np.log(RATE / 2 / 1000) / np.log(6.4)
    edges = hertz(np.linspace(0, top, _BANDS + 2))
    bins = np.linspace(0, RATE / 2, _WINDOW // 2 + 1)
    width, away = np.diff(edges), edges[:, None] - bins[None]
    weights = np.maximum(0, np.minimum(-away[:-2] / width[:-1, None], away[2:] / width[1:, None]))
    return (weights * (2 / (edges[2:] - edges[:-2]))[:, None]).astype(np.float32)
