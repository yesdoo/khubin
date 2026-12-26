"""What was said: the recogniser, the names and commands it should know, and the spelling, put together."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from tandem.core import quick

from . import names
from .listener import Job, Words
from .recogniser import RATE, Recogniser
from .search import Reading, Search, Tree
from .spelling import Spelling, without_hesitation

NAME_WORTH, ACTION_WORTH = 5.0, 2.5         # see Tree: measured to help names without putting them into other words
STILL_WIDTH, LIVE_WIDTH = 4, 2              # readings followed side by side: in a silence, and while they speak
# The odds of a reading, as a logarithm and per piece of text. People speaking to the microphone reach -0.2, 99 of 100
# sentences more than -0.8. Noise and voices in the next room, when they get this far at all, stay below this.
GUESSING = -1.4

# An utterance as short as this may be a command on its own. Then the recogniser is asked a second question: which
# command would it be, if it had to be one? That answer is taken when it is not much less likely than the free one:
# "ทรงเลย" was "ส่งเลย", "counsel" was "cancel". How much less, as a logarithm of the odds, depends on what a mistake
# costs, and on the length of the command: any click resembles "ไม่" or "ได้". Stopping for nothing is harmless; a "yes"
# nobody has said is not, so short words for yes and for going on have to be heard without help.
COMMAND_SECONDS, COMMAND_WIDTH, SLOWER = 2.2, 6, 0.9
# Lists of core/quick.py: help, from how many letters on (tone marks and vowels count), help for shorter ones
_HELP = (("STOP", 6.5, 5, 2.0), ("NO", 6.0, 5, 1.5), ("PAUSE", 6.0, 5, 1.5), ("MUTE", 4.0, 5, 0), ("CLEAR", 4.0, 5, 0), ("RESUME", 4.5, 5, 0),
         ("YES", 3.5, 6, 0))
_HELP_OTHERS = 5.0, 5                       # "เลื่อนลง", "new tab"; but "ว่าง" must not become "วาง", which pastes something
_CLEAR_ENOUGH = {"หยุด": 6.5, "stop": 6.5, "wait": 6.0}       # short, but unlike any noise
_POLITE = ("ครับ", "ค่ะ", "นะ")
_SHOUTED = 4                                # letters: shorter words for stop ("พอ") are found in the noise of a keyboard


def _commands() -> dict[str, float]:
    """Every command that needs no AI and may be helped -> how much."""
    out: dict[str, float] = dict(_CLEAR_ENOUGH)
    for kind, long, letters, short in _HELP:
        for w in getattr(quick, kind):
            if help_ := long if len(w) >= letters else short:
                out.setdefault(w, help_)
    out.update({w + end: help_ for w, help_ in out.items() if w[-1] >= "ก" for end in _POLITE})
    help_, letters = _HELP_OTHERS
    for words, *_ in quick._TABLE:
        out.update({w: help_ for w in words if len(w) >= letters and w not in out})
    return out


class Hearing:
    def __init__(self, folder: Path, threads: int, installed: list[str] = ()):
        """installed: the programs on this computer, as they call themselves."""
        self._net = Recogniser(folder, threads)
        self._search = Search(self._net)
        known = names.built_in()
        self._names = Tree({**dict.fromkeys(names.ACTIONS, ACTION_WORTH), **dict.fromkeys(installed, NAME_WORTH), **dict.fromkeys(known, NAME_WORTH)})
        self._help = _commands()
        self._commands = Tree(self._help)
        self._shouts = Tree({w: 1.0 for w in quick.STOP if len(w) >= _SHOUTED})
        self._spell = Spelling({**{n: [] for n in (*names.ACTIONS, *installed)}, **known}, names.EVERYDAY | set(names.ACTIONS))

    def break_off(self) -> None:
        self._net.break_off()

    def words(self, job: Job) -> Words:
        self._net.ready()
        if job.utterance.shout:
            return Words(self._shouted(self._net.encode(job.sound)))
        settled = self._listen(job.sound[:job.cut], True, False) if job.cut else ""
        whole = not job.cut and not job.utterance.settled
        return Words(self._listen(job.sound[job.cut:], job.still, whole), settled)

    def _listen(self, sound: np.ndarray, still: bool, whole: bool) -> str:
        rows = self._net.encode(sound)
        readings = self._search(rows, self._names, STILL_WIDTH if still else LIVE_WIDTH)
        best = readings[0]
        if whole and len(sound) <= COMMAND_SECONDS * RATE:
            # While they speak it may still become another word, so it gets less help.
            if command := self._command(rows, readings, self._commands, 1 if still else 0.3):
                return command
            if still and (command := self._second_look(sound)):
                return command
        return self._write(best) if self._is_sure(best) else ""

    @staticmethod
    def _is_sure(r: Reading) -> bool:
        return r.score >= GUESSING * len(r.pieces)

    def _command(self, rows: np.ndarray, readings: list[Reading], commands: Tree, share: float) -> str:
        """The command this may be, compared with what it may be when anything is possible."""
        found = self._search(rows, commands, COMMAND_WIDTH, only=True)
        if not found:
            return ""
        text = "".join(self._net.pieces[k] for k in found[0].pieces).strip()
        behind = max(r.score for r in readings) - found[0].score
        return text if behind <= self._help[text.lower()] * share else ""

    def _second_look(self, sound: np.ndarray) -> str:
        """The same a little slower: short words that were unclear the first time are often clear then."""
        slower = np.interp(np.arange(0, len(sound) - 1, SLOWER), np.arange(len(sound)), sound).astype(np.float32)
        rows = self._net.encode(slower)
        return self._command(rows, self._search(rows, None, LIVE_WIDTH), self._commands, 1)

    def _shouted(self, rows: np.ndarray) -> str:
        """A loud sound that the voice detector took for noise: it has to be a command and nothing else. Coughs are often
        read as "ครับ" and "ค่ะ", so short words are not enough here, least of all for a yes."""
        readings = self._search(rows, None, LIVE_WIDTH)
        if command := self._command(rows, readings, self._shouts, 1):
            return command
        best, text = readings[0], self._write(readings[0])
        kind = quick.word_for(text)
        shortest = _SHOUTED if kind in ("stop", "no", "pause") else _SHOUTED + 1
        return text if kind and len(text) >= shortest and self._is_sure(best) else ""

    def _write(self, r: Reading) -> str:
        pieces = [self._net.pieces[k] for k in r.pieces]
        return self._spell("".join(without_hesitation(pieces)))
