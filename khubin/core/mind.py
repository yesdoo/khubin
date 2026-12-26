"""Two Claude sessions that act as one: the one in use, and a warm one ready to take over.

Measured on the target: about one request in a hundred hangs for minutes, and now and
then one takes ten seconds instead of one and a half. Nobody waits that long for a
mouse click. So when the session in use has said nothing after a few seconds, the
spare is asked the same thing, and whoever answers first carries on.

The same spare takes over when the session in use has died or has grown too long.
A spare knows nothing of what was said before, so it always gets the full text.
"""
from __future__ import annotations

import asyncio
import time
from typing import AsyncIterator, Callable, Sequence

from .brain import Brain, BrainError, Usage

SECOND_ASK = 4.0            # seconds of silence before the spare is asked too
GIVE_UP = 45.0              # seconds of silence from both
MOST_PICTURES = 45          # then a fresh session takes over: long ones answer slower and cost more of the plan
MOST_TOKENS = 140_000
STALE = 45 * 60             # a session unused for this long has lost its cached start anyway


class Mind:
    def __init__(self, make: Callable[[], Brain], *, second_ask: float = SECOND_ASK, give_up: float = GIVE_UP,
                 on_slow: Callable[[], None] | None = None, on_log: Callable[[str], None] | None = None):
        self._make = make
        self.second_ask, self.give_up = second_ask, give_up
        self.on_slow, self.on_log = on_slow, on_log
        self._main: Brain | None = None
        self._spare: Brain | None = None
        self._making: asyncio.Task | None = None
        self._starting = asyncio.Lock()
        self._closed = False
        self._chores: set[asyncio.Task] = set()
        self.fresh = True               # the session in use has not been asked anything yet
        self.cut_short = False          # the last answer ended in the middle, perhaps in the middle of a line
        self.switches = 0               # how often the spare had to step in

    # ---- sessions

    async def start(self) -> None:
        """Have a session ready. Raises BrainError when there is no way to get one."""
        async with self._starting:      # the bar opens and a request comes in: both want one, only one may be made
            if _good(self._main):
                return
            brain = await self._take_spare()
            if self._closed or _good(self._main):       # meanwhile the spare has won a question and is in use
                self._later(brain.close())
                return
            old, self._main, self.fresh = self._main, brain, True
            if old:
                self._later(old.close())
            self._prepare_spare()

    async def _take_spare(self) -> Brain:
        if self._making:
            await asyncio.wait([self._making])
        spare, self._spare = self._spare, None
        if _good(spare):
            return spare
        if spare:
            self._later(spare.close())
        brain = self._make()
        await brain.start()
        return brain

    def _prepare_spare(self) -> None:
        if self._spare or self._making or self._closed:
            return

        async def go():
            try:
                brain = self._make()
                await brain.start()
                self._spare = brain
            except BrainError as e:
                self._log(f"no spare session: {e.code} {e}")
            finally:
                self._making = None

        self._making = asyncio.create_task(go(), name="mind-spare")

    def _later(self, coro) -> None:
        """Do something in the background without losing track of it."""
        t = asyncio.create_task(coro)
        self._chores.add(t)
        t.add_done_callback(self._chores.discard)

    def _log(self, text: str) -> None:
        if self.on_log:
            self.on_log(text)

    @property
    def usage(self) -> Usage:
        return self._main.usage if self._main else Usage()

    def _worn_out(self) -> bool:
        b = self._main
        return not _good(b) or b.usage.pictures >= MOST_PICTURES or b.usage.tokens >= getattr(b, "most_tokens", MOST_TOKENS)

    async def wake(self) -> None:
        """The person is about to ask something: a brain that has let its line or its cache go cold can get ready."""
        if _good(self._main) and (wake := getattr(self._main, "wake", None)):
            await wake()

    async def renew(self) -> None:
        """Forget the conversation: the next question goes to a fresh session."""
        old, self._main = self._main, None
        if old:
            self._later(old.close())
        await self.start()

    # ---- asking

    async def ask(self, short: Callable[[], str], full: Callable[[], str], pictures: Sequence[bytes] = ()) -> AsyncIterator[str]:
        """Yield the answer as it is written.

        short: the text for a session that has followed the conversation
        full:  the text for one that has not
        """
        if self._worn_out():
            await self.renew()
        if not (main := self._main):            # closed while we waited: the session has another mind by now, and asks that one
            return
        self.cut_short = self._closed
        text = full() if self.fresh else short()
        self._prepare_spare()

        heard: asyncio.Queue = asyncio.Queue()
        pumps: dict[Brain, asyncio.Task] = {}

        async def pump(b: Brain, t: str):
            try:
                async for piece in b.ask(t, pictures):
                    if piece:
                        heard.put_nowait((b, "piece", piece))
                heard.put_nowait((b, "end", None))
            except BrainError as e:
                heard.put_nowait((b, "error", e))

        asked: list[Brain] = []

        def put_to(b: Brain, t: str):
            asked.append(b)
            pumps[b] = asyncio.create_task(pump(b, t), name="mind-ask")

        async def call_second() -> None:
            if second := await self._second():
                put_to(second, full())
            else:
                heard.put_nowait((None, "nobody", None))

        calling: asyncio.Task | None = None     # a task of its own: while a second session starts, the first may still answer
        put_to(main, text)
        winner: Brain | None = None
        failed: BrainError | None = None
        asked_at = time.monotonic()
        silence, give_up = getattr(main, "second_ask", self.second_ask), getattr(main, "give_up", self.give_up)
        # Who may stay silent for longer before the spare is asked leaves the person waiting without a word.
        slow = asyncio.get_running_loop().call_later(getattr(main, "slow_after", self.second_ask), self.on_slow) if self.on_slow and silence > self.second_ask else None
        try:
            while True:
                try:
                    who, what, value = await asyncio.wait_for(heard.get(), silence)
                except asyncio.TimeoutError:
                    if winner:
                        # It started and then stopped in the middle of an answer. What it wrote so far has been
                        # carried out; end here, and the next look at the screen continues from there.
                        self._log("the answer stopped half way")
                        self.cut_short = True
                        self._drop(winner)
                        return
                    if time.monotonic() - asked_at >= give_up:
                        raise BrainError("overloaded", "no answer") from None
                    if len(pumps) == 1 and not failed and (calling is None or calling.done()):
                        if self.on_slow:
                            self.on_slow()
                        calling = asyncio.create_task(call_second(), name="mind-second")
                    silence = max(1.0, min(5.0, give_up - (time.monotonic() - asked_at)))
                    continue
                if winner and who is not winner:
                    continue
                if what == "nobody":
                    if not pumps:
                        raise failed
                    continue
                if what == "piece":
                    if winner is None:
                        winner = who
                        if slow:
                            slow.cancel()
                        self.fresh = False      # not before: an ask that is broken off early may never have reached it
                        silence = 12.0
                        if calling:
                            calling.cancel()
                        if who is not main:
                            self.switches += 1
                            self._log(f"the spare session answered first, after {time.monotonic() - asked_at:.1f} s")
                            if self._main and self._main is not main:       # start() has put a new one there meanwhile
                                self._later(self._main.close())
                            self._main = who
                            self._drop(main)
                        else:
                            for other in [b for b in pumps if b is not who]:
                                self._drop(other)
                    yield value
                elif what == "end":
                    if winner is who:
                        return
                    # an answer without a single word: treat like silence unless the other one is still busy
                    del pumps[who]
                    if not pumps:
                        return
                elif what == "error":
                    if winner is who:
                        if value.final:
                            raise value
                        self._log(f"the answer broke off half way: {value.code} {value}")
                        self.cut_short = True       # as after a silence: the next look at the screen goes on from there
                        return
                    del pumps[who]
                    failed = value
                    if value.final:
                        raise value         # asking someone else would end the same way
                    if not pumps:
                        if calling is None or calling.done():
                            if who is not main:
                                raise value
                            calling = asyncio.create_task(call_second(), name="mind-second")
                        silence = give_up
        finally:
            if slow:
                slow.cancel()
            if calling:
                calling.cancel()
            for t in pumps.values():
                t.cancel()                      # a session whose reader goes away ends its answer itself
            for b in asked:
                if b is not self._main or self._closed:
                    self._later(b.close())

    async def _second(self) -> Brain | None:
        try:
            return await asyncio.wait_for(self._take_spare(), 12)
        except (BrainError, asyncio.TimeoutError) as e:
            self._log(f"no second session: {e!r}")
            return None

    def _drop(self, b: Brain) -> None:
        """This session hung or lost the race: never use it again."""
        if self._main is b:
            self._main = None
            self.fresh = True
        self._later(b.close())
        self._prepare_spare()

    async def close(self) -> None:
        self.cut_short = self._closed = True
        if self._making:
            self._making.cancel()               # the SDK ends a program that it was still starting
            await asyncio.wait([self._making], timeout=3)
        for b in (self._main, self._spare):
            if b:
                await b.close()
        self._main = self._spare = None
        for t in list(self._chores):
            t.cancel()


def _good(b: Brain | None) -> bool:
    """It lives, and it has not lain idle for too long."""
    return b is not None and b.healthy and time.monotonic() - b.last_used <= STALE
