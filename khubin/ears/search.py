"""From what the recogniser hears to words: a narrow beam search that knows some names and commands.

For every 80 ms of sound, the network says how likely each piece of text is to come next, given the pieces so far, or
that nothing comes. Following only the likeliest piece loses a name whose beginning is not the likeliest ("โคม" or
"Chrome"?). So a few readings are followed side by side, and a reading that is on its way through a favoured name is
given an advance. A name that breaks off half way has to pay the advance back.
"""
from __future__ import annotations

import re
from typing import Mapping, NamedTuple, Protocol

import numpy as np

PER_FRAME = 3               # pieces that may come within one 80 ms frame
PER_LETTER = 1.5            # how fast the advance grows, until it is what the name is worth
LOOK = 24                   # pieces looked at per reading and frame
MARGIN = 7.0                # a reading so far behind the best (as a logarithm of its odds) is given up
SURE_OF_NOTHING = -1e-3     # logarithm of 99.9 %
_LATIN = re.compile(r"[a-z0-9]")


class Net(Protocol):
    """The recogniser's networks, see recogniser.py. B: readings side by side."""
    pieces: dict[int, str]
    blank: int

    def begin(self) -> tuple[np.ndarray, np.ndarray]: ...
    def text(self, last: list[int], state: np.ndarray) -> tuple[np.ndarray, np.ndarray]: ...     # B x numbers, new state
    def join(self, rows: np.ndarray) -> np.ndarray: ...                                          # B x how likely each piece is


class Tree:
    """Names as a tree of letters, so that it does not matter into which pieces the recogniser cuts them."""

    def __init__(self, worth: Mapping[str, float]):
        """worth: name -> the most it may be favoured by. 3 lets it win against something 20 times as likely."""
        self.next: list[dict[str, int]] = [{}]
        self.path = [""]
        limit, whole = [0.0], [0.0]
        for name, most in worth.items():
            node = 0
            for ch in name.lower():
                if ch not in self.next[node]:
                    self.next[node][ch] = len(self.next)
                    self.next.append({})
                    self.path.append(self.path[node] + ch)
                    limit.append(0.0)
                    whole.append(0.0)
                node = self.next[node][ch]
                limit[node] = max(limit[node], most)
            whole[node] = min(most, PER_LETTER * len(name))
        self.whole = whole                          # above 0: a name ends here
        self.advance = [min(m, PER_LETTER * len(p)) for m, p in zip(limit, self.path)]
        self.kept = [0.0] * len(self.next)          # what stays when the path breaks off here: a shorter name in it
        self.other = [0] * len(self.next)           # where else we may be: in a name that begins inside this path
        index = {p: i for i, p in enumerate(self.path)}
        for i, p in enumerate(self.path):
            for j in range(len(p) - 1, 0, -1):
                if whole[index[p[:j]]] and _ends(p[j - 1], p[j]):
                    self.kept[i] = whole[index[p[:j]]]
                    break
            for j in range(1, len(p)):
                if _begins(p[j - 1], p[j]) and p[j:] in index:
                    self.other[i] = index[p[j:]]
                    break
        self._steps: dict[tuple[int, str, str], tuple[int, float]] = {}

    def step(self, node: int, last: str, piece: str) -> tuple[int, float]:
        """Follow a piece of text. last: the letter before it. Returns the new place and the change of the advance."""
        key = (node, "" if node else last, piece)
        if key not in self._steps:
            self._steps[key] = self._step(*key)
        return self._steps[key]

    def _step(self, node: int, last: str, piece: str) -> tuple[int, float]:
        gain = 0.0
        for ch in piece:
            while True:
                to = self.next[node].get(ch, 0) if node or _begins(last, ch) else 0
                if to:
                    gain += self.advance[to] - self.advance[node]
                    node = to
                    break
                if not node:
                    break
                stays, begins_in = self.kept[node], self.other[node]
                if self.whole[node] and _ends(self.path[node][-1], ch):
                    stays, begins_in = self.whole[node], 0
                gain += stays - self.advance[node] + self.advance[begins_in]
                last, node = self.path[node][-1], begins_in
            last = ch
        return node, gain

    def inside(self, node: int, piece: str) -> int:
        """Follow a piece without ever leaving the tree; 0 when that is not possible (or nothing has begun yet)."""
        for ch in piece if node else piece.lstrip():
            node = self.next[node].get(ch, 0)
            if not node:
                return 0
        return node

    def settle(self, node: int) -> float:
        """The change of the advance when the text ends here."""
        return (self.whole[node] or self.kept[node]) - self.advance[node]


def _begins(last: str, ch: str) -> bool:
    return ch != " " and not (last and _LATIN.match(last) and _LATIN.match(ch))


def _ends(last: str, ch: str) -> bool:
    """Whether a name may end between these letters: not inside an English word, nor before a Thai vowel or tone mark."""
    return not (_LATIN.match(last) and _LATIN.match(ch)) and not ("ะ" <= ch <= "ฺ" or "็" <= ch <= "๎")


class Reading(NamedTuple):
    """One way to understand the sound."""
    pieces: tuple[int, ...]
    odds: tuple[float, ...]         # how likely each piece was, as a logarithm
    score: float                    # the same for the whole reading, with every silence in between
    hint: np.ndarray                # what the network makes of the text so far
    state: np.ndarray
    advance: float = 0.0            # because of names
    node: int = 0                   # where in the tree
    last: str = ""                  # its last letter

    @property
    def total(self) -> float:
        return self.score + self.advance


class Search:
    def __init__(self, net: Net):
        self._net = net
        self._text = {k: t.lower() for k, t in net.pieces.items()}

    def __call__(self, sound: np.ndarray, tree: Tree | None = None, width: int = 4, only: bool = False) -> list[Reading]:
        """The best readings of encoded sound, best first. only: nothing but what stands in the tree, whole."""
        hint, state = self._net.begin()
        readings = [Reading((), (), 0.0, hint, state)]
        for row in sound:
            now, resting = readings, {}
            for step in range(PER_FRAME + 1):
                y = _log_softmax(self._net.join(np.stack([r.hint for r in now]) + row))
                for i, r in enumerate(now):                 # each may stay as it is until the next frame
                    s = r.score + float(y[i, self._net.blank])
                    if r.pieces not in resting or s > resting[r.pieces].score:
                        resting[r.pieces] = r._replace(score=s)
                if step == PER_FRAME:
                    break
                more = self._grow(now, y, max(r.total for r in resting.values()) - MARGIN, tree, only)
                if len(resting) >= width:
                    least = sorted((r.total for r in resting.values()), reverse=True)[width - 1]
                    more = [m for m in more if m[0] > least]
                if not more:
                    break
                more.sort(key=lambda m: -m[0])
                now = self._write(more[:width])
            best = sorted(resting.values(), key=lambda r: -r.total)[:width]
            readings = [r for r in best if r.total > best[0].total - MARGIN]
        if only:
            readings = [r for r in readings if tree.whole[r.node]]
        elif tree:
            readings = [r._replace(advance=r.advance + tree.settle(r.node)) for r in readings]
        return sorted(readings, key=lambda r: -r.total)

    def _grow(self, now: list[Reading], y: np.ndarray, least: float, tree: Tree | None, only: bool) -> list[tuple]:
        """(total, reading, piece, its odds, advance, node) for every next piece that is worth following."""
        out = []
        for i, r in enumerate(now):
            row = y[i]
            if row[self._net.blank] > SURE_OF_NOTHING:
                continue
            for k in np.argpartition(-row, LOOK)[:LOOK].tolist():
                text = self._text.get(k)
                if text is None:
                    continue                                # nothing comes, or a piece without text
                odds, node, gain = float(row[k]), 0, 0.0
                if only:
                    node = tree.inside(r.node, text)
                    if not node and (r.node or text != " "):
                        continue
                elif tree:
                    node, gain = tree.step(r.node, r.last, text)
                total = r.score + odds + r.advance + gain
                if total > least:
                    out.append((total, r, k, odds, r.advance + gain, node))
        return out

    def _write(self, more: list[tuple]) -> list[Reading]:
        """The readings with their new piece, and what the network makes of them."""
        hints, states = self._net.text([k for _, _, k, *_ in more], np.stack([r.state for _, r, *_ in more]))
        return [Reading(r.pieces + (k,), r.odds + (odds,), r.score + odds, hints[i], states[i], advance, node, self._text[k][-1])
                for i, (_, r, k, odds, advance, node) in enumerate(more)]


def _log_softmax(y: np.ndarray) -> np.ndarray:
    top = y.max(-1, keepdims=True)
    return y - top - np.log(np.exp(y - top).sum(-1, keepdims=True))
