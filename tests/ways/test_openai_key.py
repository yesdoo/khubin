"""The brain as the program itself makes it: core/brain.py's interface, its Mind, its doctor and its bar. No key, no network."""
from __future__ import annotations

import asyncio
import inspect
import time
from dataclasses import replace

import pytest

from khubin.core import ways
from khubin.core.ways import openai_key as K, openai_protocol as O
from tests.ways.fake_openai import StandIn
from khubin import doctor, host
from khubin.core import brain as B
from khubin.core.brain import FINAL, BrainError
from khubin.core.mind import Mind
from khubin.core.texts import TEXTS


@pytest.fixture(autouse=True)
def keys(monkeypatch, tmp_path):
    """A key store of our own. The person's is never asked."""
    monkeypatch.setenv("KHUBIN_HOME", str(tmp_path))
    O._learned.clear()
    O._read_at.clear()
    kept = {"openai": "sk-test"}
    monkeypatch.setattr(host, "secret_get", kept.get)
    return kept


def at(s: StandIn, cls=K.OpenAIKey):
    return type("Here", (cls,), {"service_used": replace(cls.service_used, base=s.address)})


def OTHER(address, model):
    return ways.ways()["other"].brain({"address": address, "model": model.strip()})


async def collect(b) -> str:
    return "".join([p async for p in b.ask("REQUEST (typed): go", [b"\xff\xd8picture"])])


def test_it_has_everything_that_the_program_asks_a_brain_for():
    promised = {n for n, x in vars(B.Brain).items() if not n.startswith("_") and (callable(x) or isinstance(x, (classmethod, property)))} | set(B.Brain.__annotations__)
    b = K.OpenAIKey("You are Khubin.", "careful", on_usage=lambda u: None)
    assert not [n for n in promised if not hasattr(b, n)] and set(b.models) == {"standard", "careful", "light"}
    want, have = (inspect.signature(c.__init__).parameters for c in (B.Brain, K.OpenAIKey))
    assert [(p.name, p.kind, p.default) for p in want.values()] == [(p.name, p.kind, p.default) for p in have.values()]
    assert isinstance(b.usage, B.Usage) and isinstance(b.last_used, float) and not b.healthy
    assert B.chosen(K.OpenAIKey, "nonsense") == "standard" and K.OpenAIKey("s").model == O.PROFILES["standard"].model


async def test_through_mind_as_the_app_makes_it(keys):
    async with StandIn(["look\n", 'done "x"\n']) as s:
        make = at(s)
        m = Mind(lambda: make("You are Khubin.", B.chosen(make, "standard")))
        await m.start()
        assert "".join([p async for p in m.ask(lambda: "a", lambda: "b", [b"\xff\xd8p"])]) == "look\n"
        await m.close()
        assert s.asked[-1].body["model"] == "gpt-6.1-terra" and s.asked[-1].body["service_tier"] == "fast" and s.asked[-1].body["store"] is False


async def test_without_a_key_the_bar_names_openai_and_not_claude(keys):
    keys.clear()
    with pytest.raises(BrainError) as e:
        await K.OpenAIKey("s").start()
    e = e.value
    assert e.code == "no_key" and e.final and "OpenAI" in e.says[0] and "OpenAI" in e.says[1] and e.fix


async def test_another_key_is_used_when_the_first_was_wrong(keys):
    async with StandIn(["done\n"]) as s:
        keys["openai"] = "sk-wrong"
        b = at(s)("s")
        await b.start()
        with pytest.raises(BrainError) as e:
            await collect(b)
        assert e.value.code == "bad_key" and e.value.final and "OpenAI" in e.value.says[1]
        keys["openai"] = "sk-test"
        assert await collect(b) == "done\n"
        await b.close()


async def test_a_reader_that_goes_away_ends_the_answer(keys):
    async with StandIn(["look\nclick 5 5\n" * 200]) as s:
        b = at(s)("s")
        await b.start()
        answer = b.ask("go", [])
        await anext(answer)
        await answer.aclose()
        assert b._turn is None
        await b.close()


def test_every_problem_has_words():
    for about, (says, fix) in O.WORDS.items():
        e = O.ServiceError("unknown", "x", about).worded(O.OPENAI, "gpt-x")
        assert all(e.says) and "{" not in "".join(e.says) and "Claude" not in "".join(e.says)
        if e.fix:
            assert all(e.fix) and "{" not in "".join(e.fix) and ": " not in "".join(e.fix), "the bar would offer the rest as a command"
    for status, body in ((401, "invalid_api_key"), (429, "credit_balance_exhausted"), (400, "cyber_policy"), (404, "model_not_found"), (503, "x"), (429, "slow_down")):
        e = O.explain(status, '{"error": {"code": "%s", "message": ""}}' % body)
        assert e.code in TEXTS and (e.final or e.code not in FINAL), body
    assert O.ServiceError("network", "", "line").worded(O.OPENAI).says is None and not O.ServiceError("network", "", "line").final


async def test_a_problem_that_will_not_go_away_is_not_paid_for_twice(keys):
    async with StandIn() as s:
        make = at(s)
        keys["openai"] = "sk-wrong"
        m = Mind(lambda: make("s"))
        await m.start()
        with pytest.raises(BrainError) as e:
            async for _ in m.ask(lambda: "a", lambda: "b"):
                pass
        assert e.value.code == "bad_key" and m.switches == 0
        await m.close()


def test_the_doctor_says_what_is_missing(keys, monkeypatch):
    monkeypatch.setattr(doctor, "load", lambda: K.OpenAIKey)
    keys.clear()
    line, = doctor.ai()
    assert line.ok is False and "OpenAI" in line.en and line.fix


async def test_the_doctor_asks_the_service_even_inside_an_event_loop(keys):
    async with StandIn() as s:
        good = await asyncio.to_thread(at(s).check)
        assert good[0].ok and good[-1].ok is None
        keys["openai"] = "sk-wrong"
        bad = await asyncio.to_thread(at(s).check)
        assert [c.ok for c in bad] == [False] and "OpenAI" in bad[0].en
    gone = await asyncio.to_thread(at(s).check)
    assert [c.ok for c in gone] == [False]


def test_the_checker_may_be_called_where_a_loop_runs(keys, monkeypatch):
    async def nothing(service, key):
        return ["gpt-6.1-terra"]
    monkeypatch.setattr(K, "check", nothing)

    async def inside():
        return K.OpenAIKey.check()
    lines = asyncio.run(inside())
    assert [c.ok for c in lines] == [True, False, None] and "gpt-6.2-sol" in lines[1].en


async def test_another_service_at_home_needs_no_key(keys):
    keys.clear()
    async with StandIn(["done\n"] * 2, key="") as s:        # the first one loads the model
        make = OTHER(s.address, " some-model ")
        assert set(make.models) == {"standard"} and make.secret != "openai"
        b = make("s", "standard")
        await b.start()
        assert await collect(b) == "done\n" and b.model == "some-model" and b.second_ask == 300 and b.give_up >= b.second_ask
        await b.close()
    assert OTHER("openrouter.ai", "x").service_used.name == "OpenRouter"
    with pytest.raises(BrainError):
        OTHER("ftp://x", "y")




async def test_mind_waits_as_long_as_the_brain_says(keys):
    async with StandIn(["look\n"]) as s:
        class Slow(at(s)):
            async def ask(self, text, pictures=()):
                await asyncio.sleep(0.5)
                yield "look\n"
        for patience, switches in ((0.1, 1), (5.0, 0)):
            made = []

            def make():
                b = Slow("s")
                b.second_ask = patience
                made.append(b)
                return b
            slow = []
            m = Mind(make, second_ask=2.0, on_slow=lambda: slow.append(1))
            await m.start()
            t0 = time.monotonic()
            assert "".join([p async for p in m.ask(lambda: "a", lambda: "b")]) == "look\n" and time.monotonic() - t0 < 2
            assert len(slow) == switches
            await m.close()


async def test_mind_begins_anew_early_and_wakes_the_session(keys):
    async with StandIn(["look\n"] * 4) as s:
        m = Mind(lambda: at(s)("s"))
        await m.start()
        woken = []

        async def wake():
            woken.append(1)
        m._main.wake = wake
        await m.wake()
        assert woken == [1] and not m._worn_out()
        m._main.usage.tokens = 50_000
        assert m._worn_out()
        await m.close()
