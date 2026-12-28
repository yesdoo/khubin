"""Connecting each way: what is kept, what is refused, and what the person is told. The good end of it is in test_whole.py."""
import asyncio
import json
from dataclasses import replace

import pytest

from khubin import host
from khubin.core import ways
from khubin.core.brain import BrainError, load
from khubin.core.texts import TEXTS
from khubin.core.ways import chatgpt, claude, gemini, keys, openai_key, openai_protocol, other, way
from khubin.host.kept_file import KeptFile, folder
from tests.ways import fake_chatgpt, fake_gemini
from tests.ways.fake_claude import GOOD_KEY, FakeClaude
from tests.ways.fake_openai import StandIn, Trouble


def nothing(step):
    pass


# ---------------------------------------------------------------- OpenAI and other services


@pytest.fixture
async def openai(home, monkeypatch):
    async with StandIn() as s:
        monkeypatch.setattr(openai_key.OpenAIKey, "service_used", replace(openai_protocol.OPENAI, base=s.address))
        openai_protocol._learned.clear()
        yield s


@pytest.mark.parametrize("trouble,kept,says", [
    (Trouble(429, {"error": {"code": "credit_balance_exhausted", "message": "x"}}), True, "Your OpenAI credit is used up"),
    (Trouble(403, {"error": {"code": "unsupported_country_region_territory", "message": "x"}}), False, "not available in this country")])
async def test_a_real_question_tells_whether_there_is_money(openai, trouble, kept, says):
    openai.answers = [trouble]
    t = await openai_key.WAY.connect({"key": " sk-test\n"}, nothing)
    assert t.kept is kept and says in t.says[1] and host.secret_get("openai") == ("sk-test" if kept else None)
    assert openai.asked[-1].body["model"] == "gpt-6.1-terra" and openai.asked[-1].body["store"] is False


async def test_a_key_for_somebody_else_is_not_sent_to_them(openai, google):
    for w, given, whose in ((openai_key.WAY, {"key": "sk-ant-api03-x"}, "Claude"), (openai_key.WAY, {"key": "AIzaSyx"}, "Google Gemini"), (gemini.WAY, {"key": "sk-proj-x"}, "OpenAI"),
                            (other.WAY, {"key": "gsk_x", "address": "api.x.ai", "model": "grok-4.7"}, "Groq"), (other.WAY, {"key": "sk-or-v1-x", "address": "https://api.openai.com"}, "OpenRouter")):
        t = await w.connect(given, nothing)
        assert not t.kept and t.code == "bad_key" and f"a key for {whose}, not for" in t.says[1]
    assert not openai.asked and not google.asked and not google.looked and host.secret_get("openai") is None
    from khubin.core.ways.way import of_another
    assert not any(of_another(k, name) for k, name in (("sk-abc", "OpenAI"), ("sk-abc", "Mistral"), ("sk-or-v1-x", "OpenRouter"), ("xai-x", "xAI"), ("AQ.x", "Google Gemini")))


async def test_no_key_and_a_wrong_one(openai):
    assert (await openai_key.WAY.connect({}, nothing)).code == "no_key"
    t = await openai_key.WAY.connect({"key": "sk-wrong"}, nothing)
    assert not t.kept and t.code == "bad_key" and not openai.asked and host.secret_get("openai") is None


async def test_a_disk_that_is_full(openai, monkeypatch):
    def full(*_):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(host, "secret_put", full)
    t = await openai_key.WAY.connect({"key": "sk-test"}, nothing)
    assert t.kept and "not be saved" in t.says[1] and openai_key.WAY.connected({})
    b = openai_key.OpenAIKey("s")
    await b.start()                                     # good until Khubin is closed
    await b.close()


@pytest.fixture
async def acme(home, monkeypatch):
    async with StandIn(models=[{"id": "a"}, {"id": "b"}]) as s:
        monkeypatch.setattr(openai_protocol, "KNOWN", {"127.0.0.1": openai_protocol.Service("Acme", s.address)})
        yield s


async def test_another_service_step_by_step(acme):
    w, there = other.WAY, {"address": acme.address}
    assert "no address" in (await w.connect({"address": "http://example.com"}, nothing)).says[1], "a key would travel unprotected"
    assert (await w.connect(there, nothing)).code == "no_key"
    t = await w.connect(there | {"key": "sk-test"}, nothing)
    assert (t.kept, t.code, t.choices) == (False, "model", ["a", "b"])
    host.secret_put(f"service {acme.address}", "the one before")
    t = await w.connect(there | {"key": "sk-test", "model": "a"}, nothing)         # it answers, but not with clicks
    assert not t.kept and "form that Khubin needs" in t.says[1] and host.secret_get(f"service {acme.address}") == "the one before"
    assert t.choices == ["b"], "whoever is told to choose another model gets them to choose from"
    acme.answers = [Trouble(402, {"error": {"message": "Insufficient credits"}})]
    t = await w.connect(there | {"key": "sk-test", "model": "a"}, nothing)
    assert t.kept and "credit" in t.says[1] and t.about["model"] == "a" and host.secret_get(f"service {acme.address}") == "sk-test" and not t.choices
    assert w.connected(t.about)
    await w.disconnect(t.about)
    assert not w.connected(t.about) and host.secret_get(f"service {acme.address}") is None


async def test_a_server_at_home_that_wants_a_key(home):
    async with StandIn(models=[{"id": "a"}, {"id": "b"}]) as s:
        t = await other.WAY.connect({"address": s.address}, nothing)
        assert (t.kept, t.code) == (False, "no_key") and "There is no key for" in t.says[1], "nobody has typed one that it could refuse"
        assert (await other.WAY.connect({"address": s.address, "key": "wrong"}, nothing)).code == "bad_key"
        assert (await other.WAY.connect({"address": s.address, "key": "sk-test"}, nothing)).choices == ["a", "b"]


@pytest.fixture
def macos(monkeypatch):
    """Says for each try to reach another computer what comes of it; after that everything works."""
    monkeypatch.setattr(way, "AGAIN", 0.01)
    get, answers = openai_protocol._get, []

    async def _get(session, service, *more):
        if about := answers.pop(0) if answers else "":
            raise openai_protocol.ServiceError("network", about, about)
        return await get(session, service, *more)
    monkeypatch.setattr(openai_protocol, "_get", _get)
    return answers


async def test_it_goes_on_by_itself_when_they_have_allowed_the_local_network(home, macos):
    async with StandIn(models=[{"id": "a"}], key="") as s:
        macos += ["lan", "lan", "name", "lan"]                              # until they have allowed it macOS finds no names either
        told = []
        t = await other.WAY.connect({"address": s.address}, told.append)
        assert (t.code, t.choices) == ("model", ["a"]) and not macos
        assert len(told) == 5 and all(TEXTS[key][i] in told[-1].says[i] for key in ("lan_refused", "lan_refused_sub") for i in (0, 1)), "and what to press"
        macos += ["lan", "not_running"]                                     # allowed, but the program over there does not run
        assert "does not answer" in (await other.WAY.connect({"address": s.address}, nothing)).says[1] and not macos
        macos += ["name"]
        assert "has the name in" in (await other.WAY.connect({"address": s.address}, nothing)).says[1] and not macos, "nothing to wait for"


async def test_they_never_allow_the_local_network(home, macos, monkeypatch):
    monkeypatch.setattr(way, "THEY_DECIDE", 0.05)
    macos += ["lan"] * 5 + ["name"] * 500
    t = await other.WAY.connect({"address": "192.168.1.20:8000"}, nothing)
    assert (t.kept, t.says, t.fix) == (False, TEXTS["lan_refused"], TEXTS["lan_refused_sub"]) and len(macos) > 400


@pytest.mark.parametrize("says,asked", [
    (Trouble(400, {"error": {"message": "The supported API model names are eyes-pro or eyes-flash, but you passed eyes.", "type": "invalid_request_error"}}), 1),
    (Trouble(400, {"error": "E 4711"}), 3), (Trouble(404, {"error": "?"}), 1)])          # nobody knows these words: but there is a list
async def test_a_model_that_is_not_there_is_called_so_and_the_others_are_offered(acme, says, asked):
    """They had typed "deepseek" for "deepseek-flash", and all they read was that the service did not accept the request."""
    acme.models = [{"id": "big"}, {"id": "eyes-pro", "input_modalities": ["text"]}, {"id": "eyes-flash", "input_modalities": ["text", "image"]}]
    acme.answers = lambda _: says
    t = await other.WAY.connect({"address": acme.address, "key": "sk-test", "model": "eyes"}, nothing)
    assert not t.kept and t.says == ("Acme ไม่มีรุ่น eyes หรือคีย์นี้ใช้รุ่นนี้ไม่ได้", "Acme has no model eyes, or this key may not use it") and len(acme.asked) == asked
    assert t.choices == ["eyes-flash", "big"], "first what sounds like it, and nothing that cannot see"


async def test_a_model_that_is_there_is_not_called_missing(acme):
    acme.models = [{"id": "big"}, {"id": "eyes-pro", "input_modalities": ["text"]}, {"id": "eyes-flash"}]
    acme.answers = lambda _: Trouble(400, {"error": "E 4711"})
    for model, says, others in (("eyes-flash", "Acme did not accept the request", ["big"]), ("eyes-pro", "eyes-pro cannot see pictures", ["big", "eyes-flash"])):
        t = await other.WAY.connect({"address": acme.address, "key": "sk-test", "model": model}, nothing)
        assert (t.kept, t.says[1], t.choices) == (False, says, others)
    acme.models = []                                    # it does not say what it has
    t = await other.WAY.connect({"address": acme.address, "key": "sk-test", "model": "eyes"}, nothing)
    assert (t.says[1], t.choices) == ("Acme did not accept the request", [])


def test_what_is_missing_is_no_key_and_not_a_crash(home):
    for about in ({}, {"address": "https://x.example/v1"}, {"address": "ftp://x", "model": "m"}):
        with pytest.raises(BrainError) as e:
            other.WAY.brain(about)
        assert e.value.code == "no_key" and e.value.final


# ---------------------------------------------------------------- Gemini


@pytest.fixture
async def google(home, monkeypatch):
    async with fake_gemini.Fake() as g:
        gemini._today.clear()
        monkeypatch.setattr(gemini.GeminiKey, "base", g.base)
        yield g


async def test_what_kind_of_key_it_is(google):
    """A free one may be looked at by people at Google: that has to be agreed to. When nobody can tell, it counts as a free one."""
    w = gemini.WAY
    google.next("ok", "ok")                             # the model that only paid keys may use answers
    t = await w.connect({"key": fake_gemini.KEY}, nothing)
    assert t.kept and t.about == {"free": False} and w.consent(t.about, "light") is None and w.brain(t.about) is gemini.PaidGeminiKey
    google.next(fake_gemini.quota(True, 0, "1s", model="gemini-4-neon"), "ok")
    t = await w.connect({"key": fake_gemini.KEY}, nothing)
    assert t.kept and t.about == {"free": True} and "people there may see them" in w.consent(t.about, "light").says[1]
    google.next(fake_gemini.BUSY, "ok")
    assert (await w.connect({"key": fake_gemini.KEY}, nothing)).about == {"free": True} and w.consent({}, "light")
    spent = w.purse.month
    b = w.brain({"free": True})("s", "light")
    await b.start()
    google.next("done\n")
    assert [p async for p in b.ask("x")] and w.purse.month == spent, "a free key costs nothing"
    await b.close()


async def test_a_key_that_google_does_not_know(google):
    t = await gemini.WAY.connect({"key": "AQ.wrong"}, nothing)
    assert not t.kept and t.code == "bad_key" and host.secret_get("gemini") is None


async def test_the_person_hears_when_another_model_answers(google):
    said = []
    await gemini.GeminiKey.watch(None, said.append)
    host.secret_put("gemini", fake_gemini.KEY)
    b = gemini.GeminiKey("s")
    await b.start()
    google.next(fake_gemini.BUSY, "done\n")
    assert "".join([p async for p in b.ask("x")]) == "done\n" and said[0][1] == "Gemini Helium is busy; Gemini 3.5 Flash Lite answers this time"
    await b.close()


async def test_the_doctor(google, home):
    assert [c.ok for c in await asyncio.to_thread(gemini.GeminiKey.check)] == [False]
    host.secret_put("gemini", fake_gemini.KEY)
    assert (await asyncio.to_thread(gemini.GeminiKey.check))[0].ok


# ---------------------------------------------------------------- ChatGPT


@pytest.fixture
async def plan(home, monkeypatch):
    import aiohttp
    o = fake_chatgpt.StandIn()
    url = await o.start()
    monkeypatch.setattr(chatgpt.WAY, "places", chatgpt.Places(auth=url, api=url + "/v1"))
    loop = asyncio.get_running_loop()
    o.browser = True

    async def visit(address):
        async with aiohttp.ClientSession() as s, s.get(address, allow_redirects=o.browser) as r:
            o.came_back = r.headers.get("Location", "")
    monkeypatch.setattr(host, "open_page", lambda address: asyncio.run_coroutine_threadsafe(visit(address), loop))
    yield o
    await chatgpt.WAY.close()
    await o.stop()


async def test_the_sign_in_is_kept_and_taken_back(plan):
    w, steps = chatgpt.WAY, []
    t = await w.connect({}, steps.append)
    assert t.kept and w.connected({}) and steps[0].address.startswith(plan.url) and (folder() / "chatgpt.json").exists()
    assert (await asyncio.to_thread(chatgpt.PlanBrain.check))[0].ok
    await w.close()                                     # another AI, or Khubin has been closed: the sign-in stays
    b = chatgpt.PlanBrain("s")
    await b.start()
    assert "".join([p async for p in b.ask("x")]) == "done\n"
    await b.close()
    t = await w.disconnect({})
    assert not t.kept and not w.connected({}) and len(plan.revoked) == 1
    assert [c.ok for c in await asyncio.to_thread(chatgpt.PlanBrain.check)] == [False]


@pytest.mark.parametrize("says,code", [("no", "declined"), ("no_plan", "no_plan")])
async def test_what_the_person_decides_in_the_browser(plan, says, code):
    plan.person = replace(plan.person, says=says)
    t = await chatgpt.WAY.connect({}, nothing)
    assert not t.kept and t.code == code and all(t.says) and not chatgpt.WAY.connected({})


async def test_an_account_whose_plan_does_not_pay_is_not_kept(plan):
    plan.answers = [{"status": 403, "body": {"error": {"code": "subscription_sharing_user_not_eligible"}}}] * 3
    plan.sockets = 403
    t = await chatgpt.WAY.connect({}, nothing)
    assert not t.kept and "paid plan" in t.fix[1] and not chatgpt.WAY.connected({})


async def test_a_limit_is_no_reason_to_sign_in_again(plan):
    plan.answers = [{"text": "", "fail": {"code": "subscription_sharing_usage_limit_exceeded"}}]
    t = await chatgpt.WAY.connect({}, nothing)
    assert t.kept and t.code == "limit" and "chatgpt.com/settings/usage" in t.fix[1] and chatgpt.WAY.connected({})


async def test_a_browser_on_another_device(plan):
    plan.browser = False                                # it does not get back to this computer
    job = asyncio.create_task(chatgpt.WAY.connect({}, nothing))
    while not getattr(plan, "came_back", ""):
        await asyncio.sleep(0.01)
    assert not chatgpt.WAY.paste("http://127.0.0.1:1/auth/callback?state=x&code=y") and not job.done()
    assert chatgpt.WAY.paste(f"  {plan.came_back}\n") and (await job).kept


async def test_without_a_sign_in_the_first_question_says_what_to_do(plan):
    with pytest.raises(BrainError) as e:
        await chatgpt.PlanBrain("s").start()
    assert e.value.code == "signed_out" and e.value.final and "connected again" in e.value.says[1] and e.value.fix


# ---------------------------------------------------------------- Claude, and what is the same for all


async def test_which_mode_needs_a_consent(home):
    ask = lambda mode: claude.WAY.consent({}, mode)
    assert ask("standard").id == ask("careful").id and "30 days" in ask("standard").says[1] and ask("light") is None


async def test_every_claude_question_of_connecting_and_leaving(home, monkeypatch):
    async with FakeClaude() as c:
        monkeypatch.setattr(claude, "ACCOUNT", claude.Account(c.url))
        t = await claude.WAY.connect({"key": GOOD_KEY}, nothing)
        assert t.kept and claude.WAY.connected({}) and len(c.asked) == 1
        await claude.WAY.disconnect({})
        assert not claude.WAY.connected({})
        assert not (await claude.WAY.connect({"key": "sk-proj-something"}, nothing)).kept, "that is a key for somebody else"
        await claude.WAY.close()


def test_the_bench_says_which_ai(home, monkeypatch):
    monkeypatch.setenv(keys.AI, "other https://openrouter.ai/api/v1 qwen/qwen3.8-27b")
    make = load()
    assert make.models == {"standard": "qwen/qwen3.8-27b"} and make.on_grid and make.service_used.name == "OpenRouter" and ways.chosen() == "other"
    monkeypatch.setenv(keys.AI, "gemini")
    assert load() is gemini.GeminiKey, "whoever starts the bench has agreed"
    kept = KeptFile(home / "sign-in.json")
    kept.save({"client": "c", "access": "a", "refresh": "r", "ends": 1, "renew": 1})
    monkeypatch.setenv(keys.AI, "chatgpt")
    monkeypatch.setenv(keys.KEY_FILE, str(kept.path))
    assert chatgpt.WAY.connected({}) and keys.on_a_desk() == {"env": {keys.AI: "chatgpt", keys.KEY_FILE: str(kept.path)}, "write": [str(home)]}
    monkeypatch.setenv(keys.AI, "nonsense")
    with pytest.raises(BrainError):
        load()


def test_a_key_is_never_in_the_settings_file(home):
    from khubin.core.settings import Settings
    s = Settings()
    s.set("ai", {"way": "openai", "of": {"openai": {"budget": 5}}, "agreed": []})
    assert "ai" in json.loads(s.path.read_text()) and load() is openai_key.OpenAIKey and openai_key.WAY.purse.budget == 5
