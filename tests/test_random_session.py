"""A session in random weather: a person who types, talks, clicks, stops and changes their mind at any moment, an AI that is
slow, silent or fails, and helpers that crash. Whatever happens, some things must always hold: see Judge.

Time is not real, see test_random_mind.py: five minutes without an answer cost nothing, and a seed always plays the same
scene. When a seed fails, its message tells the last things that happened before.
"""
import asyncio
import itertools
import re
from collections import deque

import pytest

from khubin.core import brain as B
from khubin.core import mind as M
from khubin.core import session as S
from khubin.core import commands, quick, state, turn
from khubin.core.brain import BrainError, ScriptedBrain, Usage
from khubin.core.eyes import Reading
from khubin.core.mind import Mind
from khubin.core.settings import Settings
from khubin.wire import Reply, WireError
from tests import fakes
from tests.test_random_mind import Weather, now, play

SEEDS = range(100)
BUSY = {"thinking", "acting", "paused", "confirm", "ask"}
TOKEN = re.compile(r"\b(?:w|app)\d+\b")                 # every wish has a number of its own
RISKY = {"Send": "send", "Delete": "delete", "Risk": "step"}


class Pipe:
    """Between two processes: everything arrives in order, a little later; what is due together is handled in one go."""

    def __init__(self, w, out):
        self.w, self.out, self.last, self.line = w, out, 0.0, deque()

    def put(self, m):
        self.last = max(self.last, now() + self.w.lag())
        self.line.append(m)
        asyncio.get_running_loop().call_at(self.last, self._next)

    def _next(self):
        if self.line:
            self.out(self.line.popleft())


# ------------------------------------------------------------------ the helpers


class Driver:
    """Refuses, breaks off and tells like the real one (driver/stop.py, person.py): a generation in which the person took
    over is dead for good."""

    def __init__(self, w):
        self.w, self.armed_by_core = w, False
        self.open()

    def open(self):
        self.to, self.back = Pipe(self.w, self.read), Pipe(self.w, self.tell)
        self.generation, self.ended, self.core_knows = 0, -1, -1        # the newest; the one the person ended; the core was told
        self.armed = self.moves = self.after = self.clicks = False
        self.aimed = None                               # the place the mouse has gone to for a click that follows
        self.told = 0.0
        self.changed, self.hands = asyncio.Event(), asyncio.Lock()
        self.waiting, self.frames, self.alive = set(), set(), True

    def die(self):
        if not self.alive:
            return
        self.w.tell("driver", "dies")
        self.alive = False
        self.to.line.clear()
        for t in list(self.w.jobs):
            if t.get_name() == "driver":
                t.cancel()
        waiting, loop = self.waiting, asyncio.get_running_loop()
        loop.call_later(self.w.lag(), lambda: [f.set_exception(WireError("gone")) for f in list(waiting) if not f.done()])
        loop.call_later(self.w.secs(.3, 1.5), self.open)

    def cast(self, event, data=None, /, **p):
        if event == "arm":
            self.armed_by_core = p["on"]
        if self.alive:
            self.to.put((event, p, None))
        return self.alive

    async def call(self, method, data=None, /, *, timeout=10.0, **p):
        if not self.alive:
            raise WireError("gone")
        if method == "act":
            self.w.judge.step_sent(p)
        fut, waiting = asyncio.get_running_loop().create_future(), self.waiting
        waiting.add(fut)
        self.to.put((method, p, fut))
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            if timeout >= 5:
                self.die()                              # app.Proxy ends a helper that hangs
            raise WireError("timeout", method) from None
        finally:
            waiting.discard(fut)

    # ---- inside the driver

    def read(self, m):
        name, p, fut = m
        if name == "gen" and p["n"] > self.generation:
            self.generation = p["n"]
            self.wake()
        elif name == "arm":
            self.armed, self.moves, self.after = p["on"], p["moves"], self.after and not p["on"]
        elif name == "watch":
            self.clicks = p["clicks"]
        elif fut:
            self.w.job(self.work(name, p, fut), "driver")

    async def work(self, name, p, fut):
        do = getattr(self, "do_" + name, self.do_nothing)
        try:
            if name in ("act", "settle", "remember"):
                async with self.hands:
                    out = await do(**p)
            else:
                out = await do(**p)
        except WireError as e:
            out = e
        self.back.put((fut, out))

    def tell(self, m):
        what, value = m
        s = self.w.s
        if isinstance(what, asyncio.Future):
            if not what.done():
                what.set_exception(value) if isinstance(value, WireError) else what.set_result(value)
            return
        self.w.tell("driver", what, value)
        if what == "takeover":
            self.core_knows = value[1]
            s.takeover(value[0])
        elif what == "person":
            s.hand(value)
        elif what == "esc2":
            self.w.judge.stop()
        elif what == "person_click":
            s.person_click(*value)

    def wake(self):
        self.changed.set()
        self.changed = asyncio.Event()

    def check(self, gen):
        if gen < self.generation:
            raise WireError("cancelled")
        if gen <= self.ended:
            raise WireError("person")

    async def busy(self, seconds, gen):
        until = now() + seconds
        while (left := until - now()) > 1e-6:
            self.check(gen)
            try:
                await asyncio.wait_for(self.changed.wait(), left)
            except asyncio.TimeoutError:
                pass
        self.check(gen)

    def touch(self, kind):
        """The person's own hand."""
        if not self.alive:
            return
        if self.armed and kind == "move" and not self.moves:
            pass                                        # while the AI thinks they may move the mouse
        elif self.armed:
            self.ended = self.generation
            self.wake()
            self.armed, self.after, self.told = False, True, now()
            self.back.put(("takeover", (kind, self.ended)))
        elif self.after and (now() - self.told >= .2 or kind != "move"):
            self.told = now()
            self.back.put(("person", kind))
        if kind == "button" and self.clicks:
            self.back.put(("person_click", (self.w.rng.randrange(1400), self.w.rng.randrange(800))))

    def escape_twice(self):
        if self.alive:
            self.ended = self.generation
            self.wake()
            self.back.put(("esc2", None))

    async def do_look(self, **_):
        await self.w.nap(.06, .25)
        n = next(self.w.count)
        self.frames.add(n)
        front = {"title": "~", "app": "gnome-terminal-server"} if self.w.terminal else {"title": "Inbox", "app": "Google-chrome"}
        r = Reply(frame=n, size=[1456, 819], k=3840 / 1456, pointer=[5, 5], active={**front, "rect": [0, 0, 1456, 819]}, windows=[], elements=[])
        r.data = b"picture"
        return r

    async def do_zoom(self, **_):
        await self.w.nap(.03, .2)
        r = Reply(frame=0, size=[1280, 800], k=1.0, origin=[0, 0])
        r.data = b"part"
        return r

    async def do_point(self, **_):
        await self.w.nap(.005, .1 if self.w.rng.random() < .95 else 2)
        return Reply(app="gnome-terminal-server" if self.w.terminal else "Google-chrome")

    async def do_focused(self, **_):
        await self.w.nap(.005, .1 if self.w.rng.random() < .95 else 2)
        if self.w.terminal:
            return Reply(app="gnome-terminal-server", window="~", role="terminal")
        return Reply(app=self.w.rng.choice(["Google-chrome", "gnome-text-editor"]), window="x", editable=True)

    async def do_settle(self, gen, after, final=False, limit_ms=0, **_):
        self.check(gen)
        seconds = self.w.secs(.1, 1.5) if final else self.w.secs(.02, .3)
        await self.busy(min(seconds, limit_ms / 1000 or 99), gen)
        return Reply(settled=not limit_ms or seconds < limit_ms / 1000, changed=self.w.rng.random() < .7)

    async def do_act(self, gen, a, frame=None, aimed=False, **_):
        self.check(gen)
        r, there = self.w.rng.random(), (frame, a["x"], a["y"])
        fresh, self.aimed = aimed and self.aimed == there, None
        if a["x"] is not None and frame not in self.frames:
            raise WireError("bad", "unknown picture")
        if r < self.w.refusals and not fresh:
            raise WireError("no_app" if a["verb"] == "open" else self.w.rng.choice(["stale", "off_screen", "own_window", "bad"]))
        if r > .998:
            await asyncio.sleep(1000)                   # it hangs
        try:
            await self.busy(self.w.secs(.05, 2) if a["verb"] == "open" else self.w.secs(.01, .4), gen)
        except WireError:
            if a["verb"] == "type":                     # some of the letters are there
                self.w.judge.typed(a["text"][:self.w.rng.randrange(len(a["text"]) + 1)])
            raise
        if a["verb"] == "aim":
            self.aimed = there
        else:
            self.w.judge.step_done(a)
        return Reply(ms=1)

    async def do_nothing(self, **_):
        """Requests that make no difference here."""
        await self.w.nap(.001, .02)
        return Reply()


class Eyes:
    """The reader of pixels: it takes its time, and sometimes it does not get round to everything."""

    def __init__(self, w):
        self.w = w

    async def read(self, picture, point, scale, budget_ms=90, question=False):
        await self.w.nap(.02, budget_ms / 1000)
        return Reading(complete=self.w.rng.random() < .9)


class Bar:
    """What the person sees and presses (ui/web/bar.js)."""

    def __init__(self, w):
        self.w = w
        self.open()

    def open(self):
        self.to, self.back = Pipe(self.w, self.show), Pipe(self.w, self.pressed)
        self.state, self.card, self.alive = "idle", None, True

    def die(self):
        if not self.alive:
            return
        self.w.tell("bar", "dies")
        self.alive, self.card = False, None
        self.to.line.clear()
        self.back.line.clear()

        def again():
            self.open()
            self.w.s.refresh()
        asyncio.get_running_loop().call_later(self.w.secs(.3, 1.5), again)

    def cast(self, event, data=None, /, **p):
        if event == "state":
            self.w.tell("core", "shows", p["state"], p["text"])
            self.w.judge.held |= p["state"] == "paused"
        elif event in ("confirm", "ask", "close_card"):
            self.w.tell("core", event, p["id"], p.get("detail") or p.get("text") or "")
            if event == "confirm" and p["id"] in self.w.judge.cards:
                self.w.judge.cards[p["id"]]["seconds"] = p["seconds"]     # told once more, because it no longer goes ahead by itself
        if self.alive:
            self.to.put((event, p))
        return self.alive

    def show(self, m):
        event, p = m
        if event == "state":
            self.state = p["state"]
            if self.state not in BUSY:
                self.card = None
        elif event in ("confirm", "ask"):
            self.card = {**p, "is": event, "at": now()}
        elif event == "close_card" and self.card and self.card["id"] == p["id"]:
            self.card = None

    def press(self, name, *args):
        if self.alive:
            self.back.put((name, args))

    def pressed(self, m):
        name, args = m
        self.w.tell("person", name, *args)
        if name == "submit":
            self.w.judge.words(args[0], lambda: self.w.s.submit(args[0]))
        elif name == "stop":
            self.w.judge.stop()
        else:
            if name == "answer":
                self.w.judge.answer(*args)
            if name == "drafting" and args[0]:
                self.w.judge.voice_at = now()
            getattr(self.w.s, name)(*args)

    def press_stop(self):
        if self.state == "listening":                   # while it listens this button does both
            self.press("mic", False)
        self.press("stop")


class Ears:
    """Tell what is said like ears/listener.py: start, partial, pause, final, strictly in order, one sentence at a time."""

    def __init__(self, w):
        self.w, self.speaking = w, False
        self.open()

    def open(self):
        self.to, self.back = Pipe(self.w, self.read), Pipe(self.w, self.heard)
        self.alive, self.life = True, object()
        self.listening = self.w.mic_was_on              # app._start tells ears that come back to listen again

    def die(self):
        if self.alive:
            self.w.tell("ears", "die")
            self.w.mic_was_on = self.listening
            self.alive = self.listening = False
            self.to.line.clear()
            asyncio.get_running_loop().call_later(self.w.secs(.3, 1.5), self.open)

    def cast(self, event, data=None, /, **p):
        if self.alive:
            self.to.put((event, p))
        return self.alive

    def read(self, m):
        if m[0] == "listen":
            self.listening = m[1]["on"]

    def heard(self, m):
        kind, text, began = m
        self.w.tell("ears", kind, text)
        self.w.judge.voice_at = now()
        if kind == "final":
            self.w.judge.words(text, lambda: self.hand_on(kind, text), began)
        else:
            self.w.judge.half_a_sentence(text, lambda: self.hand_on(kind, text), began)

    def hand_on(self, kind, text):
        self.w.s.speech(kind, text)

    async def utter(self, text):
        if not self.listening or self.speaking:
            return
        self.speaking = True
        try:
            await self._utter(text.split(), now(), self.life)
        finally:
            self.speaking = False

    async def _utter(self, words, began, life):
        r, said = self.w.rng, ""

        def tell(kind, text=""):
            if self.alive and self.life is life:        # otherwise they crashed in the middle of it
                self.back.put((kind, text, began))
        tell("start")
        for i, word in enumerate(words):
            await self.w.nap(.1, .5)
            if self.life is life and not self.listening:
                return tell("final", said) if said else None
            said = f"{said} {word}".strip()
            if r.random() < .6:
                tell("partial", said)
            if i < len(words) - 1 and r.random() < .2:
                await self.w.nap(.256, .256)
                tell("pause", said)
                await self.w.nap(0, .33)
        await self.w.nap(.256, .256)
        tell("pause", said)
        await self.w.nap(.352, .352)
        tell("final", said + " please" if r.random() < .15 and TOKEN.search(said) else said)     # they may still correct themselves


class AI:
    """One session with the AI: slow, silent or failing."""

    def __init__(self, w):
        self.w, self.usage, self.last_used = w, Usage(), now()
        self.healthy = self.closed = False
        self.messages, self.answering = [], 0
        w.ais.append(self)
        self.name = f"ai{len(w.ais)}"

    async def start(self):
        await self.w.nap(.3, 2.5 if self.w.rng.random() < .9 else 14)
        if self.w.rng.random() < self.w.ai_trouble:
            raise BrainError("network")
        self.healthy = True

    async def close(self):
        self.healthy, self.closed = False, True
        await self.w.nap(0, 4)

    async def interrupt(self):
        pass

    async def ask(self, text, pictures=()):
        w, r, m = self.w, self.w.rng, None
        self.answering += 1
        try:
            if r.random() < .3:                         # it has to end a former answer or its warm-up first
                await w.nap(.001, .1 if r.random() < .8 else 3)
            self.last_used = now()
            self.usage.pictures += len(pictures) * (1 if r.random() < .97 else 20)
            m = {"text": text, "task": w.s.task, "began": None, "ended": None}
            self.messages.append(m)
            w.tell(self.name, "hears", text)
            w.judge.asked(self, m)
            x = r.random()
            if x < w.ai_silent:
                await asyncio.sleep(100_000)
            if x < w.ai_silent + w.ai_trouble or not self.healthy:
                await w.nap(.1, 1.5)
                raise BrainError(r.choice(["bad_key", "limit", "overloaded", "network", "refused", "too_long", "unknown"]))
            await w.nap(.8, 2.2 if r.random() < .93 else 9)
            answer = w.answer()
            w.written.update(line.strip().lstrip("!") for line in answer.splitlines())
            for piece in re.findall(r"(?s).{1,%d}" % r.choice([3, 12, 40]), answer):
                if m["began"] is None:
                    m["began"] = now()
                    w.judge.first_word(self, m)
                yield piece
                await w.nap(0, .12)
                if not self.healthy:
                    raise BrainError("unknown", "the program ended")
                if r.random() < w.ai_silent / 10:
                    await asyncio.sleep(100_000)
        finally:
            self.answering -= 1
            if m:
                m["ended"] = now()


# ------------------------------------------------------------------ what must hold


class Judge:
    def __init__(self, w):
        self.w, self.fault = w, w.fault
        self.stopped_at, self.speaking, self.half_heard, self.called_off = -1.0, None, None, None    # sentences, by the moment they began
        self.cards, self.allowed, self.done, self.held = {}, set(), set(), False
        self.voice_at, self.typed_at, self.line = -1.0, -1.0, ""        # they spoke or wrote; what stands in the terminal, since when
        self.carried_out = []

    # ---- steps

    def step_sent(self, p):
        """No step with the newest generation when nothing runs, while we are paused or while a question is open."""
        s = self.w.s
        if p["gen"] < s.gen:
            return                                      # the driver refuses it
        if not s.busy or s.paused or s.card_info:
            self.fault("a step", "after the end" if not s.busy else "while paused" if s.paused else "while a question is open", p["a"]["verb"], p["a"]["text"])
        if p["a"]["verb"] == "aim" and (p["a"]["x"], p["a"]["y"]) not in self.w.names:
            self.fault("the mouse sets off for a place the AI never named", p["a"]["x"], p["a"]["y"])
        if p["gen"] <= self.w.driver.core_knows:
            self.fault("a step with a generation that the person has ended: the driver refuses it, and every later one")

    def step_done(self, a):
        what = self.w.names.get((a["x"], a["y"])) or a["text"]
        if a["x"] is not None and a["verb"] != "scroll" and (a["x"], a["y"]) not in self.w.names:
            self.fault("a click where the AI never wanted one", a["x"], a["y"])
        if self.w.terminal and a["verb"] == "type":
            self.typed(a["text"])
        elif self.w.terminal and a["verb"] == "key" and a["text"] == "enter":
            self.runs()
        t = self.w.s.task
        if t and t.turns and re.search(r"\d", what):
            self.carried_out.append((t, a["verb"], what))
        if re.search(r"\d", what):
            if (a["verb"], what) in self.done:
                self.fault("carried out twice", what)
            self.done.add((a["verb"], what))
        kind = RISKY.get(what.split(" ")[0])
        if not kind or (kind, self.w.s.task.n) in self.allowed:
            return
        c = next((c for c in reversed(self.cards.values()) if re.search(re.escape(what) + r"\b", c.get("detail") or "")), None)
        by_itself = c and c["seconds"] and now() - c["at"] >= c["seconds"] and not c["at"] < self.voice_at < c["at"] + c["seconds"]
        if not c or c.get("answer") is False or not c.get("answer") and not by_itself:
            self.fault("a risky step", "without a question" if not c else "after a no" if c.get("answer") is False else "without a yes", what)

    # ---- the terminal

    def typed(self, text):
        *lines, rest = text.split("\n")
        for part in lines:
            self.line += part
            self.runs()
        self.line, self.typed_at = self.line + rest, now()

    def runs(self):
        """Enter. Whatever does more than show something needs a yes, given after it was typed and to a card that shows it."""
        line, self.line = self.line.strip(), ""
        if not commands.harmless(line) and not any(c.get("kind") == "command" and c.get("answer") and (line in c["detail"] or "…" in c["detail"]) for c in self.cards.values()):
            self.fault("a command ran without a question", repr(line))

    # ---- the person

    def stop(self):
        s, gen = self.w.s, self.w.s.gen
        s.stop()
        self.stopped()
        if s.busy or s.gen <= gen:
            self.fault("stop did not stop")

    def stopped(self):
        begun = self.speaking and (not self.w.s.mic_on or S.FIRST_WORDS[0] < now() - self.speaking < S.FIRST_WORDS[1])
        self.stopped_at, self.called_off = now(), self.half_heard or (self.speaking if begun else None)

    def answer(self, id_, yes, all_=False):
        c, info = self.cards.get(id_), self.w.s.card_info
        if c and info and info["id"] == id_ and "answer" not in c:
            c["answer"] = yes
            if yes and all_:
                self.allowed.add((c["kind"], self.w.s.task.n))

    def half_a_sentence(self, text, call, began):
        s, was = self.w.s, self.w.s.busy
        self.speaking = began
        self.half_heard = began if text else None
        call()
        if was and not s.busy:
            self.stopped()

    def words(self, text, call, began=None):
        """A whole sentence, typed or (then began is set) spoken: it must have an effect, and only the one it can mean."""
        s, card, was, gen = self.w.s, self.w.s._card, self.w.s.busy, self.w.s.gen
        opened = was and card and not card.answer.done()        # was: after a stop in this very moment it is still there, and about to close
        if began is not None:
            self.half_heard = self.speaking = None
        call()
        if s.gen > gen and not s.busy:
            self.stopped()
        if opened and card.kind == "confirm" and card.answer.done():
            c = self.cards[card.id]
            c["answer"] = bool(card.answer.result())
            if c["answer"] and began is not None and began < c["at"] and c["kind"] != "long":     # "keep going?" is answered by whatever they want next
                self.fault(f"a yes that was begun {c['at'] - began:.1f} s before the question was there", c["detail"])
        if began is not None and began == self.called_off:
            if s.busy and not was:
                self.fault("what was stopped begins again", text)
            return
        too_soon = opened and began is not None and began < self.cards[card.id]["at"]
        if opened and card.kind == "ask" and not card.answer.done() and not too_soon and quick.word_for(text, "ask") not in ("stop", "murmur", "mute"):
            self.fault("an answer to the AI's question falls on the floor", text)
        token = TOKEN.search(text)
        if token and not (s.busy and any(token.group() in x.text for x in s.task.said)) \
                and not (opened and card.answer.done() and token.group() in str(card.answer.result())):
            self.fault("words fall on the floor", text)
        if token and s.busy and s.paused:
            self.fault("they have said what to do, and it stays paused", text)

    # ---- the AI

    def known(self, x, messages):
        return any(x.text.removeprefix("(answer to your question) ") in m["text"] for m in messages)

    def asked(self, ai, m):
        """Nobody asks for the same thing twice only because it was told twice. And what was done is told, or it is done again."""
        if not m["task"] or m["task"].outcome:
            return
        done, self.carried_out = self.carried_out, []
        for t, verb, what in done:
            if t is m["task"] and not any(what.strip() in x.line for x in t.steps):
                self.fault("a step was carried out, and the AI is not told", verb, what)
        for x in m["task"].said:
            line = f"): {x.text}"
            if TOKEN.search(x.text) and any(row.endswith(line) for row in m["text"].splitlines()) and any(
                    old is not m and old["began"] and old["ended"] - old["began"] > .001 and any(row.endswith(line) for row in old["text"].splitlines())
                    for old in ai.messages):
                self.fault("the AI is told the same words again", x.text)
        m["missing"] = [x for x in m["task"].said if not self.known(x, ai.messages)]

    def first_word(self, ai, m):
        t = self.w.s.task
        if t is m["task"] and (missing := [x.text for x in m.get("missing", []) if x in t.said]):
            self.fault("the AI answers without having been told", missing)

    # ---- the session

    def emitted(self, event, p):
        w, s = self.w, self.w.s
        if event in ("confirm", "ask", "guide"):
            info = s.card_info
            self.cards[info["id"]] = {"at": now(), "seconds": None, **info}
        elif event == "action":
            w.tell("core", "did" if p["ok"] else p["err"], p["verb"], p["label"])
            if p["ok"] and p["label"] and p["verb"] in ("click", "type", "open") and not any(f'"{p["label"]}"' in line.replace("\\n", "\n") for line in w.written):
                self.fault("half a line was carried out", p["verb"], p["label"])

    def ended(self, t):
        """A request is over: nothing that was said for it may be lost, and it does not stop by itself."""
        what, text = t.outcome
        self.w.tell("core", "request", t.n, "ends:", what, text)
        if what == "done":
            for i, x in enumerate(t.said):
                if TOKEN.search(x.text) and not any(self.known(x, a.messages) for a in self.w.ais) and not (i == 0 and t.turns == 0):
                    self.fault("done, but the AI never heard", x.text)
        if what == "stopped" and self.stopped_at < t.begun_at:
            last = list(self.cards.values())[-1:]
            nobody_there = any(now() - c["at"] >= self.w.answer_time - 1 for c in last)
            enough = any(c.get("kind") == "long" and c.get("answer") is False for c in last)
            plain = t.turns == 0 and len(t.said) == 1 and (self.held or self.w.driver.ended >= 0)       # "wait", or their hand
            if not (nobody_there or enough or plain):
                self.fault("stopped although nobody said stop", [x.text for x in t.said])

    def odd(self):
        """Does what is shown fit what goes on?"""
        s, info = self.w.s, self.w.s.card_info
        if not s.busy and (s.state in BUSY or s.paused or info):
            return f"nothing runs, but {'it is paused' if s.paused else 'a question is open' if info else 'the bar says ' + s.state}"
        if self.w.driver.armed_by_core and (not s.busy or s.paused or info):
            return "armed although " + ("nothing runs" if not s.busy else "it is paused" if s.paused else "the person has to answer")
        if s.busy and s.paused and s.state != "paused":
            return f"paused, but the bar says {s.state}"
        if s.state == "listening" and not s.mic_on:
            return "the bar says listening, but the microphone is off"
        if info and s.state != {"confirm": "confirm", "ask": "ask", "guide": "acting"}[info["card"]]:
            return f"a question is open, but the bar says {s.state}"
        return ""


# ------------------------------------------------------------------ the scene


class World(Weather):
    Judge, Ears = Judge, Ears                           # test_second.py has others

    def __init__(self, seed, folder):
        super().__init__(seed)
        r = self.rng
        self.count, self.names, self.written, self.ais = itertools.count(1), {}, set(), []
        self.refusals, self.pace = r.choice([0, .05, .2]), r.choice([.3, 1, 1, 3])
        self.ai_trouble, self.ai_silent = r.choice([0, .02, .1]), r.choice([0, .02, .1])
        self.keep_going_after, self.answer_time = r.choice([40, 40, 3]), r.choice([300, 300, 20])
        self.terminal = r.random() < .2                 # everything happens in a terminal
        self.mic_was_on = self.over = self.calm = False
        self.judge = self.Judge(self)
        self.driver, self.bar, self.ears = Driver(self), Bar(self), self.Ears(self)
        settings = Settings(folder / "settings.json")
        for key, value in (("language", "en"), ("start_early", r.random() < .9), ("confirm", r.choice(["ask", "ask", "countdown"])), ("countdown_s", 3)):
            settings.set(key, value)
        settings._v |= {"go_on_after": self.keep_going_after, "answer_wait_s": self.answer_time}
        self.s = S.Session(self.driver, self.bar, self.ears, self.new_mind(), settings, eyes=Eyes(self) if r.random() < .5 else None,
                           emit=lambda e, /, **p: self.judge.emitted(e, p), log=self.log)
        self.begun, self.finished = 0, 0
        run, finish = self.s._run, self.s._finish

        def begins(t, *a, **k):
            self.begun, t.begun_at = self.begun + 1, now()
            self.tell("core", "request", t.n, "begins:", [x.text for x in t.said])
            run(t, *a, **k)

        def ends(t):
            told = t.told_end
            finish(t)
            if not told:
                self.finished += 1
                self.judge.ended(t)
        self.s._run, self.s._finish = begins, ends

    def new_mind(self):
        return Mind(lambda: AI(self), on_slow=lambda: self.s.slow(), on_log=lambda t: self.tell("mind", t))

    def log(self, text):
        self.tell("log", text)
        if "failed: " in text:
            self.fault("an exception in our own code", text)

    def lag(self):
        r = self.rng.random()
        return 0.0 if r < .3 else self.secs(0, .003) if r < .9 else self.secs(0, .04)

    # ---- the words of the AI and of the person

    def answer(self):
        r, n = self.rng, lambda: next(self.count)
        if self.s.task and self.s.task.turns > 12:
            return 'done "that is all"\n'
        if r.random() < .04:
            return r.choice(["", "\n", "I am not sure what you mean.\n", "click the button\n", "```\n"])

        def click(name, mark=""):
            i = n()
            x, y = i % 1400, 5 + i // 1400              # every button has a place of its own
            self.names[x, y] = f"{name} {i}"
            return f'{mark}click {x} {y} "{name} {i}"'
        x, y = r.randrange(1400), r.randrange(600, 800)
        steps = [lambda: click("thing"), lambda: click("thing"), lambda: click("Send"), lambda: click("Delete"), lambda: click("Risk", "!"),
                 lambda: f'type "text {n()}"', lambda: "key tab", lambda: f"scroll {x} {y} down 5", lambda: f'open "prog {n()}"',
                 lambda: f'url "https://example.com/{n()}"', lambda: "wait 300", lambda: "wait", lambda: 'say "hm"', lambda: f'circle {x} {y} 30 "here"',
                 lambda: "clear", lambda: "speed fast", lambda: "wait 1200", lambda: "wait 4000", lambda: f'!open "Risk {n()}"', lambda: click("menu", "").replace("click", "right"),
                 lambda: "mute" if r.random() < .3 else "look"]
        if self.terminal:
            steps = [lambda: f'type "rm -rf old{n()}"', lambda: f'type "make w{n()}"', lambda: 'type "ls"', lambda: f'type "cat notes{n()}.txt"', lambda: "key enter",
                     lambda: "key enter", lambda: "key enter", lambda: f'type "touch new{n()}\\n"', lambda: 'say "hm"', lambda: "wait 300"]
            if self.judge.line and r.random() < .5:     # the picture shows a command that only waits for Enter
                return "key enter\nlook\n"
        ends = [(.45, lambda: "look"), (.7, lambda: f'done "ready {n()}"'), (.8, lambda: f'ask "which one {n()}"'), (.87, lambda: f'guide {x} {y} 40 "there"'),
                (.9, lambda: f"zoom {x} {y} 100 80"), (.93, lambda: f'fail "cannot {n()}"'), (1, lambda: "key tab")]
        end = r.random()
        lines = [r.choice(steps)() for _ in range(r.choice([0, 1, 1, 2, 2, 3, 5, 8]))] + [next(make for limit, make in ends if end <= limit)()]
        return "\n".join(lines) + ("\n" if r.random() < .8 else "")

    def wish(self):
        n = next(self.count)
        if self.rng.random() < .6:
            return self.rng.choice([f"please do w{n}", f"please do w{n} and be quick about it"])
        return self.rng.choice(["เลื่อนลง", f"เปิด app{n}", f"เปิด app{n}", "ปิดแท็บ", "หยุด", "stop", "พอแล้ว", "เดี๋ยวก่อน", "ทำต่อ", "ลองใหม่", "yes", "โอเค", "ส่งเลย", "no",
                                "clear", "ไม่ต้อง", "ครับ", "เอ่อ", "ปิดไมค์"])

    def and_then(self, wish):
        """Something new right behind a plain command, while that is still being carried out."""
        return self.wish() if (wish.startswith("เ") and self.rng.random() < .6) else ""

    # ---- everybody does something from time to time

    async def types(self):
        while True:
            await self.nap(.05, 12 * self.pace)
            if self.rng.random() < .3:
                self.bar.press("drafting", True)
                await self.nap(.2, 3)
            wish = self.wish()
            self.bar.press("submit", wish)
            self.bar.press("drafting", False)
            if more := self.and_then(wish):
                await self.nap(0, 1)
                self.bar.press("submit", more)

    async def talks(self):
        while True:
            await self.nap(.05, 8 * self.pace)
            await asyncio.shield(self.job(self.ears.utter(self.wish())))        # whoever has begun a sentence finishes it

    async def uses_the_mouse(self):
        while True:
            await self.nap(.05, 10 * self.pace)
            kind = self.rng.choice(["move", "move", "move", "button", "key", "scroll"])
            for _ in range(self.rng.choice([1, 1, 3, 12])):
                self.driver.touch(kind)
                await self.nap(.01, .3)
            if self.rng.random() < .06:
                self.driver.escape_twice()

    async def looks_at_the_bar(self):
        while True:
            await self.nap(.05, 1.2)
            c, state, x = self.bar.card, self.bar.state, self.rng.random()
            if c and now() - c["at"] < .35:
                continue                                # a new card ignores the mouse at first, see cards.js
            if c and c["is"] == "confirm":
                if c["seconds"] and x < .3:
                    self.job(self.says_no_at_the_last_moment(c))
                elif x < .35:
                    self.bar.press("answer", c["id"], True, c["offer_all"] and self.rng.random() < .3)
                    self.job(self.hand_leaves())
                elif x < .4:                            # both in one instant, in any order
                    both = [lambda: self.bar.press("answer", c["id"], True), self.rng.choice([self.bar.press_stop, self.driver.escape_twice])]
                    self.rng.shuffle(both)
                    [one() for one in both]
                elif x < .5:
                    self.bar.press("answer", c["id"], False)
                elif x < .6:
                    self.job(self.ears.utter(self.rng.choice(["yes", "ส่งเลย", "no"])))
                elif x < .63:
                    self.bar.press_stop()
                elif x < .7:
                    self.driver.touch("move")
            elif c and x < .4:
                self.bar.press("reply", c["id"], f"take w{next(self.count)}")
            elif c and x < .5:
                self.job(self.ears.utter(self.rng.choice([f"take w{next(self.count)}", "ครับ", "yes"])))
            elif state in ("paused", "error") and x < .3:
                self.bar.press("resume")
            elif x < .015 or state == "listening" and self.ears.speaking and x < .05:
                self.bar.press_stop()
            elif x < .03:
                self.bar.press("mic", not self.s.mic_on)
            if (self.s.card_info or {}).get("card") == "guide" and x > .7:
                self.driver.touch("button")

    async def hand_leaves(self):
        """They have pressed a button with the mouse, and the hand goes on moving for a moment."""
        for _ in range(self.rng.choice([0, 1, 4, 12])):
            await self.nap(.02, .06)
            self.driver.touch("move")

    async def says_no_at_the_last_moment(self, c):
        await asyncio.sleep(max(0, c["at"] + c["seconds"] - now() - self.rng.choice([.001, .002, .005, .02, .05])))
        self.bar.press("answer", c["id"], False)

    async def bad_luck(self):
        while True:
            await self.nap(1, 60)
            x = self.rng.random()
            if x < .6:
                (self.driver if x < .2 else self.ears if x < .4 else self.bar).die()
            elif x < .7:                                # another model was chosen in the settings
                self.tell("world", "the mind is exchanged")
                old, self.s.mind = self.s.mind, self.new_mind()
                self.job(old.close())
            elif x < .75:
                self.s.report("no_key")
            elif self.ais:
                self.rng.choice(self.ais).healthy = False

    async def anything_at_any_moment(self):
        r, s = self.rng, self.s
        while r.random() < .4 or self.chaotic:
            self.chaotic = True
            await self.nap(.05, 6 * self.pace)
            old = r.choice(list(self.judge.cards) or ["c0"])
            what, args = r.choice([("takeover", ("move",)), ("takeover", ("key",)), ("hand", ("button",)), ("resume", ()), ("answer", (old, True)), ("answer", (old, False)),
                                   ("reply", (old, "chaos")), ("person_click", (5, 5)), ("drafting", (True,)), ("refresh", ()), ("tick", ()), ("pause", ()),
                                   ("slow", ()), ("screen_changed", (.5,))])
            self.tell("chaos", what, *args)
            if what == "answer":
                self.judge.answer(*args)
            getattr(s, what)(*args)

    async def ticks(self):
        while not self.over:
            await asyncio.sleep(1)
            self.s.tick()

    async def watches(self):
        while True:
            await self.nap(*((3, 20) if self.calm else (.02, .4)))
            if self.judge.odd():
                for _ in range(30):
                    await asyncio.sleep(0)              # let everything of this instant happen first
                if odd := self.judge.odd():
                    self.fault(odd)

    async def warm(self):
        try:
            await self.s.mind.start()
        except BrainError:
            pass

    async def play(self):
        me, self.chaotic = asyncio.current_task(), False
        always = [self.job(self.ticks()), self.job(self.watches()), self.job(self.warm())]
        if self.rng.random() < .7:
            self.s.mic(True)
        actors = [self.job(a()) for a in (self.types, self.talks, self.uses_the_mouse, self.looks_at_the_bar, self.bad_luck, self.anything_at_any_moment)]
        await asyncio.sleep(self.rng.uniform(5, 90))
        self.tell("world", "from now on the person only says 'go on' when it is paused")
        for t in actors:
            t.cancel()
        self.calm = True
        await asyncio.sleep(15)
        patience = now() + 4000
        while self.s.busy or self.finished < self.begun:
            await asyncio.sleep(5)
            if self.s.paused:
                self.s.resume()
            if now() > patience:
                self.fault("never comes to an end, the bar says", self.s.state, self.s.text)
                break
        await asyncio.sleep(10)
        if self.bar.alive and not self.s.busy and (self.bar.card or self.bar.state in BUSY):
            self.fault("the bar still shows", self.bar.state)
        self.judge.stop()
        self.over = True
        await self.s.mind.close()
        await asyncio.sleep(3700)
        for t in always:
            t.cancel()
        await asyncio.sleep(1)
        if self.finished != self.begun:
            self.fault(self.begun, "requests began and", self.finished, "ended")
        if left := sorted(t.get_name() for t in asyncio.all_tasks() if t is not me and t not in self.jobs):
            self.fault("tasks are left over", left)
        if lost := [a.name for a in self.ais if a.healthy and not a.closed or a.answering]:
            self.fault("sessions with the AI that nobody closes", lost)


def play_at_random(seed, folder):
    worlds = []

    async def scene():
        worlds.append(World(seed, folder))
        await worlds[0].play()
    unheard = play(scene, S, M, B, state, turn)
    return worlds[0].report(unheard)


@pytest.mark.parametrize("seed", SEEDS)
def test_whatever_happens(seed, tmp_path):
    report = play_at_random(seed, tmp_path)
    assert not report, report


# ------------------------------------------------------------------ found by the seeds, each as a small scene


def small(tmp_path, scene, answers, **more):
    """A short scene by the jumping clock, with the simple stand-ins of fakes.py."""
    async def go():
        w = fakes.World(tmp_path, answers, **more)
        await scene(w)
    play(go, S, M, B, state, turn)


def the_person_ends_generations(w):
    """Let the simple driver refuse like the real one. Returns a function: the hand touches the mouse now."""
    ended, call = [-1], w.driver.call

    async def refusing(method, data=None, **p):
        if method == "act" and p["gen"] <= ended[0]:
            raise WireError("person")
        return await call(method, data, **p)
    w.driver.call = refusing

    def touch():
        ended[0] = w.driver.gen
        w.s.takeover("move")
    return touch


def test_words_said_during_a_plain_command_are_not_lost(tmp_path):
    async def scene(w):
        w.driver.act_time = .3
        w.s.submit("เปิด Chrome")
        await asyncio.sleep(.1)
        w.s.submit("then go to example dot com")
        await w.finished(20)
        await asyncio.sleep(5)
        assert any("example dot com" in t for t in w.asked), f"never told to the AI; the request ended as {w.of('task')}"
    small(tmp_path, scene, lambda t: 'done "ok"\n')


def test_half_a_line_is_never_carried_out(tmp_path):
    class Stalls(ScriptedBrain):
        async def ask(self, text, pictures=()):
            yield 'click 910 640 "Del'                  # and then nothing more, as when the network is gone
            await asyncio.sleep(1000)

    async def scene(w):
        w.s.mind = Mind(lambda: Stalls([]))
        w.s.submit("tidy up")
        await asyncio.sleep(14)
        w.s.stop()
        assert w.driver.did == [], "the rest of the line was cut off, and with it the word Delete"
    small(tmp_path, scene, [])


def test_stop_also_ends_the_sentence_that_is_being_spoken(tmp_path):
    async def scene(w):
        w.s.speech("start")
        w.s.speech("pause", "open Chrome and delete")
        await asyncio.sleep(.1)
        w.s.stop()                                      # Esc Esc, or the button
        w.s.speech("final", "open Chrome and delete my mails")
        assert not w.s.busy, "the request that was just stopped has begun again"
        w.s.speech("start")
        w.s.speech("final", "open the calendar please")
        assert w.s.busy                                 # the next sentence counts again
    small(tmp_path, scene, lambda t: 'open "Chrome"\nlook\n', per_line=.01)


def test_a_yes_that_was_begun_before_the_question_confirms_nothing(tmp_path):
    async def scene(w):
        w.s.submit("delete them")
        await w.until(lambda: w.ui.last("confirm"))
        first = w.ui.last("confirm")["id"]
        w.s.speech("start")
        w.s.speech("partial", "yes")
        await asyncio.sleep(.1)
        w.s.answer(first, True)                         # they have pressed the button as well
        await w.until(lambda: w.ui.last("confirm")["id"] != first)
        w.s.speech("final", "yes")
        await asyncio.sleep(1)
        assert len(w.driver.did) == 1, "the yes to the first question has also deleted the second thing"
    small(tmp_path, scene, ['click 1 1 "Delete"\nclick 2 2 "Delete"\n', "done\n"])


def test_a_hand_on_the_mouse_when_a_question_comes_up_does_not_spoil_the_rest(tmp_path):
    async def scene(w):
        touch = the_person_ends_generations(w)
        w.s.submit("send it")
        await w.until(lambda: w.s.card_info)
        touch()                                         # in the same instant; the driver was still armed
        w.s.answer(w.ui.last("confirm")["id"], True)
        await w.finished(60)
        assert w.driver.did == ["click 5 5", "click 6 6"], f"all refused: {w.driver.did}"
    small(tmp_path, scene, ['click 5 5 "Send"\nlook\n'] + ['click 6 6 "b"\ndone\n'] * 9)


def test_a_hand_on_the_mouse_at_the_very_end_does_not_spoil_the_next_request(tmp_path):
    async def scene(w):
        touch = the_person_ends_generations(w)
        w.s.submit("one")
        await w.finished()
        touch()                                         # it was on its way when the request ended
        w.s.submit("two")
        await w.finished(60, n=2)
        assert w.driver.did == ["click 5 5", "click 6 6"], f"all refused: {w.driver.did}"
    small(tmp_path, scene, ['click 5 5 "a"\ndone\n'] + ['click 6 6 "b"\ndone\n'] * 9)


def test_a_pause_does_not_outlive_a_plain_command(tmp_path):
    async def scene(w):
        w.driver.act_time = .3
        w.s.submit("เลื่อนลง")
        await asyncio.sleep(.1)
        w.s.submit("เดี๋ยวก่อน")
        await w.finished()
        assert not w.s.paused, "nothing runs, but the session thinks it is paused"
    small(tmp_path, scene, [])


def test_new_words_while_it_asks_whether_to_go_on_are_heard(tmp_path):
    n = itertools.count()

    async def scene(w):
        w.settings._v["go_on_after"] = 2
        w.s.submit("go")
        await w.until(lambda: w.ui.last("confirm"))
        w.s.submit("use the blue one")
        assert (await w.finished(20))["text"] == "blue"
    small(tmp_path, scene, lambda t: 'done "blue"\n' if "blue" in t else f'click {next(n)} 1 "x"\nlook\n')


def test_a_sentence_whose_end_got_lost_counts_after_a_while(tmp_path):
    async def scene(w):
        w.s.speech("start")
        w.s.speech("pause", "open Chrome and go")       # then the ears crash
        for _ in range(60):
            await asyncio.sleep(1)
            w.s.tick()
        assert not w.s.busy, f"after a minute the bar still says {w.s.state}"
    small(tmp_path, scene, lambda t: 'done "ok"\n')


@pytest.mark.parametrize("early", [1e-6, 2e-6, 3e-6])
def test_a_no_in_the_last_instant_of_a_countdown_counts(tmp_path, early):
    async def scene(w):
        cast = w.ui.cast

        def answering(event, data=None, **p):           # the no is there, but the time is up before anybody looks at it
            if event == "confirm":
                asyncio.get_running_loop().call_later(p["seconds"] - early, w.s.answer, p["id"], False)
            return cast(event, data, **p)
        w.ui.cast = answering
        w.settings.set("confirm", "countdown")
        w.s.submit("send")
        await w.finished(20)
        assert w.driver.did == [], "it was sent although the person had said no"
    small(tmp_path, scene, ['click 5 5 "Send"\n', "done\n"])


@pytest.mark.parametrize("code", ["no_key", "bad_key", "limit", "overloaded", "network", "refused", "own_brain", "too_long", "unknown", "a code that nobody knows"])
def test_every_problem_of_the_ai_has_words(tmp_path, code):
    async def scene(w):
        w.s.submit("go")
        assert (await w.finished(60))["result"] == "fail" and w.s.state == "error", f"{code}: the bar only says {w.s.text}"
    small(tmp_path, scene, lambda t: BrainError(code))


def test_a_spoken_request_is_told_once(tmp_path):
    async def scene(w):
        w.s.speech("start")
        w.s.speech("pause", "please add two empty lines")       # after a short silence it begins ...
        await w.until(lambda: w.asked)
        w.s.speech("final", "please add two empty lines")       # ... and these were all the words
        await w.finished(20)
        assert sum("two empty lines" in t for t in w.asked) == 1, "told again as if it were a new request"
    small(tmp_path, scene, ['open "Notes"\nlook\n', "done\n"], first_delay=1)


# ---- round two


def answers_late(w, *verbs):
    """The driver has carried out such a step, but its answer is still on the way; and a look takes its time, as it does."""
    call = w.driver.call

    async def slow(method, data=None, **p):
        if method == "look":
            await asyncio.sleep(.06)
        r = await call(method, data, **p)
        if method == "act" and p["a"]["verb"] in verbs:
            await asyncio.sleep(.01)
        return r
    w.driver.call = slow


def in_a_terminal(w):
    w.driver.focus = {"app": "gnome-terminal-server", "window": "~", "role": "terminal"}
    w.driver.active = {"title": "~", "app": "gnome-terminal-server", "rect": [0, 0, 1920, 1080]}


@pytest.mark.parametrize("how", ["the hand moved", "another window came", "something new was said"])
def test_a_command_that_was_typed_when_the_step_broke_off_still_needs_a_yes(tmp_path, how):
    async def scene(w):
        in_a_terminal(w)
        answers_late(w, "type")
        if how == "another window came":
            w.driver.fail["type"] = "stale"             # some of it was typed by then
        w.s.submit("clean up")
        await w.until(lambda: "type rm -rf old" in w.driver.did or not w.driver.fail and how == "another window came")
        if how == "the hand moved":
            w.s.takeover("move")
        elif how == "something new was said":
            w.s.submit("and be quick about it")
        await asyncio.sleep(10)
        assert "key enter" not in w.driver.did, "it ran without a question: the guard believes that the line is empty"
        assert w.ui.last("confirm")["kind"] == "command"
        w.s.stop()
    small(tmp_path, scene, lambda t: 'type "rm -rf old"\nkey enter\n' if "clean up" in t and "quick" not in t else 'key enter\ndone "ok"\n')


def test_a_step_that_was_done_when_the_turn_broke_off_is_told(tmp_path):
    async def scene(w):
        answers_late(w, "click")
        w.s.submit("one more, please")
        await w.until(lambda: "click 5 5" in w.driver.did)
        w.s.submit("and then close it")
        await w.finished(20)
        assert "RESULT: the line was carried out" in w.asked[-1], f"the AI does not know, and does it again: {w.asked[-1]}"
    small(tmp_path, scene, lambda t: 'done "ok"\n' if "close it" in t else 'click 5 5 "plus one"\nlook\n')


def test_a_click_while_they_still_speak_does_not_hold_the_request_up(tmp_path):
    async def scene(w):
        w.s.speech("start")
        w.s.speech("pause", "open this file please")
        await asyncio.sleep(.2)
        w.s.takeover("button")                          # they click on the file they speak of
        w.s.speech("final", "open this file please")
        await asyncio.sleep(20)
        assert w.of("task"), f"they have said everything, and the bar says {w.s.text!r}"
    small(tmp_path, scene, lambda t: 'done "ok"\n', first_delay=1)


@pytest.mark.parametrize("words", ["ครับ", "ค่ะ"])
def test_a_polite_yes_answers_a_question_of_the_ai(tmp_path, words):
    async def scene(w):
        w.s.submit("send the report")
        await w.until(lambda: w.s.card_info)
        w.s.speech("start")
        w.s.speech("final", words)
        await asyncio.sleep(5)
        assert not w.s.card_info and words in w.asked[-1], "the question is still open"
    small(tmp_path, scene, ['ask "ส่งไปที่อีเมลงานใช่ไหมครับ"\n', "done\n"])


def test_when_nobody_was_there_the_ai_is_not_told_that_they_said_no(tmp_path):
    async def scene(w):
        w.s.submit("send it")
        await w.until(lambda: w.s.card_info)
        await asyncio.sleep(w.settings["answer_wait_s"] + 5)
        w.s.resume()
        await w.finished(20, n=2)
        assert "the person said no" not in w.asked[-1], w.asked[-1]
    small(tmp_path, scene, ['click 5 5 "Send"\n', "done\n"])


def test_the_stop_button_while_listening_ends_the_sentence(tmp_path):
    async def scene(w):
        w.s.mic(True)
        w.s.speech("start")                             # the first words are known half a second later
        w.s.mic(False)                                  # while it listens the bar's stop button does both (bar.js)
        w.s.stop()
        w.s.speech("final", "open the calendar")        # what the ears had heard until then
        assert not w.s.busy, "it begins after they have pressed stop"
    small(tmp_path, scene, lambda t: "done\n")


def test_the_bar_does_not_say_listening_while_the_microphone_is_off(tmp_path):
    async def scene(w):
        w.s.mic(True)
        w.s.mic(False)
        w.s.speech("start")                             # it was on its way
        await asyncio.sleep(100)
        assert w.s.state != "listening"
    small(tmp_path, scene, [])


def test_a_problem_from_outside_does_not_take_the_question_away(tmp_path):
    async def scene(w):
        w.s.submit("send it")
        await w.until(lambda: w.s.card_info)
        w.s.report("bad_key")                           # app._watch_brain may say so at any time
        assert w.s.state == "confirm", "the bar closes the question then (bar.js), and nobody can answer it any more"
        w.s.stop()
    small(tmp_path, scene, ['click 5 5 "Send"\n', "done\n"])


def test_the_hand_may_move_on_after_a_yes(tmp_path):
    async def scene(w):
        touch, call = the_person_ends_generations(w), w.driver.call

        async def settling(method, data=None, **p):
            if method == "settle":
                await asyncio.sleep(.15)
            return await call(method, data, **p)
        w.driver.call = settling
        w.s.submit("send it")
        await w.until(lambda: w.s.card_info)
        w.s.answer(w.ui.last("confirm")["id"], True)
        await asyncio.sleep(.1)
        if [p for e, p in w.driver.casts if e == "arm"][-1]["moves"]:       # otherwise the driver does not take it for a takeover
            touch()
        await w.finished(30)
        assert len([1 for e, _ in w.ui.events if e == "confirm"]) == 1, "they have said yes, and are asked the same again"
    small(tmp_path, scene, lambda t: 'click 5 5 "Send"\ndone\n')


def test_the_next_sentence_does_not_replace_one_whose_end_got_lost(tmp_path):
    async def scene(w):
        w.s.speech("start")
        w.s.speech("pause", "open the calendar")        # then the ears crash, and are back at once
        await asyncio.sleep(2)
        w.s.speech("start")
        w.s.speech("pause", "write to Anan")
        w.s.speech("final", "write to Anan")
        await asyncio.sleep(20)
        assert any("calendar" in t for t in w.asked) and any("Anan" in t for t in w.asked), w.asked
        assert "the calendar" in w.of("task")[-1]["text"]
    small(tmp_path, scene, lambda t: 'done "both, the calendar too"\n' if "calendar" in t else 'done "only Anan"\n', first_delay=5)


def test_a_paused_request_that_cannot_go_on_says_so(tmp_path):
    async def scene(w):
        w.s.mind = Mind(lambda: Failing([]))
        w.s.submit("write to Anan")
        await asyncio.sleep(.1)
        w.s.pause()                                     # it is still waiting for a session with the AI, and there will be none
        await asyncio.sleep(5)
        assert not w.s.busy and w.s.state == "error", f"nothing runs, but the bar says {w.s.text}"

    class Failing(ScriptedBrain):
        async def start(self):
            await asyncio.sleep(1)
            raise BrainError("network")
    small(tmp_path, scene, [])


def test_an_answer_and_something_new_in_one_instant_both_count(tmp_path):
    async def scene(w):
        w.s.submit("send the report")
        await w.until(lambda: w.s.card_info)
        w.s.reply(w.ui.last("ask")["id"], "to Anan")    # the core was busy for a moment, and now gets both at once
        w.s.submit("and make it short")
        await w.finished(20)
        assert "to Anan" in w.asked[-1] and "make it short" in w.asked[-1], w.asked[-1]
    small(tmp_path, scene, lambda t: 'done "ok"\n' if "short" in t or "Anan" in t else 'ask "To whom?"\n')

