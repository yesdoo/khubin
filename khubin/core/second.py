"""The second hearing: what our own recogniser has heard is heard once more by the service that the person has chosen, and its words count.

Everything that the ears report about speech goes through here, in order, and on to the session. While ours is chosen it goes on at once, as if
this were not here. With a service the end of a sentence waits until that has answered, or until it is clear that it will not, and what comes
behind it waits too. The words that are shown while somebody speaks are always ours, and what ours understands by itself ("stop", "ส่งเลย") is
asked of nobody.

Two rules keep the order of things as it is without a service. While a finished sentence waits, the session does nothing and asks nothing
(`waiting`): those words may change everything. And when the person stops us, types something or takes the mouse, whatever waits goes on first,
with our words (`flush`; the session calls it), because they have said it before.

Who wants more silence before a sentence ends has it waited for here too, by the same rules. For the ears it ends as it always did, so a "stop"
after two seconds of silence is a stop, and not the last word of something else. When they go on in time, both parts are one sentence.
"""
from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import quick

if TYPE_CHECKING:
    from .hearing import Hearing
    from .session import Session

PATIENCE = 8.0                  # seconds that a request which runs waits at most for what they are saying: for a service, or for their late end. Hearing gives
                                # up sooner, but whatever goes wrong there, nobody waits longer than this
LONG = 15 * 32_000              # bytes: a longer piece is asked about at its end only, and not at every short silence
AT_ONCE = {"stop", "pause", "no", "mute"}       # words of ours that wait for nothing
USUAL = 0.6                     # seconds of silence after which the ears end a sentence, at the latest
WORDS_COME = 1.5                # seconds from the first sound of a voice until its words are there, also on a slow computer
ENDLESS = 60                    # seconds after which nobody waits for a late end any more: so long only a television goes on
SILENCE = bytes(8000)           # stands for the silence between two parts of a sentence, for the service


class Ours:
    """In the place of a Hearing: nobody listens but we ourselves."""
    elsewhere = False


@dataclass(eq=False)
class Question:
    """A piece of sound for the service, from the beginning of the sentence to one of its silences."""
    n: int                      # which silence, as the ears count them
    own: str
    sound: bytes
    words: str = ""             # what the service has heard; "": our words count
    over: bool = False          # answered, or nobody waits for that any more
    job: asyncio.Task | None = None                     # None: not asked yet, because it is long and they may go on
    late: asyncio.TimerHandle | None = None


@dataclass(eq=False)
class Held:
    """An event on its way to the session."""
    kind: str                   # start | partial | pause | final
    text: str                   # our words
    cut: bool
    at: float                   # when it came
    question: Question | None = None
    open: asyncio.TimerHandle | None = None             # a final after which they may still go on; then it was none
    sound: bytes = b""          # of an open one
    joined: bool = False        # it begins with what was said before such an end

    @property
    def asked(self) -> bool:
        return self.question is not None and not self.question.over


class Second:
    def __init__(self, session: Session, hearing: Hearing | Ours):
        self.hearing, self._session = hearing, session
        self._line: deque[Held] = deque()               # what has not gone on yet, in order
        self._question: Question | None = None          # the last one about the sentence that is being spoken
        self._sound = 0, b""                            # the last that came in this sentence, and for which silence
        self._began = 0.0                               # when they began with it
        self._before: tuple[Held, Held] | None = None   # they have gone on in time: the end that was none, what came after it ...
        self._since = ""                                # ... and our words since then
        self._shown: Held | None = None                 # the first in line, when the bar was last told of it
        self._passing = False                           # the session is at work on something from here

    @property
    def waiting(self) -> bool:
        """They have finished a sentence that the session does not know yet. When it has begun with those words already, it does."""
        known = self._session.begun_early
        return any(h.kind == "final" and not (h.open and known) for h in self._line) or self._before is not None and not known

    def hear(self, kind: str, sound: bytes | None = None, /, *, text: str = "", cut: bool = False, n: int = 0) -> None:
        """An event of the ears: start, partial, pause or final. sound, n: see `tune` in docs/DESIGN.md. Without the sound our words count."""
        s = self._session
        late = s.settings["sentence_end_s"] - USUAL
        if not (self.hearing.elsewhere or late > 0 or self._line or self._question or self._before):
            s.speech(kind, text, cut)
            return
        s.voice()
        h, q, self._question = Held(kind, text.strip(), cut, time.monotonic()), self._question, None
        if kind == "start":
            self._starts(h)
        else:
            if self._line and self._line[-1].kind == "pause":
                self._line.pop()                        # they go on, or this is the end of the same silence
            sound, q = self._whole(h, sound, q)
            self._sound = (n, sound) if sound else self._sound
        at_once = quick.word_for(h.text) in AT_ONCE
        if kind == "final":
            self._before = None
            if late > 0 and h.text and s.mic_on and not (at_once or s.deaf) and h.at - self._began < (PATIENCE if self._holds_up else ENDLESS):
                h.open = asyncio.get_running_loop().call_later(late, self._ends, h)
                h.sound = self._sound[1] if self._sound[0] == n else b""
        if kind in ("pause", "final") and not _plain(h.text) and not s.deaf:
            h.question = self._question = self._about(h, q, sound, n)
        elif kind != "start":
            self._give_up(q)
        if self._line and at_once:
            self.flush()
        self._line.append(h)
        self._go_on()

    def flush(self, cut: bool = False) -> None:
        """Nothing waits any longer: everything goes on now, with our words where the service has not answered yet. Also when there are other ears,
        or another service. cut: they have not said it to its end, so it approves nothing."""
        if self._passing:
            return                                      # it is something they have said that makes the session act: the rest comes after it
        self._look_whether_they_go_on()
        line, self._line = [*self._line], deque()
        if self._before:                                # that end counts now. What they say since then is another sentence, but they have not begun just now
            (end, start), self._before = self._before, None
            end.cut, start.at = end.cut or cut, end.at
            line = [*(h for h in line if not h.joined or h.kind == "final"), end, start, Held("partial", self._since, False, time.monotonic())]
            self._give_up(self._question)               # that one was about both, and so is the sound
            self._question, self._sound = None, (0, b"")
        for h in line:
            if h.open:
                h.open.cancel()
            self._give_up(h.question)
            self._pass_on(h)

    def settle(self) -> None:
        """Nobody goes on with a sentence any more, for instance because the microphone is closed, or another one is open."""
        for h in [h for h in self._line if h.open]:
            self._ends(h)

    def show(self) -> None:
        """The bar shows the words that a service still listens to, until they are settled."""
        self._shown = h = self._line[0] if self._line else None
        if h and h.kind == "final" and h.asked:
            self._session.ui.cast("transcript", text=h.text, final=False, wait=True)

    # ---------------------------------------------------------------- a late end

    def _starts(self, h: Held) -> None:
        """A voice, or a noise. When the sentence before is still open, its rest has to come soon."""
        if self._before:
            self.flush()                                # the ears have forgotten to tell its end
        if len(self._line) > 1 and self._line[-2].open:
            self._line.pop()                            # that one was a noise
        self._sound = 0, b""
        if self._line and (end := self._line[-1]).open:
            most = end.at + self._session.settings["sentence_end_s"] - USUAL + WORDS_COME       # however many noises come
            left = max(end.open.when(), min(h.at + WORDS_COME, most)) - h.at
            end.open.cancel()
            end.open = asyncio.get_running_loop().call_later(left, self._ends, end)
        else:
            self._began = h.at

    @property
    def _holds_up(self) -> bool:
        """Something runs that does not know what they are saying, and stands still for it."""
        return self._session.busy and not self._session.begun_early

    def _long_enough(self, end: Held) -> None:
        """They go on and on, or a television does. What runs has to know by now what they have said until that end."""
        if self._before and self._before[0] is end and self._holds_up:
            self.flush()

    def _ends(self, h: Held) -> None:
        """They have not gone on."""
        h.open.cancel()
        h.open = None
        self._ask_about(h)
        self._go_on()

    def _look_whether_they_go_on(self) -> None:
        """A voice behind an open end: from now on that is no end, unless `flush` makes it one."""
        if len(self._line) > 1 and self._line[-2].open:
            start, end = self._line.pop(), self._line.pop()
            end.open.cancel()
            end.open, self._before, self._since = None, (end, start), ""
            asyncio.get_running_loop().call_later(max(0, self._began + PATIENCE - time.monotonic()), self._long_enough, end)

    def _whole(self, h: Held, sound: bytes | None, q: Question | None) -> tuple[bytes | None, Question | None]:
        """When they have gone on before their sentence had ended, this is the rest of it. But a word that waits for nothing never is: then the end was one."""
        self._look_whether_they_go_on()
        if not self._before:
            return sound, q
        end = self._before[0]
        if not h.text:                                  # it was only a noise
            h.text, h.cut = end.text, end.cut
            return end.sound, end.question
        if quick.word_for(h.text) in AT_ONCE:
            self._since = ""
            self.flush(cut=True)                        # "ส่งเลย ... เดี๋ยว" is no yes
            return sound, q
        self._give_up(end.question)
        self._since, h.text, h.cut, h.joined = h.text, f"{end.text} {h.text}", h.cut or end.cut, True
        return end.sound + SILENCE + sound if end.sound and sound else None, q

    # ---------------------------------------------------------------- the service

    def _about(self, h: Held, q: Question | None, sound: bytes | None, n: int) -> Question:
        """The question that decides on the words of this pause or end: the last one, when nothing new was said since."""
        if not q or q.n != n and q.own != h.text:
            self._give_up(q)
            q = Question(n, h.text, sound or b"")
        h.question = q
        self._ask_about(h)
        return q

    def _ask_about(self, h: Held) -> None:
        q = h.question
        if not q or q.job or q.over:
            return
        if not (q.sound and self.hearing.elsewhere):
            self._give_up(q)
        elif h.kind == "final" and not h.open or len(q.sound) <= LONG:
            q.job = asyncio.create_task(self._ask(q), name="second")
            q.late = asyncio.get_running_loop().call_later(PATIENCE, self._too_late, q)

    async def _ask(self, q: Question) -> None:
        words = None
        try:
            words = await self.hearing.ask(q.sound, q.own)
        except Exception as e:
            self._session.trace(f"the second hearing failed: {type(e).__name__}")       # not the text: what they said may stand in it
        finally:
            self._answered(q, words)

    def _too_late(self, q: Question) -> None:
        q.job.cancel()
        self._answered(q, None)

    def _answered(self, q: Question, words: str | None) -> None:
        if not q.over:
            q.late.cancel()
            q.over, q.sound, q.words = True, b"", words or ""
            if quick.word_for(q.words) in AT_ONCE:
                self.settle()                           # that is no sentence with a rest, whoever has heard it
            self._go_on()

    @staticmethod
    def _give_up(q: Question | None) -> None:
        """Nobody waits for the answer any more. Our words count, also for the end of the same silence."""
        if q and not q.over:
            q.over, q.sound = True, b""
            if q.job:
                q.job.cancel()
                q.late.cancel()

    # ---------------------------------------------------------------- the session

    def _go_on(self) -> None:
        """Pass on the first in line when its words are settled, and the next one a moment later: a question on the screen that the first has made void
        must be gone before a "yes" arrives."""
        if self._line and not (self._line[0].asked or self._line[0].open):
            self._pass_on(self._line.popleft())
            if self._line:
                asyncio.get_running_loop().call_soon(self._go_on)
        if self._line and self._line[0] is not self._shown:
            self.show()

    def _pass_on(self, h: Held) -> None:
        words = h.question.words if h.question else ""
        own = h.text if words and quick.plain(words) != quick.plain(h.text) else ""
        self._passing = True
        try:
            self._session.speech(h.kind, words or h.text, h.cut, own, h.at)
        except Exception as e:                          # whatever it was about: the next word may be "stop"
            self._session.trace(f"passing on what was heard failed: {type(e).__name__}")
        finally:
            self._passing = False


def _plain(text: str) -> bool:
    """Nothing, or something that we understand by ourselves. But not "open <a program>": with names a better recogniser helps most."""
    q = quick.match(text)
    return not text or quick.word_for(text) is not None or quick.depends_on_program(text) or q is not None and not q.maybe
