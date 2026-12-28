"""Every way to an AI, from the key that somebody pastes in the settings to the pixel that is clicked: the real app, session, turn, guard and mind,
with a stand-in for the service. Only the driver and the bar are faked. No key, no network."""
import asyncio
import base64
import json
import re
import time
from dataclasses import replace

import aiohttp
import pytest

from khubin import host
from khubin.core import app as A
from khubin.core import ways
from khubin.core.brain import BrainError
from khubin.core.texts import TEXTS
from khubin.core.ways import chatgpt, claude, gemini, look_test, openai_key, openai_protocol
from tests.fakes import FakeDriver, FakeUI
from tests.ways import fake_chatgpt, fake_claude, fake_gemini, fake_local, fake_openai
from tests.ways.test_local_brain import Talk, called

SIZE = (1456, 819)
SPOT = (910, 640)                                       # where the button is, in pixels of the picture
GRID = (625, 781)                                       # the same for a model that counts from 0 to 1000
JPEG = b"\xff\xd8\xff\xe0"
PIXELS, ON_GRID = (f'click {x} {y} "Save"\nlook\n' for x, y in (SPOT, GRID))
DONE = 'done "Saved."\n'


class Driver(FakeDriver):
    async def call(self, method, data=None, **k):
        r = await super().call(method, data, **k)
        if method == "look":
            r.data = JPEG + r.data
        return r


class Person:
    """Sits in front of the settings window and the bar."""

    def __init__(self):
        self.app = A.App()
        self.s, self.ui = self.app.session, FakeUI()
        self.driver = self.s.driver = Driver()
        self.app.ui = self.s.ui = self.ui
        self.app.change("language", "en")
        self.ends = []
        self.s.emit = lambda e, **p: self.ends.append(p) if e == "task" else None

    @property
    def sees(self):
        return self.ui.last("ai") or {}

    async def until(self, what, seconds=10.0):
        end = time.monotonic() + seconds
        while not what():
            assert time.monotonic() < end, (self.sees.get("said"), self.sees.get("busy"), self.ui.last("state"))
            await asyncio.sleep(0.005)

    async def connects(self, way, **given):
        self.app.ai.do({"do": "connect", "way": way, **given})
        await self.until(lambda: self.app.ai._job is None)
        await self.settles()
        return self.sees["said"]

    async def settles(self):
        """A change has reached the conversations."""
        await self.until(lambda: not [t for t in self.app._chores if "_renew_mind" in repr(t) and not t.done()])

    async def agrees(self, way):
        self.app.ai.do({"do": "agree", "way": way})
        await self.settles()

    async def asks(self, text="save this form"):
        n = len(self.ends)
        self.s.submit(text)
        await self.until(lambda: len(self.ends) > n)
        return self.ends[-1]

    async def leaves(self):
        self.s.stop()
        for t in list(self.app._chores):
            t.cancel()
        await self.app.mind.close()
        await ways.close()


@pytest.fixture
async def person(home):
    p = Person()
    yield p
    await p.leaves()


# ---------------------------------------------------------------- the six services, each with its own way of counting


class Services:
    """Stand-ins that see a button at SPOT."""

    def __init__(self, monkeypatch):
        self.m, self.closing = monkeypatch, []

    async def enter(self, stand):
        await stand.__aenter__()
        self.closing.append(lambda: stand.__aexit__(None, None, None))
        return stand

    async def claude(self):
        c = await self.enter(fake_claude.FakeClaude())
        self.m.setattr(claude, "ACCOUNT", claude.Account(c.url))
        c.script = [fake_claude.Answer("ok"), fake_claude.Answer(PIXELS), fake_claude.Answer(DONE)]
        return {"key": fake_claude.GOOD_KEY}, lambda: json.dumps([a.body for a in c.asked])

    async def openai(self):
        s = self.stand = await self.enter(fake_openai.StandIn(["ok", PIXELS, DONE]))
        here = replace(openai_protocol.OPENAI, base=s.address)
        self.m.setattr(openai_protocol, "OPENAI", here)
        self.m.setattr(openai_key.OpenAIKey, "service_used", here)
        return {"key": "sk-test"}, lambda: json.dumps([a.body for a in s.asked])

    async def gemini(self):
        g = await self.enter(fake_gemini.Fake())
        self.m.setattr(gemini.GeminiKey, "base", g.base)
        gemini._today.clear()
        g.next(fake_gemini.quota(True, 0, "1s", model="gemini-4-neon"), "ok", ON_GRID, DONE)        # a free key
        return {"key": fake_gemini.KEY}, lambda: json.dumps([q["body"] for q in g.asked])

    async def chatgpt(self):
        o = fake_chatgpt.StandIn()
        url = await o.start()
        self.closing.append(o.stop)
        self.m.setattr(chatgpt.WAY, "places", chatgpt.Places(auth=url, api=url + "/v1"))
        loop = asyncio.get_running_loop()

        async def visit(address):
            async with aiohttp.ClientSession() as s, s.get(address) as r:
                await r.text()
        self.m.setattr(host, "open_page", lambda address: asyncio.run_coroutine_threadsafe(visit(address), loop))

        def answer():
            text = json.dumps(o.requests[-1][1])
            return {"text": "done" if "connection check" in text.rpartition('"input_text"')[2] else PIXELS if "all 2 lines" not in text else DONE}
        o._answer = answer
        return {}, lambda: json.dumps([q for _, q, *_ in o.requests])

    async def other(self, on_grid=True):
        """A model of a family that counts to 1000, or one that does although nothing in its name says so."""
        def answer(body):
            if body["model"] not in ("acme/pointer-9b", "acme/qwen3-vl"):
                return fake_openai.Trouble(400, {"error": {"message": f"The supported API model names are acme/pointer-9b or acme/qwen3-vl, but you passed {body['model']}."}})
            text = body["messages"][-1]["content"]
            text = text if isinstance(text, str) else next(c["text"] for c in text if c["type"] == "text")
            told = "0 to 1000" in body["messages"][0]["content"]
            x, y = (1000 / SIZE[0], 1000 / SIZE[1]) if on_grid else (1, 1)
            if names := re.search(r"click (.*), in this order", text):
                _, spots = self.drawn
                return "".join(f'click {spots[n][0] * x:.0f} {spots[n][1] * y:.0f} "{n}"\n' for n in names[1].split(", ")) + "done\n"
            assert told is on_grid
            return DONE if "all 2 lines" in text else ON_GRID if on_grid else PIXELS
        self.drawn = look_test.draw(7)
        self.m.setattr(look_test, "draw", lambda seed=None: self.drawn)
        s = await self.enter(fake_openai.StandIn(answer, models=[{"id": "acme/pointer-9b"}, {"id": "acme/qwen3-vl"}]))
        self.m.setattr(openai_protocol, "KNOWN", {"127.0.0.1": openai_protocol.Service("Acme", s.address)})
        return {"address": s.address, "key": "sk-test", "model": "acme/qwen3-vl"}, lambda: json.dumps([a.body for a in s.asked])

    async def local(self):
        click = {"action": "left_click", "coordinate": list(GRID)}
        t = Talk("ollama", [called("ollama", click), called("ollama", click, 'Click "Save".'), called("ollama", {"action": "terminate", "status": "success"}, "The end.")])
        s = await self.enter(fake_local.Stand(fake_local.ollama(chat=t)))
        return {"address": s.base, "model": "qwen3.5:4b"}, lambda: json.dumps(t.asked)


@pytest.fixture
async def services(monkeypatch):
    s = Services(monkeypatch)
    yield s
    for close in s.closing:
        await close()


ALL = ["chatgpt", "claude", "openai", "gemini", "other", "local"]


def test_there_is_a_stand_in_for_every_way():
    assert ALL == [*ways.ways()]


@pytest.mark.parametrize("way", ALL)
async def test_a_click_arrives_at_the_right_pixel(person, services, way):
    given, sent = await getattr(services, way)()
    said = await person.connects(way, **given)
    assert said["ok"] and person.sees["chosen"] == way and person.sees["busy"] is None, said
    # nothing of the person's screen goes out before they have agreed to what happens with it
    if way in ("claude", "gemini"):
        await person.asks()
        shown = person.ui.last("state")
        assert shown["state"] == "error" and ("30 days" if way == "claude" else "Google may use") in shown["text"] and not person.driver.acts
        assert base64.b64encode(JPEG).decode()[:5] not in sent()
        n = len(person.ends)
        await person.agrees(way)
        await person.until(lambda: len(person.ends) > n)        # and the request goes on by itself
    else:
        assert next(w for w in person.sees["ways"] if w["id"] == way)["consent"] is None
        await person.asks()
    (x, y), = [(a["x"], a["y"]) for a in person.driver.acts if a["verb"] == "click"]
    assert abs(x - SPOT[0]) <= 1 and abs(y - SPOT[1]) <= 1, "on the pixel, or one beside it on the grid of 1000"
    assert person.ends[-1]["result"] == "done" and base64.b64encode(JPEG).decode()[:5] in sent()
    given.pop("key", None)
    assert "sk-" not in json.dumps(person.ui.events) and "sk-" not in json.dumps(person.app.settings.all()), "a key is nobody else's business"


async def test_a_model_that_counts_otherwise_than_its_name_says(person, services):
    given, _ = await services.other(on_grid=True)
    said = await person.connects("other", **given | {"model": "acme/pointer-9b"})
    assert said["ok"] and person.app.settings["ai"]["of"]["other"]["grid"] is True
    await person.asks()
    assert [abs(a["x"] - SPOT[0]) <= 1 for a in person.driver.acts if a["verb"] == "click"] == [True]


async def test_the_way_is_changed_between_two_requests_without_a_restart(person, services):
    for way in ("openai", "chatgpt", "local", "openai"):
        given, _ = await getattr(services, way)()
        assert (await person.connects(way, **given))["ok"]
        before = len([a for a in person.driver.acts if a["verb"] == "click"])
        assert (await person.asks())["result"] == "done"
        assert len([a for a in person.driver.acts if a["verb"] == "click"]) == before + 1 and person.app.model_name() == {
            "openai": "gpt-6.1-terra none fast", "chatgpt": "gpt-6.1-terra none priority (ChatGPT)", "local": "qwen3.5:4b (ollama)"}[way]
    assert chatgpt.WAY._account is None, "nobody keeps a line open, or a model in the memory, for an AI that is not in use"
    person.app.ai.do({"do": "choose", "way": "chatgpt"})        # it is still connected
    await person.settles()
    assert (await person.asks())["result"] == "done" and person.app.settings["ai"]["way"] == "chatgpt"


async def test_another_key_counts_from_the_next_request(person, services):
    given, _ = await services.openai()
    await person.connects("openai", **given)
    assert (await person.asks())["result"] == "done"
    host.secret_put("openai", "sk-wrong")
    person.app.change("ai", person.app.settings["ai"])
    await person.settles()
    await person.asks()
    assert person.ui.last("state")["text"] == "OpenAI does not accept this key"
    assert not (await person.connects("openai", key="sk-also-wrong"))["ok"] and host.secret_get("openai") == "sk-wrong", "the one before stays"
    assert (await person.connects("openai", **given))["ok"] and (await person.asks())["result"] == "done"


async def test_a_way_that_is_left(person, services):
    given, _ = await services.openai()
    await person.connects("openai", **given)
    person.app.ai.do({"do": "disconnect", "way": "openai"})
    await person.until(lambda: person.sees["chosen"] == "")
    await person.settles()
    assert host.secret_get("openai") is None and not next(w for w in person.sees["ways"] if w["id"] == "openai")["connected"]
    await person.asks()
    assert person.ui.last("state")["text"] == TEXTS["no_key"][1]


@pytest.mark.parametrize("way", ["claude", "openai"])
async def test_a_budget_stops_before_the_question_and_says_so(person, services, way):
    given, sent = await getattr(services, way)()
    await person.connects(way, **given)
    if way == "claude":
        await person.agrees(way)
    person.app.ai.do({"do": "budget", "way": way, "usd": 0.001})
    await person.settles()
    await person.asks()                                 # this one goes past it. What it has cost comes with its last bytes, after the work is done
    await person.until(lambda: (person.ui.last("usage") or {}).get("limit") == "budget")
    assert {"text": TEXTS["budget_near"][1]} in [p for e, p in person.ui.events if e == "say"]
    asked = len(json.loads(sent()))
    await person.asks()
    assert len(json.loads(sent())) == asked and person.ui.last("state")["text"] == TEXTS["budget"][1]
    person.app.ai.tell()
    spent = next(w for w in person.sees["ways"] if w["id"] == way)["spent"]
    assert spent["month"] > 0.001 and spent["budget"] == 0.001


# ---------------------------------------------------------------- words


def test_nobody_reads_of_claude_when_another_ai_is_in_use():
    from khubin.ui.words import ALL as SHOWN
    names = re.compile(r"claude|openai|chatgpt|gemini|anthropic|google", re.I)
    assert not [k for k, both in {**TEXTS, **SHOWN}.items() if any(names.search(t) for t in both)]
    for words, own in ((openai_protocol.WORDS, "openai"), (gemini.WORDS, "gemini|google|aistudio"), (chatgpt.WORDS, "openai|chatgpt")):
        for both in (t for pair in words.values() for t in pair if t):
            assert not re.search(r"claude|anthropic", " ".join(both), re.I) and (not names.search(" ".join(both)) or re.search(own, " ".join(both), re.I))


@pytest.mark.parametrize("code", ["no_key", "bad_key", "limit", "limit_near", "overloaded", "budget", "budget_near", "consent_sub"])
def test_the_words_that_are_the_same_for_every_ai(code):
    assert all(TEXTS[code]) and TEXTS[code][0] != TEXTS[code][1]


def test_every_way_says_what_it_is():
    for w in ways.ways().values():
        for both in (w.name, w.costs, w.privacy):
            assert len(both) == 2 and all(both) and re.search("[ก-๙]", w.costs[0])
        assert w.takes in ("key", "sign_in", "address", "nothing") and (w.takes != "key" or w.page.startswith("https://")) and (w.purse is None) is not w.paid


async def test_mind_giving_up_does_not_name_an_ai(person, services, monkeypatch):
    """Mind itself speaks when nobody answers."""
    given, _ = await services.openai()
    await person.connects("openai", **given)
    person.s._trouble(type("T", (), {"outcome": None})(), BrainError("overloaded", "no answer"))
    assert person.ui.last("state")["text"] == "The AI is very busy. Try again in a moment"
