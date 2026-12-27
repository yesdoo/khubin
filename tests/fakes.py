"""Stand-ins for the driver, the bar and the ears, so that the main loop can be tested without a screen or an AI."""
import asyncio

from khubin.core.brain import ScriptedBrain
from khubin.core.mind import Mind
from khubin.core.session import Session
from khubin.core.settings import Settings
from khubin.wire import Reply, WireError


class FakeDriver:
    def __init__(self):
        self.acts, self.casts, self.calls = [], [], []
        self.aims = []                      # places the mouse was taken to before a click
        self.gen = 0
        self.fail = {}                      # verb, raw text or "look" -> error code, or the whole error; used once
        self.where = None                   # the monitor it works on
        self.changed = {}                   # (x, y) -> whether that place, now changed, was empty in the picture; used once
        self.moved = {}                     # (x, y) -> where the thing that was there is by now
        self.act_time = 0.0
        self.names = {}                     # (x, y) -> what the program says is there
        self.focus = {"app": "gnome-text-editor", "window": "notes.txt", "editable": True}
        self.active = {"title": "Inbox - Mail", "app": "Google-chrome", "rect": [0, 0, 1920, 1080]}
        self.gone = False
        self.apps = []                      # installed programs: name, id, exec, and what they may be called
        self.settled = []                   # answers for the next waits
        self.n = 0

    def cast(self, event, data=None, **p):
        self.casts.append((event, p))
        if event == "gen":
            self.gen = p["n"]
        return True

    async def call(self, method, data=None, *, timeout=10, **p):
        self.calls.append((method, p))
        if self.gone:
            raise WireError("gone", "driver is not running")
        await asyncio.sleep(0)
        if method == "look":
            self._may_fail("look")
            self.n += 1
            r = Reply(frame=self.n, size=[1920, 1080], k=2.0, pointer=[5, 5], active=self.active,
                      windows=[dict(self.active, active=True)], elements=[], **({"where": self.where} if self.where else {}))
            r.data = b"picture%d" % self.n
            return r
        if method == "act":
            a = p["a"]
            if self.act_time:
                end = asyncio.get_running_loop().time() + self.act_time
                while asyncio.get_running_loop().time() < end:
                    await asyncio.sleep(0.005)
                    if p["gen"] < self.gen:
                        raise WireError("cancelled")
            if p["gen"] < self.gen:
                raise WireError("cancelled")
            if a["verb"] == "aim":
                self.aims.append((a["x"], a["y"]))
                if p["check"] and (a["x"], a["y"]) in self.changed:
                    raise WireError("stale", details={"empty": self.changed.pop((a["x"], a["y"]))})
                return Reply(ms=1, at=list(self.moved.get((a["x"], a["y"]), (a["x"], a["y"]))))
            self._may_fail(a["verb"], a["text"])
            self.acts.append(a)
            return Reply(ms=1)
        if method == "point":
            return Reply(self.names.get((p["x"], p["y"]), {}))
        if method == "focused":
            return Reply(self.focus)
        if method == "apps":
            return Reply(apps=[a for a in self.apps if p["query"] in a["called"]][:p["limit"]])
        if method == "settle" and self.settled:
            return Reply(self.settled.pop(0))
        if method == "zoom":
            r = Reply(frame=99, size=[1280, 800], k=1.0, origin=[0, 0])
            r.data = b"crop"
            return r
        return Reply()

    def _may_fail(self, *keys):
        for key in keys:
            if key in self.fail:
                e = self.fail.pop(key)
                raise e if isinstance(e, WireError) else WireError(e)

    @property
    def did(self):
        """The steps that really happened, in short."""
        out = []
        for a in self.acts:
            v = a["verb"]
            out.append(f"{v} {a['x']} {a['y']}" if a["x"] is not None else f"{v} {a['text'] or a['direction']}")
        return out


class FakeUI:
    def __init__(self):
        self.events = []

    def cast(self, event, data=None, **p):
        self.events.append((event, p))
        return True

    def last(self, event):
        return next((p for e, p in reversed(self.events) if e == event), None)

    @property
    def states(self):
        out = []
        for e, p in self.events:
            if e == "state" and (not out or out[-1] != p["state"]):
                out.append(p["state"])
        return out


class World:
    """A session with everything around it faked. answers: the AI's replies, or a function from the message to a reply."""

    def __init__(self, tmp_path, answers, eyes=None, second_ask=4.0, **brain):
        self.brains = []

        def make():
            b = ScriptedBrain(answers, **brain)
            self.brains.append(b)
            return b

        self.driver, self.ui, self.ears = FakeDriver(), FakeUI(), FakeUI()
        self.settings = Settings(tmp_path / "settings.json")
        self.settings.set("language", "en")
        self.events = []
        self.s = Session(self.driver, self.ui, self.ears, Mind(make, second_ask=second_ask), self.settings, eyes=eyes,
                         emit=lambda e, **p: self.events.append((e, p)), log=lambda t: self.events.append(("log", {"text": t})))
        self.s.scale = 2.0

    @property
    def asked(self):
        """Every message the AI got, oldest first."""
        return [t for b in self.brains for t, _ in b.asked]

    def of(self, event):
        return [p for e, p in self.events if e == event]

    async def until(self, what, seconds=3.0):
        end = asyncio.get_running_loop().time() + seconds
        while not what():
            if asyncio.get_running_loop().time() > end:
                raise AssertionError(f"waited too long; state {self.s.state}, did {self.driver.did}, events {self.events[-6:]}")
            await asyncio.sleep(0.002)

    async def finished(self, seconds=3.0, n=1):
        await self.until(lambda: len(self.of("task")) >= n, seconds)
        return self.of("task")[-1]
