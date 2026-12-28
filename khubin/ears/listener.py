"""Cuts the sound into utterances, and tells while somebody speaks what has been said so far.

    speech_start          somebody has begun to speak
    partial {text}        the words so far; each replaces the one before
    pause {text, n}       a short silence: they may go on
    final {text, n}       a long silence: this is what was said

`n` is the number of that silence, and no other has it: a final that ends the silence of the pause before has the same one. The first
that is told of a silence brings the sound of the whole utterance along, when somebody wants it (`tune`).

Time is counted in sound, not on the clock: when the network from a phone stutters, nobody has fallen silent.

The recogniser takes a whole piece of sound at once and needs about a tenth of a second for it, so it simply gets
everything said so far again and again. It works in a thread of its own (service.py): `job` hands out what to listen to
next, and `done` takes the words. As soon as a silence begins the words are fetched ahead of time, so that they are
there when the silence has lasted long enough.
"""
from __future__ import annotations

import collections
import itertools
import math
import threading
from typing import Callable, NamedTuple, Protocol

import numpy as np

from khubin.core import quick

from .voice import FRAME, Shout

MS = 1000 * FRAME / 16000           # 32 ms a frame; everything below is counted in frames

START, SURELY = 2, 3                # speech that it takes to begin to listen, and to say that somebody speaks; how sure it has to be: Sense
BEFORE = 13                         # kept from before that: soft consonants come first
FIRST = 8                           # speech before the first words are fetched
OFTEN, OFTEN_UNTIL = 5, 32          # in the first second again after so many ("stop!" must not wait) ...
EVERY, RARELY = 8, 32               # ... later, and at most while nothing but noise comes out
LOOK_AHEAD, HUSH = 2, 0.15          # silence after which the words for the pause and the end are fetched; one frame ...
                                    # ... is enough when it is as silent as this
PAUSE, FINAL = 8, 19                # 256 ms and 608 ms; `tune` can change the second one
SETTLE_FROM, SETTLE_AT = 250, 500   # an open piece longer than 8 s is cut at a silence, at 16 s where it is quietest
GAP = 5                             # what counts as such a silence
LONGEST = 1900                      # after a minute without a long silence, a short one ends the utterance
LATELY, SUDDEN = 12, 4              # somebody is as loud as the loudest of so many frames; what comes within so many comes suddenly
WHOLE = 30                          # speech in a sentence that shows how loud somebody speaks: a shout does not


class Sense(NamedTuple):
    """How readily a sound is taken for a voice, and a voice for that of whoever speaks to us. The numbers are measured, see docs/DESIGN.md."""
    speech: float = 0.35            # how sure the voice detector has to be to begin to listen ...
    sure: float = 0.5               # ... and to say that somebody speaks: a short "stop!" is easily overheard, noise is not
    quieter: float = math.inf       # decibels: who is so much quieter than the one who speaks, or spoke last, is somebody else ...
    louder: float = math.inf        # ... and who is so much louder than all that was said before begins a sentence of their own


SENSES = {
    "low": Sense(quieter=14, louder=7),         # a room with a television, or with other people in it
    "normal": Sense(),
    "high": Sense(speech=0.12, sure=0.3),       # a quiet voice, or one from the other end of the room
}


class Words(NamedTuple):
    """What the recogniser made of a job: the words of its first piece when it had a cut, and of the rest."""
    text: str
    settled: str = ""


class Job(NamedTuple):
    utterance: Utterance
    still: bool                     # they have stopped speaking, for a moment or for good
    silence: int                    # the number of that silence, or of the last one
    sound: np.ndarray
    cut: int                        # samples at the beginning that become a settled piece; 0: none


class Voice(Protocol):
    def __call__(self, frame: np.ndarray) -> float: ...
    def forget(self) -> None: ...


class Utterance:
    def __init__(self, before: list[tuple[np.ndarray, float]], sure: float, silence: int, loud: float, shout: bool = False):
        self.shout = shout                              # perhaps only a noise: it counts if it is a word for "stop"
        self.frames = [f for f, _ in before]            # the open piece: what is listened to again and again
        self.voiced = [p for _, p in before]            # how much like speech each of its frames is
        self.settled = ""                               # the words of the pieces before it
        self.away: list[np.ndarray] | None = []         # and their frames, for whoever wants all of the sound; None: they are gone
        self.length = 0                                 # frames since the beginning was noticed
        self.quiet = 0                                  # frames since the last speech
        self.loud = collections.deque([loud], SUDDEN + 1)   # how loud they have been until now, and until a moment ago
        self.silence = silence                          # number of the present silence; a new one when they go on ...
        self.asked = False                              # ... after the words have been asked for
        self.words: str | None = None                   # everything said up to the present silence, once known
        self.want = ""                                  # what the recogniser should do next: "live", "still" or nothing
        self.next_live, self.pace = FIRST - START, OFTEN
        self.sure = sum(p >= sure for p in self.voiced)
        self.begun = False                              # speech_start has been told
        self.paused_in = -1                             # the last silence a pause has been told for
        self.told = ""                                  # the last words told
        self.over = self.void = False                   # nothing more is said; and nothing of it counts
        self.cut = False                                # the sound broke off: nobody knows what else they said

    @property
    def idle(self) -> int:
        """Silence at its end that the recogniser does not get: with more than FINAL behind it, a short word is no command to it any more."""
        return max(0, self.quiet - FINAL)


class Listener:
    def __init__(self, voice: Voice, tell: Callable[..., None], wake: Callable[[bool], None] = lambda _urgent: None):
        """wake: there is a job. Urgent: more than one that was begun while they were still speaking."""
        self._voice, self._tell, self._wake = voice, tell, wake
        self._lock = threading.RLock()
        self._line: collections.deque[Utterance] = collections.deque()  # not told to the end yet, in order
        self._now: Utterance | None = None                              # the one that is being spoken
        self._rest = np.zeros(0, np.float32)                            # less than a frame
        self._before: collections.deque[tuple[np.ndarray, float]] = collections.deque(maxlen=BEFORE + Shout.LONGEST)
        self._shout = Shout()
        self._run = 0                                                   # speech in a row
        self._ignore = 0                                                # after `cancel`: silence still to wait for
        self._lately = collections.deque([-math.inf] * LATELY, LATELY)  # how loud it was
        self._who = -math.inf                                           # how loud the one is who said the last whole sentence ...
        self._off = False                                               # ... and that is to be forgotten: another microphone may come
        self._silences = itertools.count(1)
        self._final, self._sense, self._keep = FINAL, SENSES["normal"], False           # see `tune`

    def tune(self, end_ms: float, sense: str, sound: bool) -> None:
        """How much silence ends a sentence, how readily something is taken for a voice (see SENSES), and whether the sound is wanted too."""
        with self._lock:
            self._final, self._sense, self._keep = math.ceil(end_ms / MS), SENSES[sense], sound

    # ---------------------------------------------------------------- sound comes in

    def feed(self, sound: np.ndarray) -> None:
        """Any amount of 16 kHz mono sound, -1 to 1."""
        with self._lock:
            sound = np.concatenate([self._rest, sound])
            whole = len(sound) // FRAME * FRAME
            for i in range(0, whole, FRAME):
                self._frame(sound[i:i + FRAME])
            self._rest = sound[whole:]

    def _frame(self, f: np.ndarray) -> None:
        p, shouted, s = self._voice(f), self._shout(f), self._sense
        self._lately.append(self._shout.db)
        if self._now and p >= s.speech and not self._speaks(self._now):
            p = 0.0
        self._before.append((f, p))
        u = self._now
        if self._ignore:
            self._ignore = PAUSE if p >= s.speech else self._ignore - 1
            if not self._ignore:
                self._keep_before(PAUSE)
        elif u is None:
            self._run = self._run + 1 if p >= s.speech else 0
            if self._run >= START:
                # In a shouted "หยุดก่อน" the detector may only notice the second word.
                shout = self._shout.going_on if self._shout.going_on <= Shout.LONGEST else 0
                back = max(BEFORE + START, BEFORE // 2 + shout)
                self._now = Utterance(list(self._before)[-back:], s.sure, next(self._silences), self._lately[-1])
                self._line.append(self._now)
                self._advance()
            elif shouted:
                u = Utterance(list(self._before)[-BEFORE // 2 - shouted:], s.sure, next(self._silences), max(self._lately), shout=True)
                self._line.append(u)
                self._end(u)
        else:
            self._shout.forget()
            u.frames.append(f)
            u.voiced.append(p)
            u.length += 1
            u.sure += p >= s.sure
            if u.sure == SURELY:
                self._advance()
            if p >= s.speech:
                self._goes_on(u)
            else:
                self._is_quiet(u, p < HUSH)

    def _speaks(self, u: Utterance) -> bool:
        """Is this voice to be listened to? The detector does not tell a television from somebody at the microphone, but who speaks to us is louder."""
        if max(self._lately) < u.loud[-1] - self._sense.quieter:
            return False
        u.loud.append(max(u.loud[-1], self._lately[-1]))
        if u.length > BEFORE and u.loud[-1] > u.loud[0] + self._sense.louder:
            # Somebody speaks up over it: they begin with this frame. Or it was only a bang, and then nothing of what was said before may be lost.
            u.loud.append(u.loud[0])                    # as loud as it was until then
            u.cut = True
            (self._over if self._counts(u) else self._drop)(u)
            self._now, self._run = None, START - 1
            self._keep_before(BEFORE // 2)
        return True

    def _goes_on(self, u: Utterance) -> None:
        if u.asked:                                     # what was fetched for the silence is out of date
            u.silence = next(self._silences)
            u.words, u.want, u.asked = None, "", False
        u.quiet = 0
        if u.length >= u.next_live:
            u.want, u.next_live = "live", u.length + u.pace
            self._wake(False)

    def _is_quiet(self, u: Utterance, hush: bool) -> None:
        u.quiet += 1
        if not u.asked and (hush or u.quiet >= LOOK_AHEAD):
            self._ask(u)
        if u.quiet >= self._final or u.length > LONGEST and u.quiet >= GAP:
            self._end(u)
        elif u.quiet == PAUSE:
            self._advance()

    def _ask(self, u: Utterance) -> None:
        u.want, u.asked = "still", True
        self._wake(True)

    def _end(self, u: Utterance) -> None:
        self._over(u)
        self._now, self._run = None, 0
        self._keep_before(u.quiet)
        self._advance()

    def _over(self, u: Utterance) -> None:
        u.over = True
        if not (u.asked or u.void):
            self._ask(u)

    def _keep_before(self, frames: int) -> None:
        """The silence at the end may already hold the soft beginning of the next sentence; the words before it must
        not be heard again."""
        for _ in range(len(self._before) - frames):
            self._before.popleft()

    # ---------------------------------------------------------------- the sound ends

    def finish(self) -> None:
        """The microphone was switched off: what has been said until now counts."""
        with self._lock:
            if self._now:
                self._now.frames.append(self._rest)
                self._now.voiced.append(1.0)
                self._end(self._now)
            self._off = True
            self._clear()

    def cancel(self) -> None:
        """Forget what is being said, and the rest of that sentence too."""
        with self._lock:
            speaking = self._now is not None
            for u in self._line:
                self._drop(u)
            self._clear()
            self._ignore = PAUSE if speaking else 0

    def cut_off(self) -> None:
        """The microphone is gone. Half a sentence is no request, unless somebody has begun to work on it."""
        with self._lock:
            if self._now:
                self._now.cut = True
                if self._now.paused_in < 0:
                    self._drop(self._now)
            self.finish()

    def _drop(self, u: Utterance) -> None:
        u.over = u.void = True
        u.words, u.want = "", ""

    def _clear(self) -> None:
        self._now, self._run, self._ignore = None, 0, 0
        self._rest = np.zeros(0, np.float32)
        self._before.clear()
        self._voice.forget()
        self._shout.forget()
        self._advance()

    # ---------------------------------------------------------------- the recogniser's side

    def job(self) -> Job | None:
        """What to listen to next. One at a time: the next only after `done`."""
        with self._lock:
            u = next((u for u in self._line if u.want), None)
            if u is None:
                return None
            still, u.want = u.want == "still", ""
            n = len(u.frames) - u.idle
            return Job(u, still, u.silence, np.concatenate(u.frames[:n]), _where_to_cut(u, n, self._sense.speech) * FRAME)

    def done(self, job: Job, words: Words, seconds: float = 0.0) -> None:
        """The words for `job`, and how long it took to find them."""
        with self._lock:
            u = job.utterance
            if u.void:
                return                                  # cancelled in the meantime
            if job.cut:
                u.settled = _join(u.settled, words.settled)
                self._put_away(u, job.cut // FRAME)
            text = _join(u.settled, words.text)
            if not job.still:
                self._pace(u, bool(text), seconds)
            elif job.silence == u.silence:
                u.words = text
            if text and text != u.told and not u.over and u.quiet < PAUSE and u is self._line[0] and self._counts(u, text):
                self._begin(u)
                u.told = text
                self._tell("partial", text=text)
            self._advance()

    def _pace(self, u: Utterance, any_words: bool, seconds: float) -> None:
        """When to listen again while they go on speaking."""
        if any_words:
            u.pace = OFTEN if u.length < OFTEN_UNTIL else EVERY
        else:
            u.pace = min(RARELY, u.pace * 2)            # music or noise: not worth much work
            if len(u.frames) > SETTLE_FROM // 2:
                self._put_away(u, len(u.frames) - u.idle - 3 * BEFORE)
        # At most half of the time goes into this: a busy computer needs it for the person's own programs.
        u.next_live = max(u.next_live, u.length + round(seconds * 1000 / MS))

    def _put_away(self, u: Utterance, n: int) -> None:
        """These frames are not listened to again. What comes before the first word is noise, and nobody wants that."""
        if (u.settled or u.told) and u.away is not None:
            u.away = u.away + u.frames[:n] if self._keep and len(u.away) < 2 * LONGEST else None        # so long only a radio goes on
        del u.frames[:n], u.voiced[:n]

    # ---------------------------------------------------------------- telling, strictly in order

    def _advance(self) -> None:
        """Tell what has become due. Only the first in line is told; the next has to wait for that one's final."""
        while self._line:
            u = self._line[0]
            if u.sure >= SURELY and not u.void and self._counts(u):
                self._begin(u)
            if u.words is None:
                return
            # When somebody already works on a sentence, it cannot turn out to have been nothing.
            text = u.words or (u.told if u.paused_in >= 0 and not u.void else "")
            if not self._counts(u, text):
                text = ""
            if u.over:
                self._line.popleft()
                if text and u.sure >= WHOLE:
                    self._who = u.loud[-1]
                if text or u.told:
                    self._begin(u)
                    self._tell("final", self._sound(u, text), text=text, n=u.silence, **({"cut": True} if u.cut and text else {}))
                continue
            if text and u.quiet >= PAUSE and u.paused_in != u.silence:
                self._begin(u)
                self._tell("pause", self._sound(u, text), text=text, n=u.silence)
                u.paused_in, u.told = u.silence, text
            return
        if self._off:
            self._who, self._off = -math.inf, False

    def _counts(self, u: Utterance, text: str = "") -> bool:
        """Not when it is somebody else, so much quieter than whoever spoke last. But a "stop" counts from everybody."""
        return u.loud[-1] >= self._who - self._sense.quieter or quick.word_for(text) == "stop"

    def _begin(self, u: Utterance) -> None:
        if not u.begun:
            u.begun = True
            self._tell("speech_start")

    def _sound(self, u: Utterance, text: str) -> np.ndarray | None:
        """All of it, with as much silence at the end as a pause has. None when nobody wants it, or has it already for this silence."""
        if not (self._keep and text and u.paused_in != u.silence) or u.away is None:
            return None
        sound = np.concatenate([*u.away, *u.frames])
        silence = u.quiet * FRAME + len(sound) % FRAME
        return sound[:len(sound) - max(0, silence - PAUSE * FRAME)]


def _join(a: str, b: str) -> str:
    return f"{a} {b}" if a and b else a or b


def _where_to_cut(u: Utterance, n: int, speech: float) -> int:
    """A long open piece takes too long to listen to again and again. Returns after how many of its n frames it can be cut in
    two: in the middle of its longest silence, so that no word is hurt. 0: it stays whole."""
    if n <= SETTLE_FROM:
        return 0
    first, last = SETTLE_FROM // 3, n - SETTLE_FROM // 5
    best, begin = (0, 0), None                          # (length, middle)
    for i in range(first, last + 1):
        if i < last and u.voiced[i] < speech:
            begin = i if begin is None else begin
        elif begin is not None:
            best, begin = max(best, (i - begin, (i + begin) // 2)), None
    if best[0] >= GAP:
        return best[1]
    if n < SETTLE_AT:
        return 0
    loud = [float(np.abs(f).mean()) for f in u.frames[first:last]]
    return first + min(range(1, len(loud) - 1), key=lambda i: loud[i - 1] + loud[i] + loud[i + 1])
