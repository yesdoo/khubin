"""Mind in random weather: sessions with the AI that are slow, silent, or die, and questions that are broken off at any moment.

Time is not real here. The clock jumps to the next moment at which something happens, so waiting costs nothing, and the
same seed always plays the same scene. When a seed fails, its message tells the last things that happened before.
"""
import asyncio
import gc
import itertools
import random
import re
import selectors
import time
import types
from collections import deque
from unittest import mock

import pytest

from khubin.core import brain as B
from khubin.core import mind as M
from khubin.core.brain import BrainError, ScriptedBrain, Usage
from khubin.core.mind import Mind

SEEDS = range(60)

# ------------------------------------------------------------------ a clock that jumps


class Stuck(Exception):
    pass


class Jump(selectors.DefaultSelector):
    """Instead of sleeping, the clock jumps to the moment at which the loop wants to wake up."""
    now, turns = 1000.0, 0

    def select(self, timeout=None):
        got = super().select(0)
        self.turns += 1
        if self.turns > 50_000:
            raise Stuck(f"50,000 turns of the loop and hardly any time has passed, at {self.now - 1000:.3f}")
        if timeout is None and not got:
            raise Stuck("everybody waits for somebody else")
        if not got and timeout > 1e-6:
            self.now, self.turns = self.now + timeout, 0
        else:
            self.now += 1e-6                            # every turn of the loop takes some time
        return got


def play(scene, *modules):
    """Run scene() by the jumping clock; the modules see the same time. Returns exceptions that nobody has looked at."""
    sel = Jump()
    loop = asyncio.SelectorEventLoop(sel)
    loop.time = lambda: sel.now
    clock = types.SimpleNamespace(monotonic=lambda: sel.now, time=time.time, strftime=time.strftime, localtime=time.localtime)
    unheard = []
    loop.set_exception_handler(lambda _loop, c: unheard.append(f"{c.get('message')}: {c.get('exception')!r}"))
    patches = [mock.patch.object(m, "time", clock) for m in modules]
    for p in patches:
        p.start()
    try:
        asyncio.set_event_loop(loop)
        loop.run_until_complete(scene())
        gc.collect()
        return unheard
    finally:
        for p in patches:
            p.stop()
        for t in asyncio.all_tasks(loop):
            t.cancel()
        try:
            loop.run_until_complete(asyncio.sleep(0))
        except Stuck:
            pass
        asyncio.set_event_loop(None)
        loop.close()


def now():
    return asyncio.get_running_loop().time()


class Weather:
    """What both random worlds share: chance, naps, the story so far and what went wrong."""

    def __init__(self, seed):
        self.seed, self.rng = seed, random.Random(seed)
        self.grid = self.rng.choice([.001, .005, .02])  # moments lie on a grid, so that many things meet in one instant
        self.story, self.faults, self.jobs = deque(maxlen=4000), [], set()

    def tell(self, who, *what):
        self.story.append(f"{now() - 1000:9.3f} {who:7} " + " ".join(str(x).replace("\n", " | ")[:200] for x in what))

    def fault(self, kind, *more):
        self.tell("!!!!!", kind, *more)
        self.faults.append(" ".join([kind, *map(str, more)]))

    def job(self, coro, name="world"):
        t = asyncio.create_task(coro, name=name)
        self.jobs.add(t)
        t.add_done_callback(self.jobs.discard)
        return t

    def secs(self, lo, hi):
        t = now()
        return max(0.0, round((t + self.rng.uniform(lo, hi)) / self.grid) * self.grid - t)

    async def nap(self, lo, hi):
        for _ in range(self.rng.randrange(3)):
            await asyncio.sleep(0)
        await asyncio.sleep(self.secs(lo, hi))

    def report(self, unheard=()):
        """Nothing when all is well, otherwise what went wrong and what happened before."""
        wrong = self.faults + [f"nobody looked at an exception: {u}" for u in unheard]
        if not wrong:
            return ""
        lines = list(self.story)
        first = next((i for i, line in enumerate(lines) if "!!!!!" in line), len(lines))
        return "\n".join([f"seed {self.seed}: " + "; ".join(dict.fromkeys(wrong)), *lines[max(0, first - 40):first + 5]])


# ------------------------------------------------------------------ a session with the AI


class Unsteady:
    """Keeps the promises of Brain, but not every session lives long, and some fall silent."""

    def __init__(self, world):
        w = self.w = world
        self.name, self.usage, self.last_used = f"s{len(w.programs) + 1}", Usage(), now()
        w.programs.append(self)
        self.running = self.dead = False                # it was started and has not ended; it has ended by itself
        self.over = asyncio.Event()                     # closed or dead: every answer ends
        self.known = set()

    @property
    def healthy(self):
        return self.running and not self.over.is_set()

    async def start(self):
        self.running = True
        self.w.tell(self.name, "starts")
        try:
            await self.w.nap(.2, 2 if self.w.rng.random() < .85 else 15)
            if self.w.rng.random() < self.w.trouble:
                raise BrainError("network", "could not connect")
        except BaseException:
            self.gone("did not start")
            raise

    async def close(self):
        self.over.set()
        try:
            await self.w.nap(0, 1 if self.w.rng.random() < .8 else 5)
        finally:
            self.gone("closed")

    async def interrupt(self):
        pass                                            # Mind never asks for it: a session whose reader goes away ends its answer itself

    def gone(self, why):
        if self.running:
            self.w.tell(self.name, "ends:", why)
        self.running = False
        self.over.set()

    def die(self):
        if self.healthy:
            self.dead = True
            self.gone("died")

    async def _ends(self, seconds):
        """Wait. True when the session has ended meanwhile, with an error if it did so by itself."""
        try:
            await asyncio.wait_for(self.over.wait(), seconds)
        except asyncio.TimeoutError:
            return False
        if self.dead:
            raise BrainError("network", "the line is dead")
        return True

    async def ask(self, text, pictures=()):
        w, r = self.w, self.w.rng
        if not self.healthy:
            raise BrainError("unknown", "not started")
        self.last_used = now()
        self.usage.pictures += len(pictures)
        await w.nap(0, .02)                             # a picture takes a moment to go through the line
        self.known |= set(re.findall(r"fact \d+", text))
        number = re.search(r"question (\d+)", text)[1]
        w.tell(self.name, "hears", text)
        if await self._ends(100_000 if r.random() < w.silent else w.secs(.8, 2.2 if r.random() < .9 else 9)):
            return
        if r.random() < w.trouble:
            raise BrainError(r.choice(["limit", "bad_key", "overloaded", "unknown"]))
        n = r.choice([1, 2, 5, 20])
        for i in range(1, n + 1):
            w.first.setdefault((int(number), self.name), now())
            yield f"{number}:{i}{'.' if i == n else ''}\n"
            if await self._ends(100_000 if r.random() < w.silent / 5 else w.secs(0, .3)):
                return


# ------------------------------------------------------------------ somebody who asks, and breaks off, and asks again


class Asking(Weather):
    def __init__(self, seed, folder):
        super().__init__(seed)
        r = self.rng
        self.programs, self.first, self.brains = [], {}, []
        self.trouble, self.silent, self.deaf = r.choice([0, .03, .15]), r.choice([0, .03, .15]), r.choice([0, 0, .03])
        self.patience = r.choice([.2, .5, .9])          # how often an answer may come to its end
        self.facts, self.told, self.number = [], set(), itertools.count(1)
        self.half, self.folder, self.renewals = False, folder, r.choice([0, 0, .15])
        self.mind = self.new_mind()

    def new_brain(self):
        return Unsteady(self)

    def new_mind(self):
        def make():
            self.brains.append(b := self.new_brain())
            return b

        def log(text):
            self.tell("mind", text)
            self.half |= "half way" in text
        return Mind(make, on_log=log)

    def exchange(self):
        """Another model was chosen in the settings (App._renew_mind). The question that runs ends early, the next one goes to the
        new mind, which knows nothing yet."""
        self.tell("me", "exchanges the mind")
        old, self.mind, self.half = self.mind, self.new_mind(), True
        self.job(old.close())

    async def ask(self, got):
        """One question, put as Session does it: what is new for a session that followed, or everything."""
        n, facts = next(self.number), list(self.facts)
        new = [f for f in facts if f not in self.told]
        self.half, began = False, now()
        self.tell("me", "asks", n, new)
        try:
            async for piece in self.mind.ask(lambda: f"question {n}, {', '.join(new)}", lambda: f"question {n}, {', '.join(facts)}", [b"p"]):
                if not got:
                    self.told |= set(new)
                    self.first_word(n, facts)
                got.append(piece)
        except BrainError as e:
            self.tell("me", n, "ends with", e.code)
            return
        finally:
            words = "".join(got).split()
            if [w.rstrip(".") for w in words] != [f"{n}:{i + 1}" for i in range(len(words))]:
                self.fault("words of another answer", n, words[:6])
        if got and not self.half and not got[-1].endswith(".\n"):
            self.fault("an answer ended before its end", n, got[-1])
        if now() - began > 70:
            self.fault("a question took too long", n, round(now() - began))

    def first_word(self, n, facts):
        who = [p for p in self.programs if (n, p.name) in self.first]
        late = max((now() - self.first[n, p.name] for p in who if p.running), default=0)
        if late > .3:
            self.fault("an answer lay there unread", f"{late:.1f} s")
        if not any(set(facts) <= p.known for p in who):
            self.fault("answered by a session that was not told everything", n, sorted(set(facts) - who[0].known))

    async def person(self):
        r = self.rng
        for _ in range(r.randrange(3, 25)):
            if r.random() < .5:
                self.facts.append(f"fact {next(self.number)}")
            t = asyncio.create_task(self.ask([]), name="reader")
            if r.random() < self.patience:
                await asyncio.wait([t])
            else:
                await asyncio.wait([t], timeout=self.secs(0, r.choice([.01, .1, 1, 5, 20])))
                t.cancel()
                if r.random() < .5:
                    await asyncio.wait([t])
            await self.nap(0, r.choice([0, .3, 3, 20]))
        await asyncio.wait([t])

    async def others(self):
        """The bar is opened, programs die, conversations grow too long."""
        r = self.rng
        while True:
            await self.nap(0, r.choice([1, 5, 30]))
            x = r.random()
            if r.random() < self.renewals:
                self.exchange()
            elif x < .6:
                self.job(self.warm())
            elif x < .75 and self.programs:
                r.choice(self.programs).die()
            elif x < .8 and self.brains:
                r.choice(self.brains).usage.pictures += 100

    async def warm(self):
        try:
            await self.mind.start()
        except BrainError:
            pass

    async def play(self):
        me = asyncio.current_task()
        for _ in range(self.rng.choice([1, 2])):
            self.job(self.warm())
        others = self.job(self.others())
        try:
            await asyncio.wait_for(self.person(), 5000)
        except asyncio.TimeoutError:
            self.fault("never comes to an end")
        others.cancel()
        await asyncio.sleep(30)
        if len(alive := [p.name for p in self.programs if p.running]) > 2:
            self.fault("programs that nobody uses go on running", alive)
        if self.rng.random() < .3:
            self.job(self.warm())
            await self.nap(0, 2)
        await self.mind.close()
        await asyncio.sleep(30)
        if alive := [p.name for p in self.programs if p.running]:
            self.fault("programs go on running after the end", alive)
        if left := sorted(t.get_name() for t in asyncio.all_tasks() if t is not me and t not in self.jobs):
            self.fault("tasks are left over", left)
        for t in list(self.jobs):
            t.cancel()


def ask_at_random(seed, folder):
    worlds = []

    async def scene():
        worlds.append(Asking(seed, folder))
        await worlds[0].play()
    unheard = play(scene, M, B)
    return worlds[0].report(unheard)


@pytest.mark.parametrize("seed", SEEDS)
def test_whatever_happens_the_right_answer_comes_and_nothing_stays_behind(seed, tmp_path):
    report = ask_at_random(seed, tmp_path)
    assert not report, report


# ------------------------------------------------------------------ found by the seeds, each as a small scene


class Slow(ScriptedBrain):
    """A session that takes its time to start, and before a message reaches it."""

    def __init__(self, answers, start=0.0, before=0.0, **more):
        super().__init__(answers, **more)
        self.start_time, self.before, self.reached = start, before, []

    async def start(self):
        try:
            await asyncio.sleep(self.start_time)
        except asyncio.CancelledError:
            self.closed = True                          # whatever it was starting is ended
            raise

    async def ask(self, text, pictures=()):
        await asyncio.sleep(self.before)                # a session may first have to end its warm-up or a former answer
        self.reached.append(text)
        async for p in super().ask(text, pictures):
            yield p


def line_up(*brains):
    made = []

    def make():
        made.append(brains[len(made)] if len(made) < len(brains) else Slow(["later\n"] * 9))
        return made[-1]
    make.made = made
    return make


async def read(m, got=None):
    got = [] if got is None else got
    async for p in m.ask(lambda: "short", lambda: "full"):
        got.append(p)
    return got


def unused(m, make):
    return [b for b in make.made if b not in (m._main, m._spare) and not b.closed]


def test_two_starts_at_once_make_one_session():
    async def scene():
        make = line_up(Slow([], 1), Slow([], 1), Slow([], 1), Slow([], 1))
        m = Mind(make)
        await asyncio.gather(m.start(), m.start())      # Khubin has just been started, and the bar is opened
        await asyncio.sleep(5)
        assert not unused(m, make), f"{len(make.made)} sessions were started, some belong to nobody"
    play(scene, M, B)


def test_a_second_session_is_closed_when_the_question_is_broken_off():
    async def scene():
        make = line_up(Slow(["a\n"], first_delay=60), Slow(["b\n"], first_delay=60))
        m = Mind(make)
        await m.start()
        t = asyncio.create_task(read(m))
        await asyncio.sleep(6)                          # silence for more than 4 s: the spare is asked too
        t.cancel()                                      # the person says stop
        await asyncio.sleep(5)
        assert not unused(m, make), "the session that was asked as well goes on running for ever"
    play(scene, M, B)


def test_an_answer_is_read_while_a_second_session_is_still_starting():
    async def scene():
        m = Mind(line_up(Slow(["here\n"], first_delay=4.5), Slow([], 11)))
        await m.start()
        t = now()
        assert await read(m) == ["here\n"] and now() - t < 5, f"it was there after 4.5 s and was read after {now() - t:.1f} s"
    play(scene, M, B)


def test_a_new_session_is_told_everything_even_when_the_first_try_was_broken_off():
    async def scene():
        first, second = Slow(["a\n"] * 9), Slow(["b\n"] * 9, before=.5)
        m = Mind(line_up(first, second))
        await m.start()
        await read(m)
        first.healthy = False                           # it dies, the next question goes to a fresh one
        t = asyncio.create_task(read(m))
        await asyncio.sleep(.2)
        t.cancel()                                      # broken off before the message had reached it
        await read(m)
        assert "full" in second.reached, f"it has only heard {second.reached}"
    play(scene, M, B)


def test_a_spare_that_is_still_starting_is_closed_too():
    async def scene():
        make = line_up(Slow([]), Slow([], 8))
        m = Mind(make)
        await m.start()
        await m.close()                                 # another model was chosen in the settings
        await asyncio.sleep(20)
        assert m._spare is None, "a session was put aside after the end, and nobody will ever close it"
    play(scene, M, B)


@pytest.mark.parametrize("seconds", [1, 6])
def test_closing_in_the_middle_of_a_question_leaves_nothing_behind(seconds):
    """Another model is chosen while the question waits for a new session (1 s), or while the spare is asked as well (6 s)."""
    async def scene():
        first = Slow(["a\n"] * 9, first_delay=60)
        make = line_up(first, Slow(["b\n"], start=.5, first_delay=6), Slow(["c\n"], start=3))
        m = Mind(make)
        await m.start()
        first.healthy = seconds > 1
        got = []
        t = asyncio.create_task(read(m, got))
        await asyncio.sleep(seconds)
        await m.close()
        done, _ = await asyncio.wait([t], timeout=10)
        assert done and not t.exception(), f"the question does not end: {t}"
        await asyncio.sleep(20)
        assert not [b for b in make.made if not b.closed], "sessions of the old mind go on running, and nobody knows them"
    unheard = play(scene, M, B)
    assert not unheard, unheard
