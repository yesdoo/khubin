"""The three small networks of the reader, and the little arithmetic around them: marking where text is, and reading one line.

Two readers of different make are used. The quick one (iapp OpenThai OCR) is fast and good, but it loses the small marks of
Thai now and then, and takes ฿ for an 8. The sure one (PaddleOCR, Thai) is slower, drops spaces, and hardly ever has a wrong
digit. They make different mistakes, which is what makes the two together reliable.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

os.environ["ORT_DISABLE_TELEMETRY"] = "1"           # otherwise ONNX Runtime tells Microsoft when and how it is used; it reads this when it is loaded
import onnxruntime as ort  # noqa: E402

ort.disable_telemetry_events()                      # the variable does not count everywhere

THREADS = 2
MEAN = np.array([.485, .456, .406], np.float32) * 255
STD = np.array([.229, .224, .225], np.float32) * 255


def session(path: Path) -> ort.InferenceSession:
    so = ort.SessionOptions()
    so.log_severity_level = 3
    so.intra_op_num_threads, so.inter_op_num_threads = THREADS, 1
    so.add_session_config_entry("session.intra_op.allow_spinning", "0")     # do not burn a core while nothing is to do
    return ort.InferenceSession(str(path), so, providers=["CPUExecutionProvider"])


def runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Start and end of every run of True."""
    m = np.zeros(len(mask) + 2, np.int8)
    m[1:-1] = mask
    at = np.flatnonzero(np.diff(m))
    return list(zip(at[::2].tolist(), at[1::2].tolist()))


def areas(mask: np.ndarray, weight: np.ndarray) -> list[tuple[int, int, int, int, float]]:
    """Connected areas of a boolean picture: x0, y0, x1, y1 and the mean weight inside."""
    h, w = mask.shape
    m = np.zeros((h, w + 2), np.int8)
    m[:, 1:-1] = mask
    at = np.flatnonzero(np.diff(m, axis=1))
    if not len(at):
        return []
    rows, cols = np.divmod(at, w + 1)
    cum = np.zeros((h, w + 1), np.float32)
    np.cumsum(weight, axis=1, out=cum[:, 1:])
    sums = (cum[rows[::2], cols[1::2]] - cum[rows[::2], cols[::2]]).tolist()
    ys, xs, xe = rows[::2].tolist(), cols[::2].tolist(), cols[1::2].tolist()
    parent = list(range(len(ys)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    above: list[int] = []
    current: list[int] = []
    last = -2
    for i, y in enumerate(ys):
        if y != last:
            above = current if y == last + 1 else []
            current, last = [], y
        for j in above:
            if xs[j] < xe[i] and xs[i] < xe[j]:
                a, b = root(i), root(j)
                if a != b:
                    parent[max(a, b)] = min(a, b)
        current.append(i)
    out: dict[int, list] = {}
    for i, y in enumerate(ys):
        r, n = root(i), xe[i] - xs[i]
        b = out.get(r)
        if b is None:
            out[r] = [xs[i], y, xe[i], y + 1, sums[i], n]
        else:
            b[0], b[2], b[3], b[4], b[5] = min(b[0], xs[i]), max(b[2], xe[i]), y + 1, b[4] + sums[i], b[5] + n
    return [(a, b, c, d, s / n) for a, b, c, d, s, n in out.values()]


@dataclass
class Read:
    text: str
    sure: float
    at: np.ndarray              # column of each letter in the picture that was read


class Recogniser:
    """Reads one line of text."""

    def __init__(self, path: Path, letters: list[str]):
        self.net = session(path)
        self.name = self.net.get_inputs()[0].name
        self.letters = ["", *letters, " "]

    def __call__(self, grey: np.ndarray) -> Read:
        h, w = grey.shape
        wide = max(24, round(48 * w / h))
        im = np.asarray(Image.fromarray(grey).resize((wide, 48), Image.BILINEAR), np.float32)
        x = np.zeros((1, 3, 48, -(-wide // 32) * 32), np.float32)
        x[..., :wide] = im / 127.5 - 1
        p = self.net.run(None, {self.name: x})[0][0]
        ids = p.argmax(axis=1)
        keep = ids != 0
        keep[1:] &= ids[1:] != ids[:-1]
        at = np.flatnonzero(keep)
        if not len(at):
            return Read("", 0., at)
        return Read("".join(self.letters[i] for i in ids[at]), float(p[at, ids[at]].mean()), (at + .5) * x.shape[3] / len(ids) * w / wide)


def on_white(grey: np.ndarray) -> np.ndarray:
    """Dark letters on white, whatever the colours were. Each column has its own background, so gradients do no harm."""
    h, w = grey.shape
    k = max(2, h // 6)
    bg = np.median(np.concatenate([grey[:k], grey[-k:]]), axis=0)
    r = max(1, h // 2)
    bg = np.median(np.lib.stride_tricks.sliding_window_view(np.pad(bg, r, mode="edge"), 2 * r + 1)[:, ::max(1, r // 6)], axis=1)
    d = np.abs(grey.astype(np.float32) - bg.astype(np.float32))
    top = max(24., float(np.percentile(d, 98)))
    return (255 - np.clip(d * (255 / top), 0, 255)).astype(np.uint8)


@dataclass
class Box:
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def tall(self) -> int:
        return self.y1 - self.y0


class Finder:
    """Marks lines of text."""

    def __init__(self, path: Path):
        self.net = session(path)
        self.name = self.net.get_inputs()[0].name

    def on(self, a: np.ndarray, dx: int, dy: int, scale: int) -> list[Box]:
        h, w = a.shape[:2]
        x = np.zeros((1, 3, -(-h // 32) * 32, -(-w // 32) * 32), np.float32)
        x[0, :, :h, :w] = ((a - MEAN) / STD).transpose(2, 0, 1)
        p = self.net.run(None, {self.name: x})[0][0, 0, :h, :w]
        out = []
        for a0, b0, a1, b1, score in areas(p > .25, p):
            bw, bh = a1 - a0, b1 - b0
            if bw < 3 or bh < 3 or score < .5:
                continue
            d = bw * bh * .75 / (bw + bh)
            out.append(Box(int((dx + max(0, a0 - d)) * scale), int((dy + max(0, b0 - d)) * scale), int((dx + min(w, a1 + d)) * scale), int((dy + min(h, b1 + d)) * scale)))
        return out


def letters_of(path: Path) -> list[str]:
    """The character list of a PaddleOCR model, without needing a YAML reader."""
    out: list[str] = []
    on = False
    for line in path.read_text("utf-8").split("\n"):
        if line.strip() == "character_dict:":
            on = True
        elif on:
            m = re.match(r"\s*- (.*)$", line)
            if not m:
                break
            c = m[1]
            out.append(c[1:-1].replace("''", "'") if len(c) >= 2 and c[0] in "'\"" and c[-1] == c[0] else c)
    return out
