"""The second hearing: what our own recogniser has heard is heard once more by the service that the person has chosen, and its words count.

Everything that the ears report about speech goes through here, in order, and on to the session. While ours is chosen it goes on at once, as if
this were not here. With a service the end of a sentence waits until that has answered, or until it is clear that it will not, and what comes
behind it waits too. The words that are shown while somebody speaks are always ours, and what ours understands by itself ("stop", "ส่งเลย") is
asked of nobody.

Two rules keep the order of things as it is without a service. While a finished sentence waits, the session does nothing and asks nothing
(`waiting`): those words may change everything. And when the person stops us, types something or takes the mouse, whatever waits goes on first,
with our words (`flush`; the session calls it), because they have said it before.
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

PATIENCE = 8.0                  # seconds for one question. Hearing gives up sooner, but whatever goes wrong there, nobody waits longer than this
LONG = 15 * 32_000              # bytes: a longer piece is asked about at its end only, and not at every short silence
AT_ONCE = {"stop", "pause", "no", "mute"}       # words of ours that wait for nothing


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

    @property
    def waits(self) -> bool:
        return self.question is not None and not self.question.over


class Second:
    def __init__(self, session: Session, hearing: Hearing | Ours):
        self.hearing, self._session = hearing, session
        self._line: deque[Held] = deque()               # what has not gone on yet, in order
        self._question: Question | None = None          # the last one about the sentence that is being spoken
        self._shown: Held | None = None                 # the first in line, when the bar was last told of it
        self._passing = False                           # the session is at work on something from here

    @property
    def waiting(self) -> bool:
        """They have finished a sentence that the session does not know yet."""
        return any(h.kind == "final" for h in self._line)

    def hear(self, kind: str, sound: bytes | None = None, /, *, text: str = "", cut: bool = False, n: int = 0) -> None:
        """An event of the ears: start, partial, pause or final. sound, n: see `tune` in docs/DESIGN.md. Without the sound our words count."""
        if not (self.hearing.elsewhere or self._line or self._question):
            self._session.speech(kind, text, cut)
            return
        self._session.voice()
        h, q, self._question = Held(kind, text.strip(), cut, time.monotonic()), self._question, None
        if kind != "start" and self._line and self._line[-1].kind == "pause":
            self._line.pop()                            # they go on, or this is the end of the same silence
        if kind in ("pause", "final") and not _plain(h.text) and not self._session.deaf:
            h.question = self._question = self._about(h, q, sound, n)
        elif kind != "start":
            self._give_up(q)
        if self._line and quick.word_for(h.text) in AT_ONCE:
            self.flush()
        self._line.append(h)
        self._go_on()

    def flush(self) -> None:
        """Nothing waits any longer: everything goes on now, with our words where the service has not answered yet. Also when there are other ears,
        or another service."""
        if self._passing:
            return                                      # it is something they have said that makes the session act: the rest comes after it
        line, self._line = self._line, deque()
        for h in line:
            self._give_up(h.question)
            self._pass_on(h)

    def show(self) -> None:
        """The bar shows the words that a service still listens to, until they are settled."""
        self._shown = h = self._line[0] if self._line else None
        if h and h.kind == "final" and h.waits:
            self._session.ui.cast("transcript", text=h.text, final=False, wait=True)

    # ---------------------------------------------------------------- the service

    def _about(self, h: Held, q: Question | None, sound: bytes | None, n: int) -> Question:
        """The question that decides on the words of this pause or end: the last one, when nothing new was said since."""
        if not q or q.n != n and q.own != h.text:
            self._give_up(q)
            q = Question(n, h.text, sound or b"")
        if not q.job and not (q.sound and self.hearing.elsewhere):
            self._give_up(q)
        elif not q.job and (h.kind == "final" or len(q.sound) <= LONG):
            q.job = asyncio.create_task(self._ask(q), name="second")
            q.late = asyncio.get_running_loop().call_later(PATIENCE, self._too_late, q)
        return q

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
        if self._line and not self._line[0].waits:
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
