"""Khubin's main process with helpers that die, hang, answer late, write nonsense or talk without end, and with people who
switch things on and off faster than they can happen.

The helpers are this same file, started as a program. The event `behave` tells one how to go wrong.
"""
import asyncio
import gc
import itertools
import json
import os
import random
import socket
import sys
import time

from khubin.wire import Child, Conn, WireError


# ------------------------------------------------------------------ the helpers


def helper(name: str) -> None:
    """Answers like the real one and does nothing, until it is told to go wrong."""
    conn, frame, how = Conn(), 0, dict(x.split("=") for x in os.environ.get(f"STUB_{name}", "").split(",") if x)
    log = open(f"{os.environ['STUB_LOG']}.{name}", "a", buffering=1)
    log.write(json.dumps(["pid", os.getpid()]) + "\n")
    hello = {"driver": {"screen": [3840, 2160], "scale": 2}, "ui": {}, "ears": {"ready": True, "mics": [], "error": None}}[name]

    def write(data: bytes) -> None:
        conn._w.write(data)
        conn._w.flush()

    for m, _ in conn.messages():
        what, p = m.get("e") or m["m"], m.get("p") or {}
        log.write(json.dumps([what, p]) + "\n")
        if what == "die":
            os._exit(9)
        elif what == "behave":
            how = {} if p.get("well") else how | p
            if p.get("nonsense"):
                write(b"[5]\n5\n")
            if p.get("half"):
                write(b'{"e":"takeover","bin":100}\nonly this')
                os._exit(9)
            if p.get("closed"):
                os.close(conn._w.fileno())
            if p.get("deaf"):
                time.sleep(1000)
            for i in range(p.get("flood", 0)):
                conn.event("level", v=i % 7)
            if p.get("say"):
                conn.event(p["say"])
            if "mics" in p:
                hello["mics"] = p["mics"]
        if "id" not in m:
            continue
        mood = how.pop(what, "") if what != "hello" else how.get(what, "")
        if mood == "die":
            os._exit(9)
        elif mood == "hang":
            time.sleep(1000)
        elif mood == "late":
            time.sleep(.5)
        if what == "hello":
            conn.answer(m["id"], hello)
            if name == "ui":
                conn.event("ready", bar=11, overlay=12)
        elif what in ("look", "where"):
            frame += what == "look"
            where = {"id": 1 + frame // 3 % 2, "x": 0, "y": 0, "w": 1920, "h": 1080, "scale": 2}         # they go from one monitor to the other
            conn.answer(m["id"], where if what == "where" else {"frame": frame, "size": [1920, 1080], "k": 2, "pointer": [1, 1], "active": None, "windows": [], "elements": [],
                                                                "where": where}, b"jpeg" if what == "look" else None)
        elif what == "focused":
            conn.answer(m["id"], {"app": "Google-chrome", "window": "x"})
        else:
            conn.answer(m["id"], {})


if __name__ == "__main__":
    helper(sys.argv[1])
    sys.exit()


import pytest  # noqa: E402

from khubin import host  # noqa: E402
from khubin.core import app as A  # noqa: E402
from khubin.core.brain import ScriptedBrain  # noqa: E402
from khubin.remote import address, server  # noqa: E402
from tests.dial import dial  # noqa: E402


# ------------------------------------------------------------------ Khubin with these helpers


class NoEyes:
    async def start(self):
        return False

    async def close(self):
        pass


@pytest.fixture
def place(home, monkeypatch) -> "Place":
    monkeypatch.setenv("STUB_LOG", str(home / "log"))
    monkeypatch.setenv("PYTHONPATH", os.getcwd())
    monkeypatch.setattr(host, "desktop_is_gone", lambda: False)         # there is no screen here
    monkeypatch.setattr(A, "Eyes", NoEyes)
    monkeypatch.setattr(A.brain, "load", lambda: ScriptedBrain)
    monkeypatch.setattr(A.App, "helper_command", lambda self, name: [sys.executable, __file__, name])
    return Place(home, monkeypatch)


class Place:
    """A running Khubin and what its helpers were told."""

    def __init__(self, folder, patch):
        self.folder, self.patch, self.app, self.task = folder, patch, None, None
        self.brains, self.answers = [], lambda text: 'click 5 5 "x"\ndone "ok"\n'
        self.speed = {"first_delay": .02}
        patch.setattr(A.App, "_new_brain", lambda _app: self._brain())

    def _brain(self):
        self.brains.append(b := ScriptedBrain(lambda text: self.answers(text), **self.speed))
        return b

    async def start(self, wait=True):
        self.app = A.App()
        self.task = asyncio.create_task(self.app.run())
        if wait:
            await asyncio.wait_for(self.app.ready.wait(), 15)
            await self.until(lambda: self.told("ui", "state"))
        return self.app

    async def end(self, seconds=8):
        """Quit; returns how long it took. Nothing may be left of it."""
        began = time.monotonic()
        self.app.quitting.set()
        await asyncio.wait_for(asyncio.shield(self.task), seconds)
        took = time.monotonic() - began
        await self.until(lambda: not self.alive(), 3)
        return took

    def lines(self, helper):
        try:
            return [json.loads(x) for x in open(self.folder / f"log.{helper}")]
        except FileNotFoundError:
            return []

    def told(self, helper, what):
        return [p for name, p in self.lines(helper) if name == what]

    def alive(self):
        """Which helper processes there are now."""
        out = []
        for helper in ("driver", "ui", "ears"):
            for p in self.told(helper, "pid"):
                try:
                    os.kill(p, 0)
                    out.append((helper, p))
                except ProcessLookupError:
                    pass
        return out

    def behave(self, helper, **how):
        self.app.children[helper].cast("behave", **how)

    async def until(self, what, seconds=5, why="waited too long"):
        for _ in range(int(seconds * 100)):
            if what():
                return
            await asyncio.sleep(.01)
        raise AssertionError(why() if callable(why) else why)

    async def ask(self, method, **p):
        r, w = await dial()
        w.write(json.dumps({"id": 1, "m": method, "p": p}).encode() + b"\n")
        out = json.loads(await asyncio.wait_for(r.readline(), 5))
        w.close()
        return out


@pytest.fixture
async def khubin(place):
    await place.start()
    yield place
    if not place.task.done():
        await place.end()


# ------------------------------------------------------------------ a helper goes wrong


async def test_the_driver_dies_in_the_middle_of_a_request_and_it_can_be_tried_again(khubin):
    app = khubin.app
    khubin.behave("driver", act="die")
    app.session.submit("do it for me")
    await khubin.until(lambda: not app.session.busy)
    assert app.session.state == "error"
    await khubin.until(lambda: len(khubin.told("driver", "hello")) == 2)
    app.session.resume()
    await khubin.until(lambda: app.session.state == "done", why=lambda: app.session.text)


@pytest.mark.parametrize("how", ["nonsense", "half", "closed"])
async def test_a_helper_that_can_no_longer_be_understood_is_started_again(khubin, how):
    """nonsense: valid JSON that is no message; half: it dies in the middle of one; closed: no more output, but it stays."""
    khubin.patch.setattr("khubin.wire.LAST_WORDS", .3, raising=False)
    khubin.behave("driver", **{how: True})
    await khubin.until(lambda: len(khubin.told("driver", "hello")) == 2, 8, "nobody has noticed, it is never started again")
    assert (await khubin.app.driver.call("focused", timeout=2))["app"]


async def test_a_hanging_helper_is_ended_and_late_answers_do_no_harm(khubin):
    app = khubin.app
    khubin.patch.setattr(A, "HUNG", .3)
    khubin.behave("driver", focused="late")             # half a second, but nobody waits that long
    with pytest.raises(WireError, match="did not answer"):
        await app.driver.call("focused", timeout=.1)
    r = await app.driver.call("look", timeout=2)        # the late answer comes before this one, and must not be taken for it
    assert r["frame"] and r.data == b"jpeg"
    khubin.behave("driver", look="hang")
    with pytest.raises(WireError):
        await app.driver.call("look", timeout=.3)
    await khubin.until(lambda: len(khubin.told("driver", "hello")) == 2)


async def test_a_bar_that_hangs_is_noticed(khubin):
    """Nothing is ever asked of the bar after its start. When it freezes, nobody can press stop in it any more."""
    pid = khubin.told("ui", "pid")[-1]
    khubin.patch.setattr(A, "PULSE", .2, raising=False)
    khubin.patch.setattr(A, "HUNG", .5)
    khubin.behave("ui", deaf=True)
    await khubin.until(lambda: khubin.told("ui", "pid")[-1] != pid, 4, "it stays frozen for ever")


async def test_a_flood_from_a_helper_does_not_drown_a_stop(khubin):
    app = khubin.app
    khubin.answers = lambda text: 'click 5 5 "x"\nlook\n'
    app.session.submit("go on and on")
    await khubin.until(lambda: app.session.task.actions > 1)
    khubin.behave("ears", flood=60_000)
    await asyncio.sleep(.1)
    began = time.monotonic()
    assert (await khubin.ask("stop"))["ok"]
    assert time.monotonic() - began < 1 and not app.session.busy, f"it took {time.monotonic() - began:.1f} s"


async def test_ears_that_come_back_listen_to_the_phone_again(khubin):
    app = khubin.app
    A.RemoteHub(app).listen(True)
    app.children["ears"].cast("die")
    await khubin.until(lambda: len(khubin.told("ears", "hello")) == 2 and khubin.told("ears", "listen")[1:])
    assert khubin.told("ears", "listen")[-1]["source"] == "remote", "they wait for a microphone at the computer now; the phone is not heard"


async def test_the_circle_still_counts_the_click_after_the_driver_was_started_again(khubin):
    app = khubin.app
    khubin.answers = lambda text: 'done "ok"\n' if "clicked" in text else 'guide 50 50 30 "Click here"\n'
    app.session.submit("show me where to click")
    await khubin.until(lambda: app.session.card_info)
    app.children["driver"].cast("die")
    await khubin.until(lambda: len(khubin.told("driver", "hello")) == 2)
    await asyncio.sleep(.2)
    pid = khubin.told("driver", "pid")[-1]
    now = khubin.lines("driver")[khubin.lines("driver").index(["pid", pid]):]
    assert ["watch", {"clicks": True, "changes": False}] in now, "the new driver was never told to report the person's click"


async def test_listening_begins_when_the_ears_are_ready_later_than_the_bar(khubin):
    app = khubin.app
    khubin.behave("ears", mics=[{"id": "m", "name": "Mic"}])
    app.ears_ready = False
    app.show()
    await asyncio.sleep(.05)
    khubin.behave("ears", say="ready")
    await khubin.until(lambda: app.ears_ready)
    assert app.session.mic_on, "the bar is open and the setting says: listen when it opens"


async def test_the_shortcut_works_again_when_the_bar_dies_while_a_new_one_is_chosen(khubin):
    app = khubin.app
    app._on_ui("recording", {"on": True}, None)
    app.children["ui"].cast("die")
    await khubin.until(lambda: len(khubin.told("ui", "hello")) == 2 and khubin.told("ui", "state")[1:])
    app._on_driver("hotkey", {"name": "open"}, None)
    assert app.visible, "the shortcut is dead for ever"


async def test_when_the_ears_are_given_up_the_bar_says_so(khubin):
    app = khubin.app
    app.mics = [{"id": "m", "name": "Mic"}]
    app.listen_here(True)
    app.deaths["ears"] = [time.monotonic()] * 3         # they have died three times already
    app.children["ears"].cast("die")
    await khubin.until(lambda: not app.children["ears"].alive)
    await asyncio.sleep(.5)
    assert not app.session.mic_on and khubin.told("ui", "say"), "the bar still says that it is listening, and nobody is"


async def test_a_question_to_a_helper_that_is_being_stopped_ends_at_once(place):
    c = Child("driver", [sys.executable, __file__, "driver"])
    await c.start()
    await c.call("hello")
    c.cast("behave", look="hang")
    asked = asyncio.create_task(c.call("look", timeout=20))
    await asyncio.sleep(.1)
    await c.stop(.2)
    done, _ = await asyncio.wait([asked], timeout=1)
    asked.cancel()
    assert done, "whoever has asked goes on waiting for a helper that is gone"
    assert isinstance(asked.exception(), WireError)


async def test_stopping_a_helper_while_it_is_being_started(place):
    c = Child("driver", [sys.executable, __file__, "driver"])
    await asyncio.gather(c.start(), c.stop(), return_exceptions=True)
    await asyncio.sleep(.5)
    left = place.alive()
    c.kill()
    assert not left, "it runs on, and nobody knows it"


# ------------------------------------------------------------------ people


async def test_quitting_does_not_wait_for_a_helper_that_never_comes_up(place):
    place.patch.setenv("STUB_ears", "hello=hang")
    await place.start(wait=False)
    await asyncio.sleep(.4)
    assert await place.end(30) < 5, "it waits for the ears before it leaves"


async def test_nothing_is_started_again_while_everything_ends(khubin):
    app, close = khubin.app, khubin.app.mind.close

    async def slowly():
        await asyncio.sleep(1)                          # sessions with the AI take their time to leave
        await close()
    app.mind.close = slowly
    app.children["ui"].cast("die")
    await khubin.until(lambda: not app.children["ui"].alive)
    await khubin.end()
    assert len(khubin.told("ui", "hello")) == 1, "a new bar comes up while Khubin is leaving"


async def test_whoever_watches_and_stops_reading_costs_nothing(khubin):
    r, w = await dial()
    w.write(b'{"id":1,"m":"watch"}\n')
    await khubin.until(lambda: khubin.app.watchers)
    watcher = next(iter(khubin.app.watchers))
    r._transport.pause_reading()                        # Ctrl+Z in the terminal where `khubin watch` runs
    for _ in range(3_000):
        khubin.app.emit("state", state="acting", text="x" * 1000)
    kept = watcher.transport.get_write_buffer_size()
    w.close()
    assert kept < 2_000_000, f"{kept / 1e6:.1f} MB are kept for somebody who does not read them"


async def test_another_model_in_the_middle_of_a_request(khubin):
    app = khubin.app
    khubin.answers = lambda text: 'click 5 5 "x"\n' * 5 + 'done "ok"\n'
    khubin.speed = {"first_delay": .1, "per_line": .05}
    app.session.submit("do it for me")
    await khubin.until(lambda: app.session.task.actions)
    app.change("model", "light")
    await khubin.until(lambda: app.session.state == "done", 8, why=lambda: app.session.text)
    await asyncio.sleep(.3)
    mine = {app.mind._main, app.mind._spare}
    assert not [b for b in khubin.brains if not b.closed and b not in mine], "sessions with the old model go on running"


# ------------------------------------------------------------------ the page for phone and Mac


@pytest.fixture
async def page(khubin):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()

    async def here(_port):
        await asyncio.sleep(.1)                         # that long tailscale needs for an answer
        return {"origin": f"http://localhost:{port}", "owner": None, "published": False, "command": "", "problem": ""}
    khubin.patch.setattr(address, "find_address", here)
    khubin.patch.setattr(server, "PORT", port)
    khubin.patch.setattr(server.Remote.__init__, "__kwdefaults__", server.Remote.__init__.__kwdefaults__ | {"port": port})
    khubin.port = port
    return khubin


def open_port(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


async def test_the_page_ends_up_as_it_was_switched_last(page):
    app = page.app
    for clicks in ([True, False], [True, True], [False, True], [True, False, True], [True, False, True, False]):
        await app.remote_switch(not clicks[0])
        for on in clicks:
            app._on_ui("remote_on", {"on": on}, None)
            await asyncio.sleep(.01)
        await asyncio.sleep(.4)
        last = clicks[-1]
        assert open_port(page.port) is last, f"switched {clicks}, but the port is {'closed' if last else 'open'}"
        told = page.told("ui", "remote")[-1]
        assert (told["on"], told["error"], app.settings["remote"]["on"], app.remote is not None) == (last, "", last, last), clicks
    await app.remote_switch(False)


async def test_the_wishes_of_the_phone_reach_the_session(khubin):
    """remote/page.py asks for these two when the hub has them: writing on the phone ends a countdown, and a yes that was begun
    before the phone showed the question does not count."""
    app, hub = khubin.app, A.RemoteHub(khubin.app)
    app.settings.set("confirm", "countdown")
    khubin.answers = lambda text: 'click 5 5 "Send"\ndone "sent"\n'
    app.session.submit("send it to Anan please")
    await khubin.until(lambda: app.session.card_info)
    app.session.speech("start")
    app.session.speech("partial", "yes")
    hub.shown(app.session.card_info["id"])
    app.session.speech("final", "yes")
    await asyncio.sleep(.2)
    assert app.session.card_info, "the yes was begun before they could see what it is about"
    app.session._submitted_at = 0
    hub.drafting(True)
    assert app.session._drafting
    app.session.stop()


# ------------------------------------------------------------------ everything at once


class Storm:
    """Two seconds in which something happens all the time."""

    def __init__(self, place, seed):
        self.w, self.app, self.rng, self.n = place, place.app, random.Random(seed), itertools.count(1)
        self.deaths, self.story, self.last_wish = {}, [], False

    def answer(self, text):
        n = next(self.n)
        return self.rng.choice([f'click 5 5 "thing {n}"\ndone "ok"\n', f'type "text {n}"\nlook\n', f'click 5 5 "Send {n}"\ndone "sent"\n', 'ask "Which one?"\n',
                                'open "Files"\nwait 200\nlook\n', 'done "fine"\n', "guide 50 50 30\n", "nothing that makes sense\n"])

    def trouble(self, helper, **how):
        """At most twice each: a helper that dies more often is given up, and rightly so."""
        if self.deaths.setdefault(helper, 0) < 2:
            self.deaths[helper] += 1
            self.w.behave(helper, **how)

    async def talk(self, method, **p):
        r, w = await dial()
        w.write(json.dumps({"id": 1, "m": method, "p": p}).encode() + b"\n" if method else b"\xff{nonsense\n")
        if self.rng.random() < .7:
            await asyncio.wait_for(r.readline(), 5)
        w.close()

    def something(self):
        r, app = self.rng, self.app
        helper = r.choice(["driver", "driver", "ui", "ears"])
        return r.choice([
            lambda: self.talk("submit", text=f"please do thing {next(self.n)} for me"), lambda: self.talk("submit", text=r.choice(["เลื่อนลง", "เปิด Files", "yes", "ทำต่อ", "เดี๋ยวก่อน"])),
            lambda: self.talk("stop"), lambda: self.talk("resume"), lambda: self.talk("answer", yes=r.random() < .7), lambda: self.talk("reply", text="the first"),
            lambda: self.talk("speech", kind=r.choice(["start", "partial", "pause", "final"]), text="please open the thing"), lambda: self.talk("toggle"), lambda: self.talk("watch"),
            lambda: self.talk("status"), lambda: self.talk(""), lambda: app.session.takeover(r.choice(["move", "button"])),
            lambda: self.trouble(helper, **{r.choice(["look", "act", "settle", "focused"]): r.choice(["die", "hang", "late"])}),
            lambda: self.trouble(helper, **{r.choice(["half", "nonsense", "closed", "deaf"]): True}), lambda: self.w.behave(helper, flood=3000),
            lambda: app.change("model", r.choice(["light", "standard"])), lambda: app.change("speed", r.choice(["slow", "fast"])), lambda: app.listen_here(r.random() < .5),
            lambda: self.switch(r.random() < .5), lambda: self.switch(r.random() < .5)])

    def switch(self, on):
        self.last_wish = on
        self.app._on_ui("remote_on", {"on": on}, None)

    async def rage(self, seconds=2.0):
        until = time.monotonic() + seconds
        jobs = []
        while time.monotonic() < until:
            what = self.something()
            job = what()
            if asyncio.iscoroutine(job):
                jobs.append(asyncio.ensure_future(job))
            await asyncio.sleep(self.rng.choice([0, 0, .01, .03, .08]))
        for e in await asyncio.gather(*jobs, return_exceptions=True):
            assert e is None or isinstance(e, ConnectionError), repr(e)


@pytest.mark.parametrize("seed", range(2))
async def test_whatever_happens(page, seed, monkeypatch):
    app, storm, unheard = page.app, Storm(page, seed), []
    asyncio.get_running_loop().set_exception_handler(lambda _loop, c: unheard.append(f"{c.get('message')}: {c.get('exception')!r}"))
    page.answers, page.speed = storm.answer, {"first_delay": .05, "per_line": .01}
    app.mics = [{"id": "m", "name": "Mic"}]
    call = Child.call
    monkeypatch.setattr(Child, "call", lambda self, method, data=None, *, timeout=10.0, **p: call(self, method, data, timeout=timeout / 10, **p))
    monkeypatch.setattr(A, "PULSE", .5, raising=False)
    await storm.rage()

    page.answers = lambda text: 'click 5 5 "x"\ndone "ok"\n'
    await page.until(lambda: all(c.alive for c in app.children.values()) and all(h == 1 for h in [len({p for n, p in page.alive() if n == name}) for name in app.children]), 8,
                     lambda: f"seed {seed}: not every helper runs exactly once: {page.alive()}")
    await page.ask("stop")
    for helper in app.children:
        page.behave(helper, well=True)
    await asyncio.sleep(.3)
    assert not app.session.busy and not app.session.card_info and not app.session.paused, f"seed {seed}: {app.session.state}"
    await page.until(lambda: open_port(page.port) is storm.last_wish and (app.remote is not None) is storm.last_wish, 3, f"seed {seed}: the page was switched {storm.last_wish} last")
    await page.ask("submit", text="do one more thing for me")
    for _ in range(2):                                  # a driver that still hangs is only noticed now; then the bar offers to try again
        await page.until(lambda: app.session.text == "ok" or app.session.state == "error", 8)
        if app.session.state == "error":
            await asyncio.sleep(1.5)
            await page.ask("resume")
    await page.until(lambda: app.session.text == "ok", 8, lambda: f"seed {seed}: after all this nothing works any more: {app.session.state} {app.session.text}")
    await page.until(lambda: page.told("driver", "arm")[-1]["on"] is False, 2, f"seed {seed}: the driver is still armed")

    if app.remote:
        await app.remote_switch(False)
    assert await page.end() < 5
    left = [t.get_name() for t in asyncio.all_tasks() if t is not asyncio.current_task() and "page" not in t.get_name()]
    assert not left, f"seed {seed}: tasks are left over: {left}"
    assert not [b for b in page.brains if not b.closed], f"seed {seed}: sessions with the AI are left over"
    gc.collect()
    assert not unheard, f"seed {seed}: {unheard}"
