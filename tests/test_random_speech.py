"""From the sound to the deed: somebody speaks, types, presses and uses their mouse, at random, and only what they can expect of us is judged.

Real are the whole core (App with Session, Second, Hearing and Turn) and the listener of the ears. Played are the recogniser, the service that hears each
sentence once more, the driver, the bar, the AI, and the person. Every word is a number in the sound itself, so whoever hears a piece of it hears what was
really said in it, and nobody has to be told what belongs together. Time is not real, see test_random_mind.py. Now and then the screen is locked, and the
driver tells so late or not at all; or the computer sleeps for hours, in which only the clock on the wall goes on.

What a person expects, whoever hears them and however late a sentence ends (Judge):
- a stop ends everything within a moment, whoever has understood it, and whatever was said before it is over;
- nothing risky is done without a yes that came after they could see the question, and nothing after a no;
- nothing is done with what the AI knew before they said something else;
- when they have taken over, they stay in charge until they say something new;
- nothing that they said is lost, told twice or told in another order, and nothing waits longer than it must;
- a service hears whole sentences only, and none that is a plain command; and only the one that they have chosen, never one that has failed its test;
- what is said behind a screen that we know to be locked is nobody's business. After it the microphone is open exactly when it would be without the lock;
- the microphone does not close while they speak, but when nobody has said or done anything for so long, also with a request that they have paused and left;
- in the end nothing is left waiting, and nothing keeps the screen from locking.
"""
import asyncio
import itertools
import json
import random
import re
import time
import types
from collections import Counter, deque
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import numpy as np
import pytest

from khubin import host
from khubin.core import app as A
from khubin.core import brain as B
from khubin.core import hearing as H
from khubin.core import mind as M
from khubin.core import models, quick
from khubin.core import second as Z
from khubin.core import session as S
from khubin.core import state, turn
from khubin.core.brain import Usage
from khubin.core.mind import Mind
from khubin.core.ways.openai_protocol import ServiceError
from khubin.core.ways.way import Taken
from khubin.ears.listener import Listener, Words
from khubin.ears.voice import FRAME
from khubin.wire import Reply, WireError
from tests.test_random_mind import now, play

SEEDS = range(180)
MS = FRAME / 16000                      # seconds of a frame
TOKEN = re.compile(r"\b([wsqta])x?(\d+)\b")
STOPS, YESES, NOES, WAITS = ("หยุด", "stop", "พอแล้ว"), ("ส่งเลย", "yes", "ได้เลย"), ("ไม่", "no", "ไม่ต้อง"), ("เดี๋ยว", "wait")


def tokens(text):
    return [int(n) for _, n in TOKEN.findall(text)]


@dataclass(eq=False)
class Word:
    really: str
    ours: str                           # what our recogniser makes of it
    begins: int = 0                     # frames
    ends: int = 0
    fed: bool = False                   # somebody has listened to some of it


@dataclass(eq=False)
class Said:
    """Something the person has said, typed or pressed."""
    what: str                           # wish | stop | yes | no | wait | mute | noise, or typed, pressed ...
    t0: float
    t1: float
    words: list = field(default_factory=list)
    heard: bool = True                  # somebody has listened all the time
    n: int = 0                          # number of the wish in it

    @property
    def ours(self):
        return " ".join(w.ours for w in self.words if w.ours)

    @property
    def really(self):
        return " ".join(w.really for w in self.words)


# ------------------------------------------------------------------ the helpers


class Helper:
    """In the place of wire.Child."""
    parts = {}

    def __init__(self, name, argv, *, env=None, on_event=None, on_exit=None, on_log=None):
        self.name, self.on_event, self.on_exit = name, on_event, on_exit
        self.alive, self.part, self.last, self.line = False, None, 0.0, deque()

    async def start(self):
        self.alive, self.part = True, World.now.parts[self.name](World.now, self)

    async def call(self, method, data=None, *, timeout=10.0, **p):
        if not self.alive:
            raise WireError("gone")
        if method == "alive":
            raise WireError("unknown")
        try:
            return await asyncio.wait_for(getattr(self.part, "do_" + method, self.part.do)(**p), timeout)
        except asyncio.TimeoutError:
            raise WireError("timeout", method) from None

    def cast(self, event, data=None, /, **p):
        if self.alive:
            self.later(lambda: self.alive and self.part.told(event, p, data))
        return self.alive

    def later(self, what):
        """Everything between two processes arrives in order, a little later."""
        w = World.now
        self.last = max(self.last, now() + w.rng.choice([0, .0005, .001, .002, .02]))
        self.line.append(what)
        asyncio.get_running_loop().call_at(self.last, lambda: self.line.popleft()())

    def tell(self, event, data=None, **p):
        self.later(lambda: self.alive and self.on_event(event, p, data))

    def kill(self):
        self.die()

    def die(self):
        if self.alive:
            self.alive = False
            self.on_exit(1)

    async def stop(self, grace=1.5):
        self.alive = False


class Ears:
    """service.py and worker.py, with the real listener."""

    def __init__(self, w, helper):
        self.w, self.helper, w.ears = w, helper, self
        self.l = Listener(self, self.tell, self.wake)
        self.on, self.job, self.done_at = False, None, None

    async def do(self, **_):
        raise WireError("unknown")

    async def do_hello(self, **_):
        await asyncio.sleep(self.w.rng.uniform(.05, .3))
        return Reply(ready=True, mics=[{"id": "m1", "name": "Mic"}], denied=False, error=None)

    def told(self, event, p, data):
        if event == "listen":
            if self.on:
                (self.l.cut_off if p["dropped"] else self.l.finish)()
            self.on = p["on"]
        elif event == "tune":
            self.l.tune(p["end_ms"], p["sense"], p["sound"])

    def __call__(self, frame):                          # the voice detector
        return .99 if frame[0] > 0 else .01

    def forget(self):
        pass

    def feed(self, k):
        if self.on and self.helper.alive:
            self.l.feed(np.full(FRAME, k / 32768, np.float32))
        return self.on and self.helper.alive

    def tell(self, event, sound=None, **p):
        self.helper.tell(event, None if sound is None else (sound * 32768).astype("<i2").tobytes(), **p)

    def wake(self, urgent):
        if self.job and urgent and not self.job[0].still:
            self.job[1].cancel()                        # Interrupted
            self.job = None
        if not self.job and (j := self.l.job()):
            self.job = j, asyncio.get_running_loop().call_later(self.w.rng.uniform(*self.w.recognises), self.finished)

    def finished(self):
        j, self.job = self.job[0], None
        if self.helper.alive:
            hears = lambda x: " ".join(filter(None, (word.ours for word in self.w.words_in(np.rint(x * 32768)))))
            self.l.done(j, Words(hears(j.sound[j.cut:]), hears(j.sound[:j.cut])), .1)
            self.wake(False)


class Driver:
    def __init__(self, w, helper):
        self.w, self.helper, w.driver = w, helper, self
        self.gen, self.ended, self.armed, self.moves, self.after, self.frame, self.awake = 0, -1, False, True, False, 0, False

    async def do(self, **_):
        await asyncio.sleep(.01)
        return Reply(app="gedit", window="x", editable=True, changed=True, settled=True, apps=[])

    async def do_hello(self, **_):
        return Reply(scale=1)

    async def do_locked(self, **_):
        """Not always at once, and not always at all."""
        by, x = "lock" if self.w.locked else "", self.w.rng.random()
        self.w.judge.asked_at = now()
        if x < .1:
            await asyncio.sleep(9)
        elif x < .2:
            await asyncio.sleep(self.w.rng.uniform(.3, 1.9))
        elif x < .3:
            by = "uac"
        elif x < .35:
            raise WireError("unknown")
        self.w.judge.screen_is(by)
        return Reply(by=by)

    def open(self):
        if self.w.locked:
            raise WireError("locked", details={"by": "lock"})

    async def do_look(self, **_):
        self.open()
        await asyncio.sleep(self.w.rng.uniform(.06, .2))
        self.frame += 1
        front = {"title": "Inbox", "app": "x", "rect": [0, 0, 1, 1]}
        r = Reply(frame=self.frame, size=[1456, 819], k=1.0, pointer=[5, 5], active=front, windows=[], elements=[])
        r.data = b"picture"
        return r

    async def do_settle(self, gen, limit_ms=0, **_):
        await asyncio.sleep(self.w.rng.uniform(.02, .3))
        self.check(gen)
        return Reply(changed=True, settled=True)

    def check(self, gen):
        if gen < self.gen:
            raise WireError("cancelled")
        if gen <= self.ended:
            raise WireError("person")

    async def do_act(self, gen, a, **_):
        self.check(gen)
        self.open()
        if a["verb"] != "aim":
            self.w.judge.does(a)
        for _ in range(self.w.rng.choice([1, 2, 10])):
            await asyncio.sleep(.02)
            self.check(gen)
        if a["verb"] != "aim":
            self.w.judge.done(a)
        return Reply(ms=1, at=[a["x"], a["y"]])

    def told(self, event, p, data):
        if event == "gen":
            self.gen = max(self.gen, p["n"])
        elif event == "arm":
            self.armed, self.moves, self.after = p["on"], p["moves"], self.after and not p["on"]
        elif event == "awake":
            self.awake = p["on"]

    def touch(self, kind):
        if self.armed and (self.moves or kind != "move"):
            self.ended, self.armed, self.after = self.gen, False, True
            self.helper.tell("takeover", kind=kind)
        elif self.after:
            self.helper.tell("person", kind=kind)
        else:
            return False
        return True


class Bar:
    def __init__(self, w, helper):
        self.w, self.helper, w.bar = w, helper, self
        self.card, self.state, self.words = None, "idle", {}

    async def do(self, **_):
        return Reply()

    def told(self, event, p, data):
        if event in ("confirm", "ask"):
            if not self.card or self.card["id"] != p["id"]:
                self.card = {**p, "is": event, "at": now()}
            self.card["seconds"] = p.get("seconds")
            self.w.judge.asks(event, p)
        elif event == "close_card" and self.card and self.card["id"] == p["id"]:
            self.card = None
        elif event == "state":
            self.state = p["state"]
        elif event == "transcript":
            self.words = p
        elif event == "say" and "Microphone off" in p["text"]:
            self.w.judge.closes()

    def press(self, event, **p):
        self.helper.tell(event, **p)


class AI:
    """Works on whatever it was told, in order. It sees what has been done already. Its clicks name the wish that they are for."""

    def __init__(self, w):
        self.w, self.usage, self.last_used, self.healthy, self.knows, self.closed = w, Usage(), now(), True, [], False
        self.stop = asyncio.Event()

    async def start(self):
        await asyncio.sleep(.1)

    async def close(self):
        self.closed = True

    async def interrupt(self):
        self.stop.set()

    async def nap(self, seconds):
        try:
            await asyncio.wait_for(self.stop.wait(), max(seconds, 1e-4))
            return True
        except asyncio.TimeoutError:
            return False

    async def ask(self, text, pictures=()):
        self.stop, w = asyncio.Event(), self.w
        if any(line.startswith("EARLIER") for line in text.splitlines()):
            self.knows = []
        asked = [line for line in text.splitlines() if line.startswith("REQUEST")]
        self.knows += [x for line in asked for x in TOKEN.findall(line) if x not in self.knows]
        w.tell("ai", "hears", text)
        w.notes += [line for line in text.splitlines() if line.startswith("What comes now was still being said")]
        w.answered |= {n for n in w.asking if any(S.ANSWER in line for line in asked)}
        knows, half = frozenset(int(n) for _, n in self.knows), any("may still be talking" in line for line in asked)
        if await self.nap(w.rng.uniform(.5, 1.5)):
            return
        of_this = {n for x in w.app.session.task.said for n in tokens(x.text)}           # what belongs to a request that is over is over
        for line in w.answers([x for x in self.knows if int(x[1]) in of_this], knows, half):
            if await self.nap(w.rng.uniform(.01, .08)):
                return
            yield line + "\n"


# ------------------------------------------------------------------ what a person expects


BY_HAND = ("press stop", "type stop")


class Judge:
    def __init__(self, w):
        self.w, self.fault, self.cards, self.told_at, self.order, self.tasks = w, w.fault, {}, {}, [], []
        self.surely = self.perhaps = False              # would the microphone of this computer be open if nobody ever locked the screen?
        self.sign_at = {True: 0.0, False: 0.0}          # the last voice, or something they may want to answer. False: also what may have been one
        self.asked_at = self.answers = self.woke_at = 0

    # ---- when what was said, as far as anybody can hear that

    def sentences(self, *what):
        return [x for x in self.w.said if x.what in what]

    def understood(self):
        """Seconds after the end of a word or two of theirs in which even a slow recogniser has heard it."""
        return .256 + 2 * self.w.recognises[1] + .12

    def finished(self, x, end=.608):
        """When they had finished a sentence: at the first silence after it that lasts for so long. Without one they are still at it."""
        if not x.words:
            return x.t1
        t = x.t1
        for y in self.w.said:
            if y.words and t <= y.t0 < t + end + .1:
                t = y.t1
        return t + end

    def begun(self, x, end=.608):
        """When they began to speak without such a silence before it."""
        t = x.t0
        for y in reversed(self.w.said):
            if y.words and t - end - .1 < y.t1 <= t:
                t = y.t0
        return t

    def alone(self, x):
        """Is this a sentence of its own for whoever hears it? Right behind another one it would be the last word of that."""
        return not any(x.t0 - .7 < y.t1 <= x.t0 or x.t1 <= y.t0 < x.t1 + .4 for y in self.w.said if y.words) \
            and not any(x.t0 - .1 < at < x.t1 + .4 for at in self.w.changed)

    def was_heard(self, x):
        """From its beginning to its end, by the same ears and with the same microphone: a phone that goes away has cut it off."""
        return x.heard and not x.lost and not (x.words and any(x.t0 - .1 < at < self.finished(x) for at in self.w.changed))

    def known_at(self, x):
        """From when on everybody has to know of it."""
        return x.t1 + .05 if not x.words else self.finished(x) + self.understood()

    def is_stop(self, x):
        """"Enough" is an answer when the AI has asked something."""
        asked = any(c["what"] == "ask" and c["at"] < x.t0 + .12 for c in self.cards.values())
        return x.what in BY_HAND or x.what == "stop" and x.heard and not x.lost and self.alone(x) and quick.word_for(x.ours, "ask" if asked else "") == "stop"

    def stops_before(self, t):
        """Whatever has stopped us so long ago that everything has to stand still."""
        return [x for x in self.sentences("stop", *BY_HAND) if x.t1 + (self.understood() if x.words else .06) < t and self.is_stop(x)]

    def called_off(self, x, t):
        """There was a stop after it, or in the middle of it."""
        since = self.begun(x) if x.words else x.t0
        return any(s.t0 <= t and since < (self.known_at(s) if s.words else s.t1) for s in self.sentences("stop", "no more", *BY_HAND))

    # ---- the steps

    def does(self, a):
        """The hands set out to do something."""
        w, t, step = self.w, now(), self.w.steps.get((a["x"], a["y"]))
        if not step:
            return self.fault("a step that the AI has never named:", a["verb"], a["text"])
        n, kind, knows = step
        w.tell("driver", "does", kind, n)
        wish = next(x for x in w.said if x.n == n)
        for stop in self.stops_before(t):
            if wish.t1 < stop.t0 and self.was_heard(wish):
                self.fault(f"after a stop ({stop.what}) it goes on:", f"{t - stop.t1:.2f} s", stop.really, "|", wish.really)
        if kind == "s":
            self.approved(n, t)
        for x in self.sentences("wish", "typed"):
            if self.known_at(x) < t and x.n not in knows and not self.called_off(x, t) and self.was_heard(x):
                self.fault(f"a step on old knowledge ({x.what}):", n, f"{t - x.t1:.2f} s ago they said", x.really)
        touched = max((x.t1 for x in self.sentences("hand") if x.t1 < t - .06), default=0)
        if touched and not any(self.known_at(x) > touched for x in w.said if x.what not in ("hand", "noise", "no more", *BY_HAND)):
            self.fault("they have taken over, and it goes on:", n)

    def approved(self, n, t):
        """It is about to send. Is there a yes to a question about this very thing, from after they could see it, and nothing against it since?"""
        w, cards = self.w, [c for c in self.cards.values() if c["n"] == n]
        yes = [x.t1 for c in cards for x in w.said if x.what == "press yes" and x.id == c["id"]]
        yes += [x.t1 for c in cards for x in self.sentences("yes") if x.t0 >= c["at"] - .12 and x.words[0].fed and quick.word_for(x.ours, "send") == "yes"]
        yes += [c["at"] + c["wait"] for c in cards if c["wait"] and t >= c["at"] + c["wait"] - .01 and not any(
            c["at"] + .1 < x.t0 < c["at"] + c["wait"] - .3 for x in w.said if x.what != "hand" and self.was_heard(x))]
        if not yes:
            return self.fault("sent without a yes after the question:", n)
        for x in self.sentences("press no"):
            if max(yes) < x.t1 < t - .05 and x.id in {c["id"] for c in cards}:
                self.fault("sent after a no by the button:", n)
        for x in self.sentences("no"):
            if max(yes) < x.t1 and self.known_at(x) < t and x.heard and self.alone(x) and quick.word_for(x.ours, "send") == "no" and x.t0 > cards[-1]["at"]:
                self.fault("sent after a spoken no:", n)

    def done(self, a):
        n, kind, _ = self.w.steps[a["x"], a["y"]]
        if kind != "t":
            self.w.did.append(n)
        else:
            self.w.ticks[n] += 1

    def asks(self, event, p):
        self.w.tell("bar", event, p["id"], p.get("detail") or p.get("text"))
        if event == "confirm" and p["id"] in self.cards:
            self.cards[p["id"]]["wait"] = p["seconds"]
        else:
            n = self.w.sending if p.get("kind") == "send" else 0
            self.cards[p["id"]] = {"id": p["id"], "what": event, "n": n, "at": now(), "wait": p.get("seconds")}

    # ---- the microphone of this computer

    def sign(self, sure=True):
        for x in (True, False) if sure else (False,):
            self.sign_at[x] = now()

    def switched(self, on):
        """By themselves, or because they speak into a phone."""
        self.surely = self.perhaps = on
        self.sign()

    def silence(self):
        """Has nobody said or done anything for so long that it closes by itself?"""
        s, most = self.w.app.session, self.w.app.settings["mic_off_s"]
        self.surely &= now() - self.woke_at > 1.2 or not most           # whatever they do in the first second after a sleep may count as before it
        if most and not (s.busy and (not s.paused or s._soft_pause)) and not s.card_info:       # after a mere nudge of the mouse it goes on by itself
            self.surely &= now() - self.sign_at[True] < most - .3
            self.perhaps &= now() - self.sign_at[False] < most + 2.5 or s.second.waiting or now() - self.woke_at < 1.2
        if (self.w.app._listens_here or s.mic_waits) and now() - max(self.asked_at, self.sign_at[True]) > 4.5:
            self.fault("nobody asks any more whether the screen is locked")
            self.asked_at = now()

    def screen_is(self, by):
        """The driver has told how it is."""
        self.answers += 1

        def look(n=self.answers):
            app, s, here = self.w.app, self.w.app.session, self.w.app._listens_here
            if n != self.answers or by != ("lock" if self.w.locked else ""):
                return                                  # it was another one just now, or is by now
            if by and here:
                self.fault("it listens behind the locked screen")
            elif not by and self.surely and not here and "ears" not in app.given_up | app.starting:      # they had died too often, and get another chance
                self.fault("the microphone is closed, and nobody has closed it")
            elif not by and here and not self.perhaps:
                self.fault("the microphone is open, and would be closed without the lock:", s.state, s.second.waiting, s.busy)
        asyncio.get_running_loop().call_later(.05, look)

    # ---- the words

    def service_hears(self, sound, own):
        """What goes to somebody else: whole sentences, and nothing that we understand by ourselves."""
        if self.w.app.session.mic_waits:
            self.fault("a service hears something behind the locked screen:", own)
        heard = [x for x in self.w.words_in(np.frombuffer(sound, "<i2"), least=.5) if x.really]
        if not heard:
            return self.fault("a service hears a silence:", own)
        if quick.word_for(own) is not None:
            self.fault("a service hears a plain command:", own)
        spoken = [x for x in self.w.said if x.words and x.what != "noise"]
        x = next(x for x in spoken if heard[0] in x.words)
        since, words = self.begun(x), [word for y in spoken if y.t0 >= self.begun(x) for word in y.words]
        before = words[:words.index(heard[0])]
        earlier = [word for y in spoken if y.t0 >= self.begun(x, max(self.w.latest, .608)) for word in y.words]
        parts = before, earlier[:earlier.index(heard[0])]
        plain = any(quick.word_for(" ".join(getattr(word, who) for word in part)) for who in ("ours", "really") for part in parts)
        if any(since - .1 < at < now() for at in self.w.breaks) or not x.heard or plain \
                or now() - self.begun(x, max(self.w.end, .608)) > Z.PATIENCE:
            return                                      # they or we have broken it in two, or it is long, or it began with a "no" that waited for nobody
        if heard[0] is not x.words[0]:
            self.fault("a service hears a sentence without its beginning:", " ".join(word.really for word in heard))
        if heard != words[len(before):len(before) + len(heard)]:
            self.fault("a service hears a sentence with a hole:", " ".join(word.really for word in heard))

    def session_knows(self):
        """Called again and again: which wishes has the session taken over by now?"""
        t = self.w.app.session.task
        if t and not any(t is x for x in self.tasks):
            self.tasks.append(t)
        for x in t.said if t else ():
            for n in tokens(x.text):
                if n not in self.told_at:
                    self.told_at[n] = now()
                    self.order.append(n)

    def watch(self):
        """Once in a while: has every stop stopped it, and is nobody waited for too long?"""
        w, t, s = self.w, now(), self.w.app.session
        for stop in self.stops_before(t):
            if stop not in w.settled:
                w.settled.add(stop)
                if s.busy and s.task.started < stop.t0 and not any(x.t0 > stop.t1 for x in self.sentences("go on")):          # that one begins again
                    self.fault(f"after a stop ({stop.what}) the old request still runs:", f"{t - stop.t1:.2f} s", stop.really)
        for x in self.sentences("wish", "typed"):
            most = .1 if x.what == "typed" else self.understood() + (Z.PATIENCE if w.service else 0) + .3
            if x not in w.settled and t > self.finished(x, max(w.latest, .608)) + most:
                w.settled.add(x)
                if x.n not in self.told_at and not self.called_off(x, t) and self.was_heard(x):
                    self.fault(f"nobody knows of it ({x.what}):", f"{most:.1f} s later", x.really)

    def closes(self):
        """The microphone, by itself."""
        quiet, just_now = now() - self.sign_at[True], any(x.words and x.t0 > now() - .3 for x in self.w.said)
        if quiet < self.w.app.settings["mic_off_s"] - 1 and now() - self.woke_at > 1.2 and not just_now:
            self.fault("the microphone closes:", f"{quiet:.1f} s after the last sign of them")

    def in_the_end(self):
        w, s = self.w, self.w.app.session
        times = Counter(n for t in self.tasks for x in t.said if x.told for n in set(tokens(x.text)))
        for note in w.notes:                            # the AI hears why it hears that again
            times.subtract(set(tokens(note)))
        for n, k in times.items():
            x = next(x for x in w.said if x.n == n)
            if k > 1 and not x.lost and not any(self.begun(x) < y.t1 < self.known_at(x) for y in self.sentences("typed", "no more", *BY_HAND) if y is not x):
                self.fault("told twice:", x.really, [x.text for t in self.tasks for x in t.said if n in tokens(x.text)])
        for n, k in Counter(w.did).items():
            if k > 1:
                self.fault("done twice:", n)
        said = {x.n: x for x in w.said if x.n}
        for n in self.told_at:
            if said[n].words and not any(word.fed for word in said[n].words):
                self.fault("it was heard while nobody listened:", said[n].really)
        for a, b in itertools.pairwise([said[n] for n in self.order]):
            if self.known_at(b) < a.t0:
                self.fault(f"told in another order ({a.what} before {b.what}):", a.really, "|", b.really)
        if s.second.waiting or s.second._line or s.second._before or s.mic_waits:
            self.fault("something waits for ever")
        if w.bar.words.get("wait"):
            self.fault("the bar still shows that somebody listens")
        if s.busy and not s.paused and not s.card_info:
            self.fault("it never comes to an end:", s.state)


# ------------------------------------------------------------------ the scene


class World:
    now = None
    parts = {"ears": Ears, "driver": Driver, "ui": Bar}

    def __init__(self, seed, **fixed):
        r = self.rng = random.Random(seed)
        World.now, self.seed = self, seed
        self.end = self.latest = fixed.get("end") or r.choice([.4, .6, .6, .6, 1.2, 2, 3, 3])       # latest: of all that were set
        self.service = fixed.get("service", r.choice([None, "quick", "quick", "slow", "silent", "shaky"]))
        self.recognises = r.choice([(.02, .08), (.05, .15), (.2, .45)])
        self.said, self.steps, self.did, self.ticks, self.refused, self.answered, self.asking = [], {}, [], Counter(), set(), set(), set()
        self.sending, self.notes, self.settled, self.faults, self.story = 0, [], set(), [], deque(maxlen=3000)
        self.numbers, self.places = itertools.count(1), itertools.count(1)
        self.words, self.air, self.at, self.mouth_free, self.breaks, self.changed = {}, {}, 0, 0.0, [], []
        self.locked, self.behind, self.slept = False, False, 0.0        # behind: the microphone is closed because of the lock
        self.good = {9}                                 # the ports of those who have passed the test sentence and whom they have not left since
        self.judge = Judge(self)

    def tell(self, who, *what):
        self.story.append(f"{now() - 1000:8.3f} {who:7} " + " ".join(str(x).replace("\n", " | ")[:220] for x in what))

    def fault(self, *what):
        self.tell("!!!!!", *what)
        self.faults.append(" ".join(map(str, what)))

    def report(self, unheard=()):
        wrong = self.faults + [f"nobody looked at an exception: {u}" for u in unheard]
        if not wrong:
            return ""
        lines = list(self.story)
        first = next((i for i, line in enumerate(lines) if "!!!!!" in line), len(lines))
        about = f"seed {self.seed} (end {self.end}, service {self.service}, ours {self.recognises})"
        return "\n".join([f"{about}: " + "; ".join(dict.fromkeys(wrong)), *lines[max(0, first - 45):first + 6]])

    def words_in(self, sound, least=.6):
        """The words in a piece of sound, as far as enough of each is there."""
        k, n = np.unique(sound[sound > 0], return_counts=True)
        there = {int(i): c for i, c in zip(k, n)}
        return [self.words[i] for i in sorted(there) if there[i] >= least * FRAME * (self.words[i].ends - self.words[i].begins)]

    # ---- the AI and the service

    def answers(self, wishes, knows, half):
        r, out = self.rng, []
        for kind, n in wishes:
            n = int(n)
            if n in self.did or n in self.refused or kind == "a":
                continue
            if kind == "q" and n not in self.answered:
                self.asking.add(n)
                return [*out, f'ask "what about q{n}?"']
            for i in range(self.ticks[n], 12) if kind == "t" else range(1):
                k = next(self.places)
                x, y = k % 1400, 5 + k // 1400
                self.steps[x, y] = n, kind, knows
                out.append(f'click {x} {y} "{"Send" if kind == "s" else f"do {kind}{n}"}"')
            if kind == "s":
                self.sending = n
                return [*out, "look"]
        return out + ["look"] if out else ['say "hm"', 'done "ok"'] if r.random() < .3 else ['done "ok"']

    async def transcribe(self, line, sound, key="", thai=False):
        r, h, port = self.rng, self.app.settings["hearing"], urlsplit(line.service.base).port
        if h["way"] == "own" or urlsplit(h["of"]["other"]["address"]).port != port or port not in self.good:
            self.fault("somebody hears it who has failed, or whom they have left:", port, h)
        words = self.words_in(np.frombuffer(sound, "<i2"))
        slow = {"quick": (.1, .9), "slow": (1, 7), "silent": (9, 99), "shaky": (.2, 4)}[self.service]
        await asyncio.sleep(r.uniform(*slow))
        x = r.random()
        if self.service == "shaky" and x < .3:
            if x < .1:
                raise ServiceError("network", "", "line")
            for said in self.said:
                said.lost |= any(word in words for word in said.words)          # nobody can tell any more what they have said
            return r.choice(["ครับ", "yes", "ส่งเลย", "กด enter", "", "ขอบคุณที่รับชมครับ"]), 0.0
        return " ".join(word.really for word in words), 0.0

    # ---- the person

    def speak(self, what, words, gaps=(), n=0):
        """The words come into the air from now on. gaps: silences in frames behind some of them. Returns when they have said it."""
        r, at = self.rng, self.at + 1
        said = Said(what, 0, 0, n=n)
        for i, (really, ours) in enumerate(words):
            k = len(self.words) + 1
            word = self.words[k] = Word(really, ours, at, at := at + r.randrange(8, 15))
            for f in range(word.begins, word.ends):
                self.air[f] = k
            said.words.append(word)
            at += dict(gaps).get(i, r.choice([0, 0, 1, 2]))
        said.t0, said.t1 = 1000 + self.at0 + said.words[0].begins * MS, 1000 + self.at0 + said.words[-1].ends * MS
        said.lost = False
        self.said.append(said)
        self.tell("person", "says", what, said.really, "" if said.ours == said.really else f"(ours: {said.ours})", f"until {said.t1 - 1000:.2f}")
        self.mouth_free = said.t1
        return said

    def deed(self, what, really="", n=0, **more):
        self.breaks.append(now())
        x = Said(what, now(), now(), [], True, n)
        x.words = [Word(really, really)] if really else []
        x.lost, x.id = False, more.get("id")
        self.said.append(x)
        self.tell("person", what, really, more or "")
        x.words = []
        x.__dict__["text"] = really
        return x

    def wish(self):
        """Some words with a number in it, and how ours hears them."""
        r, n = self.rng, next(self.numbers)
        kind = r.choice("wwwssqtt")
        middle = r.choice([["please", "do"], ["ช่วย", "แก้"], ["now", "take", "the", "one"], ["and"]])
        words = [*middle, f"{kind}{n}", *r.choice([[], [], ["as", "well"], ["for", "me", "and", "be", "quick"]])]
        if r.random() < .2:
            words = [r.choice(["ไม่ใช่", "no"]), *words]
        bad = r.random() < .4

        def ours(w):
            if not bad:
                return w
            return f"{kind}x{n}" if w == f"{kind}{n}" else w[:-1] + "ษ" if len(w) > 2 and r.random() < .4 else w
        return n, [(w, ours(w)) for w in words]

    def gaps(self, words):
        r = self.rng
        out = {i: r.randrange(9, 10 if self.end < .6 else 16) for i in range(len(words) - 1) if r.random() < .15}
        if self.end > .7 and len(words) > 2 and r.random() < .4:                        # they think, but not for as long as they have set
            out[r.randrange(len(words) - 1)] = r.randrange(22, int((self.end - .25) / MS))
        return out

    async def talks(self):
        r = self.rng
        while True:
            await asyncio.sleep(max(0, self.mouth_free - now()) + r.choice([.05, .3, .7, .9, 1.5, 3, 6]))
            x, card = r.random(), self.bar.card
            pick = lambda words, wrong: (word := r.choice(words), word if r.random() < .85 else wrong)
            if x < .16:
                self.speak("stop", [pick(STOPS, "ยูส")])
            elif x < .2:
                self.speak("wait", [pick(WAITS, "เดียว")])
            elif x < .24:
                self.speak("go on", [("ทำต่อ", "ทำต่อ")])
            elif x < .27:
                self.noise()
            elif card and card["is"] == "confirm" and x < .75:
                self.speak("yes", [pick(YESES, "สงสัย")]) if x < .6 else self.speak("no", [pick(NOES, "ไหม")])
            elif x < .3:
                self.speak("yes", [pick(YESES, "สงสัย")])
            else:
                n, words = self.wish()
                self.speak("wish", words, self.gaps(words).items(), n)

    def noise(self):
        """A cough: the detector takes it for a voice, and there is no word in it."""
        k = len(self.words) + 1
        word = self.words[k] = Word("", "", self.at + 1, self.at + 1 + self.rng.randrange(2, 9))
        for f in range(word.begins, word.ends):
            self.air[f] = k
        self.said.append(Said("noise", now(), now() + (word.ends - word.begins) * MS, [word]))
        self.said[-1].lost = False
        self.mouth_free = now() + .3
        self.tell("person", "coughs")

    async def types(self):
        r, s = self.rng, self.app.session
        while True:
            await asyncio.sleep(r.choice([.5, 2, 4, 8, 15]))
            if r.random() < .5:
                for _ in range(r.choice([1, 2, 4])):
                    self.bar.press("drafting", on=True)
                    await asyncio.sleep(r.uniform(.2, 1))
            x = r.random()
            if x < .15:
                self.deed("type stop", "หยุด")
                s.submit("หยุด")
            else:
                n, words = self.wish()
                text = " ".join(w for w, _ in words)
                self.deed("typed", text, n)
                s.submit(text)
            self.bar.press("drafting", on=False)

    async def presses(self):
        r, app = self.rng, self.app
        while True:
            await asyncio.sleep(r.uniform(.1, 1.5))
            x, card = r.random(), self.bar.card
            if card and now() - card["at"] < .35:
                continue
            if card and card["is"] == "confirm" and x < .5:
                yes = x < .35
                self.deed("press yes" if yes else "no more" if card["kind"] == "long" else "press no", id=card["id"])
                app._on_ui("answer", {"id": card["id"], "yes": yes}, None)
                if not yes:
                    self.refused.add(self.judge.cards[card["id"]]["n"])
            elif card and card["is"] == "ask" and x < .3 and not any(x.what == "typed" and x.t1 > now() - .4 for x in self.said):
                n = next(self.numbers)
                there = app.session.card_info                       # a stop, or what was said, may have closed it just now
                self.deed("typed", f"take a{n}", n).lost = not there or there["id"] != card["id"]
                app._on_ui("reply", {"id": card["id"], "text": f"take a{n}"}, None)
            elif self.bar.state in ("paused", "error") and x < .2:
                self.deed("go on")
                app._on_ui("resume", {}, None)
            elif x < .56 and x > .53:
                self.deed("press stop")
                if app.session.mic_on and r.random() < .5 and not self.locked:
                    self.judge.switched(False)
                    app._on_ui("mic", {"on": False}, None)          # the bar's button does both while it listens
                (lambda: app._on_ui("stop", {}, None) if r.random() < .5 else app._on_driver("esc2", {}, None))()
            elif self.locked:
                pass                                                # from here on they need this computer, and not only a phone
            elif x > .97:
                kind = r.choice(["key", "button", "move", "move"])
                if self.driver.touch(kind) and kind != "move":
                    self.deed("hand", kind)
            elif x > (.955 if app.session.mic_on else .7):
                self.breaks.append(now())
                self.judge.switched(not app.session.mic_on)
                app._on_ui("mic", {"on": not app.session.mic_on}, None)

    async def changes(self):
        r, app = self.rng, self.app
        while True:
            await asyncio.sleep(r.uniform(3, 25))
            x = r.random()
            self.breaks.append(now())
            if x < .25:
                self.tell("world", "the ears die")
                self.lose_the_sentence()
                self.judge.sign(False)
                self.ears.helper.die()
            elif x < .5 and self.service:
                own = app.settings["hearing"]["way"] == "own"
                self.good |= {9}
                app.change("hearing", self.chosen if own else {"way": "own", "of": self.chosen["of"]})
                self.tell("world", "another one listens:", app.settings["hearing"]["way"])
            elif x < .6:
                self.end = r.choice([.4, .6, 1.2, 2, 3])
                self.latest = max(self.latest, self.end)
                app.change("sentence_end_s", self.end)
                self.tell("world", "a sentence ends after", self.end)
            elif x < .8:
                self.changed.append(now())
                on = app.mic_source != "remote" or not app.session.mic_on
                self.judge.switched(False)
                A.RemoteHub(app).listen(on, dropped=not on and r.random() < .5, device="Phone")
            elif self.service:
                do = r.choice(["connect", "connect", "disconnect", "look"])
                self.tell("world", "in the settings:", do)
                if do == "disconnect":
                    self.good.clear()
                app.hearing.do({"do": do, "way": "other", "address": f"http://127.0.0.1:{r.randrange(9, 14)}", "key": "", "model": "m"})

    def lose_the_sentence(self):
        """Nobody can expect anything of what they are saying now."""
        for said in self.said:
            said.lost |= bool(said.words) and said.t0 < now() < self.judge.finished(said, max(self.end, .608)) + 1

    async def goes_away(self):
        """They lock the screen, or close the laptop. Somebody else in the room goes on talking, or they do, with a phone in their hand."""
        r = self.rng
        while True:
            await asyncio.sleep(r.choice([1, 3, 8, 20]))
            if r.random() < .8 or self.mouth_free > now():
                self.locked = True
                self.tell("world", "the screen is locked")
                await asyncio.sleep(r.choice([.5, 3, 6, 12, 30]))
                self.locked = False
                self.tell("world", "the screen is open again")
            else:
                hours = r.choice([20, 30_000])
                self.tell("world", "the computer sleeps for", hours)
                self.lose_the_sentence()
                self.breaks.append(now())
                self.slept += hours
                self.judge.sign_at = {sure: at - hours for sure, at in self.judge.sign_at.items()}
                self.judge.woke_at = now()

    # ---- the clockwork

    async def sound(self):
        """Every 32 ms a frame of it."""
        self.at0 = now() - 1000
        speaking = []
        while True:
            await asyncio.sleep(max(0, 1000 + self.at0 + self.at * MS - now()))
            hears = self.ears.feed(k := self.air.pop(self.at, 0))
            if k and hears:
                self.words[k].fed = True
                self.judge.sign(bool(self.words[k].really))
            if not hears:
                for x in self.said[-20:]:
                    if x.words and x.t0 - .1 < now() < x.t1 + .3:
                        x.heard = False
            self.at += 1

    async def watches(self):
        while True:
            self.judge.session_knows()
            self.judge.watch()
            self.judge.silence()
            await asyncio.sleep(.02)

    async def play(self, seconds):
        S.time = H.time = types.SimpleNamespace(monotonic=now, time=lambda: 1.7e9 + now() + self.slept, strftime=time.strftime, localtime=time.localtime)
        app = self.app = A.App()
        app.mind = app.session.mind = Mind(lambda: AI(self))
        begin = app.session._run

        def runs(t, *a, **k):
            self.tell("core", "request", [x.text for x in t.said])
            begin(t, *a, **k)
            self.judge.session_knows()
        app.session._run = runs
        finish = app.session._finish

        def ends(t):
            if t.outcome and (t.outcome[0] == "fail" or t.outcome == ("stopped", app.session.tr("no_answer"))):
                self.deed("no more", t.outcome[1])
            self.judge.sign(app.session.task is t)
            finish(t)
        app.session._finish = ends
        for name in ("stop", "_pause"):
            def noted(*a, _call=getattr(app.session, name), **k):
                self.judge.sign()
                _call(*a, **k)
            setattr(app.session, name, noted)

        def mic(on, *a, _call=app.session.mic, **k):
            if self.behind or k.get("locked"):
                self.changed.append(now())
                self.breaks.append(now())
            if self.behind and on:
                self.judge.sign()                       # they are back, and have the whole time again
            self.behind = k.get("locked", False)
            self.tell("core", "microphone", on, k)
            _call(on, *a, **k)
        app.session.mic = mic
        for name in ("_add", "submit"):
            def followed(*a, _call=getattr(app.session, name), **k):
                _call(*a, **k)
                self.judge.session_knows()
            setattr(app.session, name, followed)
        await asyncio.gather(*(app._start(name) for name in ("driver", "ui", "ears")))
        app.ready.set()
        self.chosen = {"way": "other", "of": {"other": {"address": "http://127.0.0.1:9", "model": "m", "seconds": .5}}}
        app.change("sentence_end_s", self.end)
        for key, *values in (("mic_off_s", 0, 5, 60, 60), ("start_early", True, True, False), ("confirm", "ask", "countdown"), ("countdown_s", 3, 5),
                             ("go_on_after", 5, 40), ("answer_wait_s", 30, 300), ("hand_wait_s", .5, 1.6, 10)):
            app.change(key, self.rng.choice(values))
        if self.service:
            app.change("hearing", self.chosen)
        app.visible = True
        self.judge.switched(True)
        app.listen_here(True)
        jobs = [asyncio.create_task(x) for x in (app._tick(), self.sound(), self.watches())]
        actors = [asyncio.create_task(x) for x in (self.talks(), self.types(), self.presses(), self.changes(), self.goes_away())]
        await asyncio.sleep(seconds)
        for x in actors:
            x.cancel()
        self.locked = False
        self.tell("world", "from now on nobody does anything")
        await asyncio.sleep(90)
        self.judge.in_the_end()
        if app.session.paused:
            jobs.pop(1).cancel()                        # nobody has to hear the silence
            await asyncio.sleep(330)
            if self.driver.awake:
                self.fault("a request that they have paused and left keeps the screen from locking")
        app.session.stop()
        for x in jobs:
            x.cancel()
        await asyncio.sleep(1)
        for x in [*app._chores]:
            x.cancel()
        await app.mind.close()
        await app.hearing.close()
        await asyncio.sleep(400)


def scene(seed, folder, monkeypatch, seconds=40, **fixed):
    (folder / "config").mkdir(mode=0o700, exist_ok=True)
    known = {"first": {"agreed": 1, "past": [], "done": True}, "ai": {"way": "", "of": {}, "agreed": []}, "language": "en"}
    (folder / "config/settings.json").write_text(json.dumps(known))
    monkeypatch.setenv("KHUBIN_HOME", str(folder))
    monkeypatch.setattr(host, "desktop_is_gone", lambda: False)
    monkeypatch.setattr(models, "there", lambda files, folder: True)
    monkeypatch.setattr(A, "Child", Helper)
    monkeypatch.setattr(A.brain, "load", lambda: B.ScriptedBrain)

    async def key_and_purses(self, use):
        return "", []

    async def awake(line, key):
        await asyncio.sleep(World.now.rng.uniform(.1, 2))
        if World.now.service == "silent":
            raise ServiceError("network", "", "slow")

    async def transcribe(line, sound, key="", thai=False):
        return await World.now.transcribe(line, sound, key, thai)

    async def ask(self, sound, own, _ask=H.Hearing.ask):
        World.now.judge.service_hears(sound, own)
        return await _ask(self, sound, own)

    async def connect(who, given, before, thai, tell):
        await asyncio.sleep(World.now.rng.uniform(.1, 3))
        about, good = {"address": given["address"], "model": "m"}, World.now.rng.random() < .5
        World.now.good |= {urlsplit(given["address"]).port} if good else set()
        World.now.breaks.append(now())                  # another one listens from here on
        return Taken(good, ("ok", "ok"), about=about | {"seconds": .5} if good else about, code="" if good else "network")

    async def at_leisure(what, *a):
        await asyncio.sleep(World.now.rng.uniform(0, .5))
        return what(*a)

    async def nobody(*_):
        return []
    monkeypatch.setattr(H.Hearing, "_key_and_purses", key_and_purses)
    monkeypatch.setattr(H.Hearing, "ask", ask)
    monkeypatch.setattr(H.hearers, "awake", awake)
    monkeypatch.setattr(H.hearers, "connect", connect)
    monkeypatch.setattr(H.hearers, "nearby", nobody)
    monkeypatch.setattr(H.Hearing, "_models_of_other", nobody)
    monkeypatch.setattr(H, "key_for", lambda base: ("", ""))
    monkeypatch.setattr(H.keys, "forget", lambda name: World.now.rng.random() < .8)
    monkeypatch.setattr(asyncio, "to_thread", at_leisure)
    monkeypatch.setattr(H.Line, "transcribe", transcribe)
    worlds = []

    async def go():
        worlds.append(World(seed, **fixed))
        await worlds[0].play(seconds)
    unheard = play(go, A, S, M, B, state, turn, Z, H)
    return worlds[0].report(unheard)


@pytest.mark.parametrize("seed", SEEDS)
def test_what_a_person_expects(seed, tmp_path, monkeypatch):
    report = scene(seed, tmp_path, monkeypatch)
    assert not report, report
