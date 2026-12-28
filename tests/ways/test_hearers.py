"""Connecting somebody who turns speech into words: what is kept, what is refused, and what the person is told."""
from __future__ import annotations

import asyncio
import json
from dataclasses import replace

import pytest

from khubin import host
from khubin.core.ways import hearers, net, openai_protocol, transcribe, way
from khubin.core.ways.hearers import LEAST, MOST, WHO, connect, key_for, patience
from khubin.core.ways.openai_protocol import KNOWN, OPENAI, ServiceError
from khubin.core.ways.transcribe import KEEP_NOTHING, length, spoken
from tests.pace import SLOW
from tests.ways.fake_hearing import KINDS, StandIn, Trouble, raw

KEY = "sk-or-v1-0123456789abcdef"


def nothing(step):
    pass


@pytest.fixture
def far(home, monkeypatch):
    """Two services on the internet, played on this computer under a name that counts as far away."""
    for module in (transcribe, openai_protocol):
        monkeypatch.setattr(module, "at_home", lambda h: h != "localhost" and net.at_home(h))

    def at(way_: str, s: StandIn) -> hearers.Who:
        service = {"openai": OPENAI, "openrouter": KNOWN["openrouter.ai"]}[way_]
        monkeypatch.setitem(WHO, way_, replace(WHO[way_], service=replace(service, base=s.address.replace("127.0.0.1", "localhost"))))
        return WHO[way_]
    return at


def base(who: hearers.Who) -> str:
    return who.service.base


# ---------------------------------------------------------------- with a key


@pytest.mark.parametrize("way_", ["openrouter", "openai"])
async def test_with_a_key(far, way_):
    async with StandIn(way_, key=KEY if way_ == "openrouter" else "sk-proj-1") as s:
        who, steps = far(way_, s), []
        t = await connect(who, {"key": f" {s.key}\n"}, {}, True, steps.append)
        assert t.kept and t.about["model"] == who.models[0] and set(t.about) == {"model", "seconds"} and 0.1 <= t.about["seconds"] < 1
        assert t.says[0] == f"ใช้ได้แล้ว ได้ยินประโยคทดสอบว่า “ล้าง cache ใน Chrome” ใช้เวลา {t.about['seconds']:.1f} วินาที"
        assert t.says[1] == f"It works. It heard the test sentence as “ล้าง cache ใน Chrome”, in {t.about['seconds']:.1f} seconds"
        assert host.secret_get(f"speech {base(who)}") == s.key and host.secret_get(f"service {base(who)}") is host.secret_get("openai") is None
        assert [x.says[1] for x in steps] == ["It is listening to a test sentence"]
        assert [length(a.sound) for a in s.asked] == [0.9, length(spoken())] and s.lines == 1, "the time is taken when the line is open"
        t = await connect(who, {"model": who.models[-1]}, t.about, True, nothing)
        assert t.kept and t.about["model"] == who.models[-1], "another model, with the key that we have"


async def test_no_key_and_one_of_another_company(far):
    async with StandIn("openrouter", key=KEY) as s:
        who = far("openrouter", s)
        t = await connect(who, {}, {}, True, nothing)
        assert (t.kept, t.code, t.says[1], t.fix[1]) == (False, "no_key", "There is no key for OpenRouter", "Enter it first")
        for key, whose in (("sk-proj-x", "OpenAI"), ("gsk_x", "Groq"), ("pxa_x", "Paxa Labs")):
            t = await connect(who, {"key": key}, {}, True, nothing)
            assert not t.kept and f"a key for {whose}, not for OpenRouter" in t.says[1]
        assert not s.asked, "it is not even sent there"


async def test_a_wrong_key_is_not_kept_and_the_old_one_stays(far):
    async with StandIn("openrouter", key=KEY) as s:
        who = far("openrouter", s)
        host.secret_put(f"speech {base(who)}", KEY)
        t = await connect(who, {"key": "sk-or-v1-wrong"}, {}, True, nothing)
        assert (t.kept, t.code, t.about) == (False, "bad_key", {}) and "paste it" in t.fix[1] and "Settings" not in str(t.fix)
        assert host.secret_get(f"speech {base(who)}") == KEY and (await connect(who, {}, {}, True, nothing)).kept


async def test_without_credit_nobody_is_taken_but_the_key_stays(far):
    no_credit = Trouble(429, {"error": {"message": "Your credit balance is depleted.", "type": "insufficient_quota", "code": "credit_balance_exhausted"}})
    async with StandIn("openai", key="sk-1", trouble=[no_credit]) as s:
        who = far("openai", s)
        t = await connect(who, {"key": "sk-1"}, {}, True, nothing)
        assert not t.kept and t.says[1] == "Your OpenAI credit is used up" and "billing" in t.fix[1] and t.about == {"model": "gpt-transcribe"}
        assert host.secret_get(f"speech {base(who)}") == "sk-1" and (await connect(who, {}, t.about, True, nothing)).kept, "they need not paste it again"


async def test_the_key_with_which_the_ai_is_asked_is_good_enough(far):
    async with StandIn("openrouter", key=KEY) as a, StandIn("openai", key="sk-1") as b:
        for who, name, key in ((far("openrouter", a), f"service {a.address.replace('127.0.0.1', 'localhost')}", KEY), (far("openai", b), "openai", "sk-1")):
            assert key_for(base(who)) == ("", "")
            host.secret_put(name, key)
            assert (await connect(who, {}, {}, True, nothing)).kept and key_for(base(who)) == (key, "openai" if name == "openai" else "other")
            assert host.secret_get(f"speech {base(who)}") is None, "it is not copied: it goes when they take it away from the AI"
            host.secret_put(f"speech {base(who)}", "of its own")
            assert key_for(base(who)) == ("of its own", "")


async def test_a_disk_that_is_full(far, monkeypatch):
    def full(*_):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(host, "secret_put", full)
    async with StandIn("openrouter", key=KEY) as s:
        who = far("openrouter", s)
        t = await connect(who, {"key": KEY}, {}, True, nothing)
        assert t.kept and "not be saved" in t.says[1] and key_for(base(who))[0] == KEY, "good until Khubin is closed"


# ---------------------------------------------------------------- at an address


@pytest.mark.parametrize("kind,model", [("speaches", "Systran/faster-whisper-small"), ("ollama", "gemma4:e2b"), ("llamacpp", "ggml-org/Qwen3-ASR-0.6B-GGUF"), ("localai", "small-q5"),
                                        ("vllm", "openai/whisper-tiny"), ("whisperasr", "whisper-1"), ("whispercpp", ""), ("whispercpp-plain", "")])
async def test_an_address_is_enough_when_one_model_hears(home, kind, model):
    async with StandIn(kind) as s:
        t = await connect(WHO["other"], {"address": f"127.0.0.1:{s.port}", "key": "", "model": ""}, {}, True, nothing)
        address = f"http://127.0.0.1:{s.port}/inference" if kind == "whispercpp-plain" else s.address
        assert t.kept and (t.about["address"], t.about["model"]) == (address, model) and host.secret_get(f"speech {address}") is None
        assert ("Khubin's own hears Thai better" in str(t.fix)) is (kind in ("speaches", "vllm")), "and nobody shall think that every Whisper is a gain"


async def test_several_models_to_choose_from(home, monkeypatch):
    three = [{"id": m, "task": f"{task}"} for m, task in (("big", "automatic-speech-recognition"), ("v3-large", "automatic-speech-recognition"), ("voice", "text-to-speech"))]
    monkeypatch.setitem(KINDS, "speaches", replace(KINDS["speaches"], lists={"/v1/models": json.dumps({"data": three}, separators=(",", ":"))}))
    async with StandIn("speaches", key="home") as s:
        given = {"address": s.address, "key": "home"}
        t = await connect(WHO["other"], given, {}, True, nothing)
        assert (t.kept, t.code, t.choices, t.about) == (False, "model", ["big", "v3-large"], {})
        t = await connect(WHO["other"], given | {"model": "Large"}, {}, True, nothing)
        assert not t.kept and "has no model Large" in t.says[1] and t.choices == ["v3-large", "big"], "first what sounds like it"
        t = await connect(WHO["other"], given | {"model": "v3-large"}, {}, True, nothing)
        assert t.kept and host.secret_get(f"speech {s.address}") == "home"
        t = await connect(WHO["other"], {}, t.about, True, nothing)
        assert t.kept and t.about["model"] == "v3-large", "chosen again, with one click"
        assert (await connect(WHO["other"], given | {"model": ""}, t.about, True, nothing)).code == "model", "whoever leaves the field empty wants to see the list"


async def test_a_server_that_wants_a_key_is_not_said_to_refuse_one_that_nobody_has_typed(home):
    async with StandIn("speaches", key="home") as s:
        t = await connect(WHO["other"], {"address": s.address, "key": "", "model": ""}, {}, True, nothing)
        assert (t.kept, t.code, t.says[1], t.fix[1]) == (False, "no_key", f"There is no key for 127.0.0.1:{s.port}", "Enter it first")
        t = await connect(WHO["other"], {"address": s.address, "key": "wrong", "model": ""}, {}, True, nothing)
        assert (t.kept, t.code) == (False, "bad_key") and "does not accept this key" in t.says[1]


ODD = Trouble(200, "<!doctype html><title>Sign in to the Wi-Fi</title>")
WHAT_TO_DO = {"too many": (Trouble(429, {"error": {"code": 429, "message": "Rate limit reached: new accounts are limited to 5 requests per minute"}}, {"Retry-After": "7"}), "so many requests", "Wait a moment"),
              "it has trouble itself": (Trouble(502, {"error": {"code": 502, "message": "Provider returned error"}}), "has a problem right now", "Wait a moment"),
              "a page of somebody in between": (ODD, "has a problem right now", "Wait a moment"),
              "no credit": (Trouble(402, {"error": {"code": 402, "message": "Insufficient credits"}}), "credit is used up", "then connect again"),
              "something that nobody has foreseen": (Trouble(400, {"error": "E 4711"}), "did not accept the request", "tell us: menu ⋮ > Report a problem")}


@pytest.mark.parametrize("name", WHAT_TO_DO)
async def test_whoever_connects_reads_what_to_do_next(far, name):
    """While they talk nothing has to be done about these. On the page nothing goes on by itself."""
    trouble, says, fix = WHAT_TO_DO[name]
    async with StandIn("openrouter", key=KEY, trouble=[trouble] * 3) as s:
        t = await connect(far("openrouter", s), {"key": KEY}, {}, True, nothing)
        assert not t.kept and says in t.says[1] and fix in t.fix[1] and all(t.fix), "an address that nobody has typed cannot be checked"


async def test_without_the_internet_that_is_where_to_look(far, monkeypatch):
    async with StandIn("openrouter", key=KEY) as s:
        who = far("openrouter", s)
    t = await connect(who, {"key": KEY}, {}, True, nothing)
    assert not t.kept and t.says[1] == "There is no connection to OpenRouter" and "internet connection" in t.fix[1]
    server, address = await raw()                       # somebody at home who hangs up without a word: there it is the address
    t = await connect(WHO["other"], {"address": address, "model": "m"}, {}, True, nothing)
    server.close()
    assert not t.kept and "no connection to 127.0.0.1" in t.says[1] and "address and the port" in t.fix[1]


async def test_a_model_that_cannot_hear(home):
    deaf = Trouble(400, {"error": {"message": "\"gemma3:270m\" does not support audio input", "type": "invalid_request_error"}})
    async with StandIn("ollama", trouble=[deaf]) as s:
        t = await connect(WHO["other"], {"address": s.address, "model": "gemma3:270m"}, {}, True, nothing)
        assert not t.kept and t.says[1] == "gemma3:270m cannot hear" and t.fix[1] == "Choose another model" and t.choices == ["gemma4:e2b"]


async def test_a_model_that_knows_no_thai(home):
    async with StandIn("parakeet") as s:
        t = await connect(WHO["other"], {"address": s.address}, {}, True, nothing)
        assert not t.kept and "ฟังภาษาไทยไม่ออก" in t.says[0] and "Lang cash ne chrome" in t.says[1]
        t = await connect(WHO["other"], {"address": s.address}, {}, False, nothing)
        assert t.kept and "It works, but does not know Thai" in t.says[1], "whoever speaks English may want it all the same"


async def test_whoever_is_told_to_choose_another_model_gets_them_to_choose_from(far, monkeypatch):
    deaf_to_thai = replace(KINDS["speaches"], heard="Lang cash ne chrome.")
    two = [{"id": m, "task": "automatic-speech-recognition"} for m in ("english-only", "whisper-large-v3")]
    for lists, choices, fix in ((two, ["whisper-large-v3"], "Choose another model"), (two[:1], [], "no other model")):
        monkeypatch.setitem(KINDS, "speaches", replace(deaf_to_thai, lists={"/v1/models": json.dumps({"data": lists}, separators=(",", ":"))}))
        async with StandIn("speaches") as s:
            t = await connect(WHO["other"], {"address": s.address, "model": "english-only"}, {}, True, nothing)
            assert not t.kept and "does not know Thai" in t.says[1] and t.choices == choices and fix in t.fix[1]
    # OpenAI has only one, and nobody has seen yet whether it knows Thai
    monkeypatch.setitem(KINDS, "openai", replace(KINDS["openai"], heard="Lancash, Necrone."))
    gone = Trouble(404, {"error": {"message": "The model `gpt-transcribe` does not exist or you do not have access to it.", "code": "model_not_found"}})
    for trouble in ([], [gone]):
        async with StandIn("openai", key="sk-1", trouble=trouble) as s:
            t = await connect(far("openai", s), {"key": "sk-1"}, {}, True, nothing)
            assert not t.kept and t.choices == [] and "no other model" in t.fix[1] and "Khubin's own" in t.fix[1]


async def test_a_server_that_still_loads_its_model(home, monkeypatch):
    slept = []
    monkeypatch.setattr(hearers.asyncio, "sleep", lambda s, real=asyncio.sleep: slept.append(s) or real(0))
    for given in ({}, {"model": "m"}):                  # it has no list as long as it loads
        async with StandIn("llamacpp", loading=4) as s:
            assert (await connect(WHO["other"], {"address": s.address, **given}, {}, True, nothing)).kept and slept.count(1) == 4
        slept.clear()


@pytest.mark.parametrize("kind", ["ollama", "speaches", "whisperasr", "llamacpp"])
async def test_a_program_without_a_model_that_hears(home, monkeypatch, kind):
    """As it is right after it was installed, or with models that only read and write."""
    only_writes = '{"data":[{"id":"gemma3:270m"}]}', '{"models":[{"name":"gemma3:270m","capabilities":["completion"]}]}'
    llamacpp = 501, '{"error":{"code":501,"message":"The current model does not support audio input.","type":"not_supported_error"}}'
    for lists in ({"/v1/models": '{"object":"list","data":[]}'}, dict(zip(("/v1/models", "/api/tags"), only_writes))):
        monkeypatch.setitem(KINDS, kind, replace(KINDS[kind], lists=lists, nameless=KINDS[kind].nameless or llamacpp))
        async with StandIn(kind) as s:
            t = await connect(WHO["other"], {"address": s.address}, {}, True, nothing)
            assert not t.kept and t.says[1] == "The program there has no model that can hear yet" and "ollama pull gemma4:e2b" in t.fix[0] and not t.choices


async def test_a_server_that_still_fetches_its_model_is_not_called_slow(home, monkeypatch):
    """llama.cpp says so while it downloads, for minutes. With the address alone, and with a model."""
    monkeypatch.setattr(hearers, "LIST_AT_HOME", 0.2)
    monkeypatch.setattr(hearers, "TRY_AT_HOME", 0.2)
    for given in ({}, {"model": "m"}):
        async with StandIn("llamacpp", loading=1000) as s:
            t = await connect(WHO["other"], {"address": s.address, **given}, {}, True, nothing)
            assert not t.kept and t.says[1] == f"127.0.0.1:{s.port} is still loading its model" and "then try again" in t.fix[1]


async def test_the_time_is_that_of_a_model_that_is_awake_and_nobody_is_taken_for_whom_nobody_waits(home, monkeypatch):
    async with StandIn("ollama", late=[0.5, 0.1]) as s:
        t = await connect(WHO["other"], {"address": s.address}, {}, True, nothing)
        assert t.kept and 0.1 <= t.about["seconds"] < 0.4 and t.fix == ""
    for took, kept, says in ((3.0, True, "slow for talking"), (6.0, False, "a smaller model")):
        t = hearers.judged("m", "ล้างแคชในโครม", took, True)
        assert t.kept is kept and says in t.fix[1] and "graphics card" in t.fix[1]
        far = hearers.judged("m", "ล้างแคชในโครม", took, True, home=False)
        assert far.says == t.says and "internet" in far.fix[1] and "graphics card" not in far.fix[1], "nobody can give OpenRouter a graphics card"
    assert hearers.judged("m", "", 0.5, True).says[1] == "It heard nothing in the test sentence"
    assert "6 seconds" in t.says[1] and patience(length(spoken()), 5.0) == MOST, "for this one every sentence would come too late"


async def test_somebody_who_never_answers(home, monkeypatch):
    monkeypatch.setattr(hearers, "TRY_AT_HOME", 0.2)
    async with StandIn("ollama", late=60) as s:
        t = await connect(WHO["other"], {"address": s.address}, {}, True, nothing)
        await asyncio.sleep(0.05 * SLOW)
        assert not t.kept and t.says[1] == f"127.0.0.1:{s.port} takes too long to answer" and s.gone == 1


async def test_what_is_wrong_with_an_address(home, monkeypatch):
    for address, says, fix in (("http://speech.example.com", "no address that can be used", "begins with https://"), ("", "no address that can be used", "192.168.1.20:8080")):
        t = await connect(WHO["other"], {"address": address, "key": "k"}, {}, True, nothing)
        assert not t.kept and says in t.says[1] and fix in t.fix[1]
    async with StandIn("ollama") as s:
        pass
    t = await connect(WHO["other"], {"address": s.address, "model": "m"}, {}, True, nothing)
    assert t.says[1] == f"Nobody answers at 127.0.0.1:{s.port}" and t.fix[1] == "Start the program there first"
    refused = lambda about: ServiceError("network", "", about)
    for about, address, fix in (("not_running", "nas.local", "Add its port"), ("not_running", "nas.local:8000", "the firewall there"),
                                ("address", "localhost:1234", "LM Studio cannot turn speech into text")):
        async def no(self, *_a, about=about, **_k):
            raise refused(about).worded(self.service, self.model, transcribe.WORDS)
        monkeypatch.setattr(transcribe.Line, "transcribe", no)
        t = await connect(WHO["other"], {"address": address, "model": "m"}, {}, True, nothing)
        assert not t.kept and fix in t.fix[1]


@pytest.mark.parametrize("model", ["", "m"])
async def test_it_goes_on_by_itself_when_macos_has_been_told_that_we_may(home, monkeypatch, model):
    monkeypatch.setattr(way, "AGAIN", 0.01)
    ask, answers, told = transcribe.Line._ask, ["lan", "lan", "name", "lan"], []

    async def held_back(self, *a):
        if about := answers.pop(0) if answers else "":
            raise ServiceError("network", about, about)
        return await ask(self, *a)
    monkeypatch.setattr(transcribe.Line, "_ask", held_back)
    async with StandIn("llamacpp") as s:
        t = await connect(WHO["other"], {"address": s.address, "model": model}, {}, True, told.append)
        assert t.kept and not answers and any("Allow it in the settings of the system" in x.says[1] or "press “Allow”" in x.says[1] for x in told)


async def test_giving_up_hangs_up(far):
    async with StandIn("openrouter", key=KEY, late=30) as s:
        job = asyncio.create_task(connect(far("openrouter", s), {"key": KEY}, {}, True, nothing))
        while not s.asked:
            await asyncio.sleep(0.01)
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
        await asyncio.sleep(0.05 * SLOW)
        assert s.gone == 1 and key_for(base(WHO["openrouter"])) == ("", "")


# ---------------------------------------------------------------- and the rest


async def test_what_runs_on_this_computer_is_offered(home, monkeypatch):
    monkeypatch.setitem(KINDS, "vllm", replace(KINDS["vllm"], lists={"/v1/models": '{"data":[{"id":"somebody/chat-7b"}]}'}))
    async with StandIn("ollama") as a, StandIn("speaches") as b, StandIn("vllm") as c, StandIn("openai") as d:
        async with StandIn("speaches") as gone:
            pass
        monkeypatch.setattr(hearers, "PORTS", {a.port: "Ollama", b.port: "", c.port: "", gone.port: ""})
        assert await hearers.nearby() == [(a.address, "Ollama", "gemma4:e2b"), (b.address, f"localhost:{b.port}", "Systran/faster-whisper-small")], "and nothing that only may hear"
        assert not d.looked and not any(s.asked for s in (a, b, c)), "nobody else is asked, and nothing is said to them"


@pytest.mark.parametrize("seconds,took,waits", [
    (1.0, 0.6, 3.1), (1.76, 0.6, 3.1), (4.0, 0.6, 3.86), (4.0, 1.3, 5.45), (4.0, 0.1, 2.73), (30.0, 0.5, MOST), (4.0, 20.0, MOST), (0.3, 0.0, LEAST)])
def test_how_long_somebody_waits(seconds, took, waits):
    assert patience(seconds, took) == pytest.approx(waits, abs=0.01)


def test_the_page_can_say_who_it_is():
    assert list(WHO) == ["own", "openrouter", "openai", "other"] and WHO["openrouter"].models == KEEP_NOTHING
    for w in WHO.values():
        assert all(all(pair) for pair in (w.name, w.costs, w.privacy))
    assert all(m.partition("/")[0] in hearers.MAKERS for m in KEEP_NOTHING), "who gets the sound is told by name"
