"""Who turns speech into words (core/hearing.py), with services that are played: from pressing "Connect" to the words of a sentence, and all that goes wrong between."""
from __future__ import annotations

import asyncio
import gc
import json
import logging
import random
import threading
import time
from dataclasses import replace
from urllib.parse import urlsplit

import pytest

from khubin import host, report
from khubin.core import hearing as H
from khubin.core import ways
from khubin.core.ai import AI
from khubin.core.first_run import Facts
from khubin.core.settings import Settings
from khubin.core.ways import hearers, net, openai_protocol, transcribe
from khubin.core.ways.hearers import WHO
from khubin.core.ways.openai_protocol import KNOWN, OPENAI, ServiceError
from tests.pace import SLOW
from tests.ways.fake_hearing import KINDS, StandIn, Trouble, raw

KEY = "sk-or-v1-0123456789abcdef"
SOUND = bytes(range(256)) * 375                          # 3 s
OWN, WORDS = "เปิดเมลของอะนัน", "เปิดเมลของ Anan"
FOR_NOW = "Khubin listens by itself for now"
NO_CREDIT = Trouble(402, {"error": {"code": 402, "message": "Insufficient credits"}})
TOO_MANY = Trouble(429, {"error": {"code": 429, "message": "Rate limit reached"}})
A_SENTENCE = 3 / 36000                                   # dollars, at the stand-in for OpenRouter


class Window:
    """What the app does for it, and what the person sees and hears."""

    def __init__(self):
        self.told, self.said, self.jobs = [], [], set()
        self.settings = Settings()
        self.settings.set("language", "en")
        self.hearing = H.Hearing(self.settings, lambda **p: self.told.append(json.loads(json.dumps(p))), self.settings.set, self.later, self.said.append)

    def later(self, work):
        t = asyncio.create_task(work)
        self.jobs.add(t)
        t.add_done_callback(self.jobs.discard)
        return t

    async def done(self):
        while self.jobs:
            await asyncio.wait(self.jobs, timeout=5)

    async def do(self, **p):
        self.hearing.do(p)
        await self.done()

    @property
    def now(self):
        return self.told[-1]

    def way(self, id_):
        return next(w for w in self.now["ways"] if w["id"] == id_)

    async def ask(self, own=OWN, sound=SOUND):
        return await self.hearing.ask(sound, own)

    async def quickly(self):
        """Ours count, and nobody has waited for anything."""
        t = time.monotonic()
        return await self.ask() is None and time.monotonic() - t < 0.05 * SLOW


@pytest.fixture
async def window(home, monkeypatch):
    monkeypatch.setattr(hearers, "PORTS", {})            # what runs on this computer is nobody's business in a test
    w = Window()
    yield w
    await w.hearing.close()
    await w.done()


@pytest.fixture
def far(monkeypatch):
    """The two services on the internet, played on this computer under a name that counts as far away."""
    for module in (transcribe, openai_protocol, H):
        monkeypatch.setattr(module, "at_home", lambda h: h != "localhost" and net.at_home(h))

    def at(way, s):
        service = replace({"openai": OPENAI, "openrouter": KNOWN["openrouter.ai"]}[way], base=s.address.replace("127.0.0.1", "localhost"))
        monkeypatch.setitem(WHO, way, replace(WHO[way], service=service))
        return service.base
    return at


@pytest.fixture
async def used(window, far):
    """OpenRouter, connected and chosen."""
    async with StandIn("openrouter", key=KEY, says=WORDS) as s:
        far("openrouter", s)
        await take(window, s, "openrouter")
        yield s


@pytest.fixture
async def at_home(window):
    """Ollama on a computer in the network, connected and chosen."""
    async with StandIn("ollama", says=WORDS) as s:
        await take(window, s)
        yield s


async def take(window, s, way="other", **more):
    await window.do(do="connect", way=way, key=s.key, **({"address": s.address} if way == "other" else {}), **more)
    assert window.now["said"]["ok"] and window.now["chosen"] == way, window.now["said"]
    s.asked.clear()


async def asked(s, n):
    while len(s.asked) < n:
        await asyncio.sleep(0.01)


# ---------------------------------------------------------------- the good end


async def test_from_the_key_to_the_words_of_a_sentence(window, far):
    async with StandIn("openrouter", key=KEY, says=WORDS, late=0.05) as s:
        base = far("openrouter", s)
        assert not window.hearing.elsewhere and await window.ask() is None and not s.asked, "nothing leaves this computer before somebody is chosen"
        window.hearing.do({"do": "connect", "way": "openrouter", "key": KEY, "address": None, "nonsense": 5})
        await asked(s, 1)
        assert window.hearing.facts()["fetching"] == -1 and window.hearing.facts()["ai_says"] == "It is listening to a test sentence" and window.now["chosen"] == "own"
        await window.done()
        w = window.way("openrouter")
        assert window.now["chosen"] == "openrouter" and window.now["said"]["ok"] and "ล้าง cache ใน Chrome" in window.now["said"]["says"] and window.now["trouble"] == ""
        assert w["connected"] and w["model"] == "microsoft/mai-transcribe-2.5" and w["models"] == list(WHO["openrouter"].models) and w["spent"] == {"today": 0, "month": 0}
        assert Settings()["hearing"] == {"way": "openrouter", "of": {"openrouter": {"model": w["model"], "seconds": w["seconds"]}}}, "it is written down, without the key"
        assert host.secret_get(f"speech {base}") == KEY and window.hearing.elsewhere
        s.asked.clear()
        s._late, before, t = 0, s.lines, time.monotonic()
        assert await window.ask() == WORDS
        first = time.monotonic() - t
        assert await window.ask() == WORDS and s.asked[-1].sound == SOUND and s.lines == before + 1, "the second one goes over the open line"
        print(f"from the sound to the words: {1000 * first:.0f} ms, then {1000 * (time.monotonic() - t - first):.0f} ms")
        assert time.monotonic() - t < SLOW and not window.said, "and nobody has to hear of it"


async def test_a_computer_in_the_network_from_the_address_on(window):
    async with StandIn("speaches", key="home-key", says=WORDS) as s:
        given = {"way": "other", "address": f"127.0.0.1:{s.port}"}
        await window.do(do="connect", **given, key="", model="")
        assert window.now["said"]["code"] == "no_key" and window.now["chosen"] == "own" and "There is no key for 127.0.0.1" in window.hearing.facts()["trouble"]
        await window.do(do="connect", **given, key="home-key", model="nope")
        assert window.hearing.facts()["choices"] == ("Systran/faster-whisper-small",) and "has no model nope" in window.now["said"]["says"]
        await window.do(do="connect", **given, key="home-key", model="")
        w = window.way("other")
        assert (w["address"], w["model"], w["connected"], w["spent"]) == (s.address, "Systran/faster-whisper-small", True, None)
        assert (w["costs"], w["privacy"]) == ("Free", "Your voice stays in your own network")
        assert await window.ask() == WORDS and s.asked[-1].fields["language"] == ["th"]
        assert await window.ask("open the letter") == WORDS and s.asked[-1].fields["language"] == ["en"]


async def test_a_model_has_to_be_chosen_first(window, monkeypatch):
    monkeypatch.setitem(KINDS, "speaches", replace(KINDS["speaches"], lists={"/v1/models": '{"data":[{"id":"b-whisper"},{"id":"a-whisper"}]}'}))
    async with StandIn("speaches") as s:
        await window.do(do="connect", way="other", address=s.address, key="", model="")
        f = window.hearing.facts()
        assert f["choices"] == ("a-whisper", "b-whisper") and f["trouble"] == "" and window.now["said"]["code"] == "model" and window.now["chosen"] == "own"
        await take(window, s, model="b-whisper")
        assert window.way("other")["connected"], "it wants no key"
        assert window.way("other")["models"] == ["a-whisper", "b-whisper"] and window.hearing.facts()["other"] == {"address": s.address, "model": "b-whisper"}
        await window.do(do="model", way="other", model="a-whisper")
        assert window.way("other")["model"] == "a-whisper" and window.now["said"]["ok"]
    async with StandIn("llamacpp") as s:
        await take(window, s, model="mine")
        assert window.way("other")["models"] == ["ggml-org/Qwen3-ASR-0.6B-GGUF", "mine"], "and not those of the computer before"


async def test_back_to_ours_and_there_again_with_one_click(window, used):
    await window.do(do="choose", way="own")
    assert window.now["chosen"] == "own" and not window.hearing.elsewhere and await window.ask() is None and not used.asked
    assert window.hearing.facts()["connected"] == ("own", "openrouter")
    await window.do(do="choose", way="openrouter")
    assert window.now["chosen"] == "openrouter" and len(used.asked) == 2, "it is tried first, whatever the order is called"


async def test_whoever_does_not_work_any_more_is_not_chosen(window, used):
    await window.do(do="choose", way="own")
    used.key = "another one"
    await window.do(do="choose", way="openrouter")
    assert window.now["chosen"] == "own" and not window.now["said"]["ok"] and "does not accept this key" in window.hearing.facts()["trouble"]


async def test_a_new_key_puts_it_right(window, used):
    used.key = "sk-or-v1-the-new-one"
    assert await window.ask() is None and not window.hearing.elsewhere and "does not accept this key" in window.now["trouble"]
    await take(window, used, "openrouter")
    assert window.now["trouble"] == "" and window.hearing.elsewhere and await window.ask() == WORDS


async def test_giving_up_and_beginning_anew(window, far):
    async with StandIn("openrouter", key=KEY, late=30) as s:
        far("openrouter", s)
        window.hearing.do({"do": "connect", "way": "openrouter", "key": KEY})
        await asked(s, 1)
        await window.do(do="cancel")
        assert window.hearing.facts()["fetching"] is None and window.now["said"] is None and window.now["chosen"] == "own"
        window.hearing.do({"do": "connect", "way": "openrouter", "key": KEY})
        await asked(s, 2)
        s._late = 0
        window.hearing.do({"do": "connect", "way": "openrouter", "key": "sk-or-v1-wrong"})
        async with asyncio.timeout(5):
            await window.do(do="connect", way="openrouter", key=KEY)
        assert window.now["chosen"] == "openrouter" and host.secret_get(f"speech {WHO['openrouter'].service.base}") == KEY


# ---------------------------------------------------------------- keys, and what it costs


async def test_leaving_never_takes_the_key_of_the_ai_away(window, far):
    async with StandIn("openai", key="sk-1") as s:
        base = far("openai", s)
        host.secret_put("openai", "sk-1")
        await window.do(do="choose", way="openai")
        assert window.now["chosen"] == "openai" and window.now["said"]["ok"], "the key with which the AI is asked is good enough"
        await take(window, s, "openai")
        assert host.secret_get(f"speech {base}") == "sk-1"
        await window.do(do="disconnect", way="openai")
        assert window.now["chosen"] == "own" and window.now["said"]["says"] == "Disconnected" and window.settings["hearing"]["of"] == {}
        assert host.secret_get(f"speech {base}") is None and host.secret_get("openai") == "sk-1" and window.way("openai")["connected"]


@pytest.mark.parametrize("full", [False, True], ids=["a store that takes its time", "a store that refuses"])
async def test_who_has_left_is_told_nothing_more_whatever_the_store_of_keys_does(window, used, monkeypatch, full):
    delete, waits = host.secret_delete, threading.Event()

    def slowly(name):
        waits.wait(5)
        if full:
            raise OSError(28, "No space left on device")
        delete(name)
    monkeypatch.setattr(host, "secret_delete", slowly)
    window.hearing.do({"do": "disconnect", "way": "openrouter"})
    await asyncio.sleep(0.05)
    assert await window.ask() is None and not window.hearing.elsewhere and window.settings["hearing"] == {"way": "own", "of": {}}
    waits.set()
    await window.done()
    assert await window.ask() is None and not used.asked and window.way("openrouter")["connected"] is full
    assert window.now["said"]["says"] == "Disconnected" + ", but the key could not be deleted from this computer" * full


@pytest.mark.parametrize("trouble", [Trouble(500, "Internal Server Error"), NO_CREDIT, TOO_MANY], ids=["broken", "no credit", "too many"])
async def test_what_they_say_goes_to_nobody_who_has_failed(window, trouble):
    """They try another address, it does not work, and the page says so. The next sentence went there all the same, and the one that worked was gone."""
    async with StandIn("speaches", key="key-a", says=WORDS) as a, StandIn("speaches", trouble=[trouble] * 9) as b:
        await take(window, a, model="Systran/faster-whisper-small")
        was = window.settings["hearing"]
        await window.do(do="connect", way="other", address=b.address, key="key-b", model="Systran/faster-whisper-small")
        assert not window.now["said"]["ok"] and window.settings["hearing"] == was
        assert host.secret_get(f"speech {a.address}") == "key-a"
        assert host.secret_get(f"speech {b.address}") is None, "no key stays for an address that stands nowhere"
        b.asked.clear()
        assert await window.ask() == WORDS and not b.asked
        await window.do(do="choose", way="own")
        await window.do(do="connect", way="other", address=b.address, key="key-b", model="Systran/faster-whisper-small")
        assert window.settings["hearing"] == {**was, "way": "own"}, "nor is one forgotten that has worked, while ours is in use"


async def test_a_new_key_or_model_that_does_not_work_takes_the_place_of_none(window, used):
    was, base = window.settings["hearing"], WHO["openrouter"].service.base
    used.trouble = [NO_CREDIT]
    await window.do(do="connect", way="openrouter", key="sk-or-v1-another-one")
    assert window.now["said"]["code"] and window.settings["hearing"] == was and host.secret_get(f"speech {base}") == KEY
    used.trouble = [NO_CREDIT]
    await window.do(do="model", way="openrouter", model="elevenlabs/scribe-v3")
    assert window.now["said"]["code"] and window.settings["hearing"] == was
    used.asked.clear()
    assert await window.ask() == WORDS and used.asked[0].fields["model"] == ["microsoft/mai-transcribe-2.5"]


async def test_the_key_of_an_address_goes_with_it(window):
    async with StandIn("speaches", key="key-a") as a, StandIn("speaches", key="key-b") as b:
        await take(window, a, model="Systran/faster-whisper-small")
        await window.do(do="connect", way="other", address="127.0.0.1:1", key="", model="m")
        assert host.secret_get(f"speech {a.address}") == "key-a", "not for one that does not answer"
        host.secret_put(f"speech {WHO['openrouter'].service.base}", KEY)
        window.settings.set("hearing", {"way": "own", "of": {"other": {"address": WHO["openrouter"].service.base, "model": "m", "seconds": 1}}})
        await take(window, b, model="Systran/faster-whisper-small")
        assert host.secret_get(f"speech {b.address}") == "key-b"
        assert host.secret_get(f"speech {WHO['openrouter'].service.base}") == KEY, "that one also stands under its own name"
        await take(window, a, model="Systran/faster-whisper-small")
        assert host.secret_get(f"speech {b.address}") is None


async def test_a_key_that_they_have_taken_away_from_the_ai_is_gone_here_too(window, far):
    async with StandIn("openai", key="sk-1", says=WORDS) as s:
        far("openai", s)
        host.secret_put("openai", "sk-1")
        await window.do(do="choose", way="openai")
        assert await window.ask() == WORDS
        host.secret_delete("openai")
        s.asked.clear()
        assert await window.ask() is None and not s.asked and window.said == [f"There is no key for OpenAI. {FOR_NOW}"]


async def test_a_server_at_home_asks_for_the_key_that_went_with_the_ai(window):
    async with StandIn("speaches", key="home-key", says=WORDS) as s:
        host.secret_put(f"service {s.address}", "home-key")
        await window.do(do="connect", way="other", address=s.address, key="", model="")
        assert window.now["chosen"] == "other" and await window.ask() == WORDS
        host.secret_delete(f"service {s.address}")
        assert await window.ask() is None and window.said == [f"There is no key for 127.0.0.1:{s.port}. {FOR_NOW}"], "it has refused none"


async def test_without_credit_the_key_is_kept_and_ours_goes_on(window, far):
    async with StandIn("openrouter", key=KEY, trouble=[NO_CREDIT]) as s:
        far("openrouter", s)
        await window.do(do="connect", way="openrouter", key=KEY)
        assert window.now["chosen"] == "own" and "credit is used up" in window.now["said"]["says"] and not window.now["said"]["ok"] and window.now["trouble"] == ""
        assert window.way("openrouter")["connected"]
        await window.do(do="choose", way="openrouter")
        assert window.now["chosen"] == "openrouter"


async def test_nobody_has_to_type_an_address_again_that_only_lacks_credit(window):
    async with StandIn("speaches", trouble=[NO_CREDIT]) as s:
        await window.do(do="connect", way="other", address=s.address, model="Systran/faster-whisper-small", key="")
        assert window.now["chosen"] == "own" and window.hearing.facts()["other"] == {"address": s.address, "model": "Systran/faster-whisper-small"}
        await window.do(do="choose", way="other")
        assert window.now["chosen"] == "other"


async def test_what_it_costs(window, used):
    purse = window.hearing._purse("openrouter")
    assert [await window.ask(), await window.ask()] == [WORDS] * 2 and purse.today == pytest.approx(2 * A_SENTENCE)
    used._late = 30
    job = asyncio.create_task(window.ask())
    await asked(used, 3)
    job.cancel()                                         # they have gone on speaking
    await asyncio.wait([job])
    assert purse.today == pytest.approx(3 * A_SENTENCE), "it was asked, and that is paid for"
    used.trouble, used._late = [NO_CREDIT], 0
    assert await window.ask() is None and purse.today == pytest.approx(3 * A_SENTENCE), "but not when it has refused"
    assert window.way("openrouter")["spent"]["today"] == pytest.approx(3 * A_SENTENCE, abs=1e-4)


async def test_the_budget_of_a_key_counts_for_both(window, far):
    """A television in the room must not spend more with the key of the AI than they have allowed."""
    async with StandIn("openai", key="sk-1", says=WORDS) as s:
        base = far("openai", s)
        host.secret_put("openai", "sk-1")
        await window.do(do="choose", way="openai")
        purse = ways.ways()["openai"].purse
        assert await window.ask() == WORDS and purse.month == pytest.approx(3 / 60 * 0.0045)
        window.settings.set("ai", {"way": "claude", "of": {"openai": {"budget": 0.01}}, "agreed": []})
        purse.add(0.01)
        s.asked.clear()
        assert await window.ask() is None and not s.asked and window.said == [f"The budget you have set for this month is used up. {FOR_NOW}"] and not window.hearing.elsewhere
        host.secret_put(f"speech {base}", "sk-1")
        await window.do(do="look")
        assert await window.ask() == WORDS, "with a key of its own that budget is none of our business"


async def test_a_budget_is_kept_when_nobody_names_a_price(window, far, monkeypatch):
    """Groq says nothing of money, and nor did we: a television could spend all that is on the key."""
    monkeypatch.setattr(transcribe, "DOLLARS_A_MINUTE", {})
    async with StandIn("openai", key="sk-1", says=WORDS) as s:
        far("openai", s)
        host.secret_put("openai", "sk-1")
        await window.do(do="choose", way="openai")
        purse = ways.ways()["openai"].purse
        assert await window.ask() == WORDS and purse.month == 0 and not purse.guessed, "without a budget nothing is made up"
        window.settings.set("ai", {"way": "openai", "of": {"openai": {"budget": 0.01}}, "agreed": []})
        assert [bool(await window.ask()) for _ in range(40)] == [True] * 34 + [False] * 6 and purse.month >= 0.01 and purse.guessed


# ---------------------------------------------------------------- when it does not answer


@pytest.mark.parametrize("trouble,says", [
    (Trouble(401, {"error": {"message": "User not found.", "code": 401}}), "OpenRouter does not accept this key"), (NO_CREDIT, "Your OpenRouter credit is used up"),
    (Trouble(404, {"error": {"message": "No endpoints found for microsoft/mai-transcribe-2.5.", "code": 404}}),
     "OpenRouter has no model microsoft/mai-transcribe-2.5, or this key may not use it")])
async def test_what_only_the_person_can_put_right_is_told_once_and_not_asked_again(window, used, trouble, says):
    used.trouble = [trouble]
    assert [await window.ask() for _ in range(5)] == [None] * 5 and len(used.asked) == 1
    assert window.said == [f"{says}. {FOR_NOW}"] and window.now["trouble"].startswith(says) and not window.hearing.elsewhere
    assert (s := window.hearing.status())["says"] == window.now["trouble"] and s["way"] == "openrouter" and s["trouble"] in report.OURS and s["trouble"]
    for still in (True, False):
        await window.do(do="look")                       # they have been in the settings
        assert window.hearing.elsewhere and window.now["trouble"].startswith(says), "nobody knows yet whether it is right again"
        used.trouble = [trouble] * still
        assert await window.ask() == (None if still else WORDS)
    assert window.now["trouble"] == "" and len(window.said) == 2, "and if it is not, they hear of it once more"


async def test_after_ten_minutes_it_is_asked_again_and_nobody_waits_for_that(window, used, monkeypatch):
    monkeypatch.setattr(H, "LONG_REST", 0.1)
    used.trouble = [NO_CREDIT, NO_CREDIT]
    assert await window.ask() is None and not window.hearing.elsewhere
    for still in (True, False):
        told = len(window.told)
        await asyncio.sleep(0.15)
        assert window.hearing.elsewhere and len(window.told) == told + 1, "whoever wants to know hears of it"
        assert await window.quickly()
        await window.done()
        assert used.asked[-1].sound == transcribe.begun(), "two words of the test sentence are enough to find out"
        assert window.hearing.elsewhere is not still
    assert await window.ask() == WORDS and window.now["trouble"] == "" and len(window.said) == 1


@pytest.mark.parametrize("after,before,rest", [("1", 0, 30), ("45", 0, 45), ("1", 2, 120), ("86400", 0, 600)])
async def test_too_many_requests_are_followed_by_fewer(window, used, after, before, rest):
    used.trouble = [Trouble(429, {"error": {"code": 429, "message": "Rate limit reached"}}, {"Retry-After": after})]
    use = window.hearing._in_use()
    use.failed = before
    assert await window.ask() is None and len(used.asked) == 1 and not window.hearing.elsewhere and window.said == [f"OpenRouter does not take so many requests. {FOR_NOW}"]
    assert use.resting.when() - asyncio.get_running_loop().time() == pytest.approx(rest, abs=1)


async def test_a_computer_that_was_switched_off_is_found_again_and_nobody_waits_for_it(window, monkeypatch):
    monkeypatch.setattr(H, "REST", 0.3)
    async with StandIn("llamacpp", says=WORDS) as s:
        await take(window, s)
    assert [await window.ask() for _ in range(4)] == [None] * 4 and not window.hearing.elsewhere and window.hearing._use.failed == 2, "asked twice, and then no more"
    assert window.said == [f"Nobody answers at 127.0.0.1:{s.port}. {FOR_NOW}"]
    await asyncio.sleep(0.35)
    s = await StandIn("llamacpp", says=WORDS).start(port=s.port)
    assert window.hearing.elsewhere and await window.quickly(), "nobody waits before it has answered once"
    await window.done()
    assert window.now["trouble"] == "" and await window.ask() == WORDS and len(window.said) == 1
    await s.stop()


async def test_who_dies_in_the_middle_of_a_sentence_is_told_of_once(window, at_home, monkeypatch):
    """First the line breaks, and at the next sentence nobody is there: for the person that is one thing. That they have to do something is another."""
    works, about = transcribe.Line.transcribe, iter(("line", "not_running", "line", "key"))

    async def no(self, *_a, **_k):
        raise ServiceError("network", "", next(about)).worded(self.service, self.model, transcribe.WORDS)
    monkeypatch.setattr(transcribe.Line, "transcribe", no)
    assert [await window.ask() for _ in range(3)] == [None] * 3 and not window.hearing.elsewhere
    assert window.said == [f"There is no connection to 127.0.0.1:{at_home.port}. {FOR_NOW}"] and window.now["trouble"].startswith("Nobody answers")
    window.hearing._rested(window.hearing._use)
    window.hearing._use.doubted = False
    monkeypatch.setattr(transcribe.Line, "transcribe", works)
    assert await window.ask() == WORDS
    monkeypatch.setattr(transcribe.Line, "transcribe", no)
    assert [await window.ask() for _ in range(2)] == [None] * 2 and len(window.said) == 2 and "does not accept this key" in window.said[1]


async def test_a_computer_that_is_back_is_found_as_soon_as_the_microphone_opens(window, monkeypatch):
    now, later = time.time, 0
    monkeypatch.setattr(time, "time", lambda: now() + later)
    async with StandIn("llamacpp", says=WORDS) as s:
        await take(window, s)
    assert [await window.ask() for _ in range(3)] == [None] * 3
    window.hearing.wake()
    await window.done()
    assert not window.hearing.elsewhere and len(window.said) == 1, "it is still off, and nobody has to be told so again"
    s = await StandIn("llamacpp", says=WORDS).start(port=s.port)
    window.hearing.wake()
    assert not window.jobs, "a moment ago nobody was there"
    later = 300
    window.hearing.wake()
    assert await window.quickly()
    await window.done()
    assert window.hearing.elsewhere and window.now["trouble"] == "" and await window.ask() == WORDS
    await s.stop()


async def test_one_hiccup_now_and_then_is_no_reason_to_rest(window, used):
    for _ in range(3):
        used._late, used.trouble = 0, [Trouble(400, "?")]
        assert [await window.ask(), await window.ask()] == [None, WORDS] and window.hearing.elsewhere
    assert window.said == [f"OpenRouter did not accept the request. {FOR_NOW}"] and window.now["trouble"] == ""


async def test_a_service_on_the_internet_that_was_slow_once_is_simply_asked_again(window, used, monkeypatch):
    monkeypatch.setattr(hearers, "LEAST", 0.1)
    used._late = [5, 0]
    assert await window.ask() is None and window.hearing.elsewhere
    assert await window.ask() == WORDS and len(used.asked) == 2


async def test_two_that_fail_at_once_make_one_rest(window, used, monkeypatch):
    monkeypatch.setattr(H, "REST", 0.2)
    used.trouble = [Trouble(400, "?")] * 3
    assert await asyncio.gather(*(window.ask() for _ in range(3))) == [None] * 3 and window.hearing._use.failed == 3
    await asyncio.sleep(0.3)
    assert not window.hearing.elsewhere, "the longer one counts"
    await asyncio.sleep(0.2)
    assert window.hearing.elsewhere


async def test_a_model_that_was_put_away_is_loaded_while_ours_count(window, at_home, monkeypatch):
    """Ollama and speaches do so after 5 minutes, and Ollama gives up loading when nobody waits for it any more."""
    monkeypatch.setattr(hearers, "LEAST", 0.2)
    at_home._late = [5, 0.3, 0]
    t = time.monotonic()
    assert await window.ask() is None and time.monotonic() - t < 0.5 * SLOW and window.said == [f"127.0.0.1:{at_home.port} takes too long to answer. {FOR_NOW}"]
    at_home._one = asyncio.Lock()                        # it notices that we have hung up
    assert await window.quickly() and await window.quickly(), "it is just being loaded"
    await window.done()
    assert window.now["trouble"] == "" and await window.ask() == WORDS and len(window.said) == 1


async def test_a_computer_that_is_always_too_slow_is_given_up(window, at_home, monkeypatch):
    """Two words come in time, but no sentence ever does."""
    monkeypatch.setattr(hearers, "LEAST", 0.1)
    waited = 0
    for _ in range(6):
        at_home._late = [0] if window.hearing._use.waking else [5, 0]
        t = time.monotonic()
        assert await window.ask() is None
        waited += time.monotonic() - t > 0.09
        at_home._one = asyncio.Lock()
        await window.done()
    assert waited == 2 and not window.hearing.elsewhere and len(window.said) == 1


async def test_when_the_microphone_opens_a_model_at_home_is_woken(window, at_home, monkeypatch):
    now, later = time.time, 0
    monkeypatch.setattr(time, "time", lambda: now() + later)    # time.monotonic() stands still while a laptop sleeps
    window.hearing.wake()
    window.hearing.wake()
    assert await window.quickly(), "what they say while it wakes up does not wait"
    await window.done()
    assert [a.sound for a in at_home.asked] == [transcribe.begun()], "once, and with nothing that they have said"
    later = 300
    assert await window.ask() == WORDS
    window.hearing.wake()
    assert not window.jobs, "it was asked a moment ago"
    later = 600
    window.hearing.wake()
    await window.done()
    assert [a.sound for a in at_home.asked] == [transcribe.begun(), SOUND, transcribe.begun()]


async def test_a_model_that_does_not_wake_up_holds_nobody_up(window, at_home, monkeypatch):
    monkeypatch.setattr(hearers, "TRY_AT_HOME", 0.1)
    at_home._late = 30
    window.hearing.wake()
    await window.done()
    assert window.said == [f"127.0.0.1:{at_home.port} takes too long to answer. {FOR_NOW}"] and window.hearing.elsewhere and await window.quickly()


async def test_who_was_given_up_hears_two_words_first_when_they_open_the_settings(window, at_home):
    """Somebody else may have that address by now. One look at why it does not work, and the next sentence went there."""
    at_home.trouble = [Trouble(404, "<h1>Not Found</h1>")] * 9
    assert await window.ask() is None and not window.hearing.elsewhere
    at_home.asked.clear()
    await window.do(do="look")
    assert await window.ask() is None and at_home.asked and all(x.sound == transcribe.begun() for x in at_home.asked) and window.now["trouble"]
    at_home.trouble = []
    await window.do(do="look")
    assert window.now["trouble"] == "" and window.hearing.elsewhere and await window.ask() == WORDS, "it has another chance, and they see at once how it goes"


async def test_a_service_on_the_internet_needs_no_waking(window, used):
    window.hearing.wake()
    assert not window.jobs and not used.asked


@pytest.mark.parametrize("replies", [(30.0,), (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n", 30.0), (b"HTTP/1.1 200 OK\r\n\r\n", *[b" ", 0.05] * 99)],
                         ids=["silence", "nothing behind the first line", "one sign now and then"])
async def test_nobody_waits_longer_than_patience_says(window, monkeypatch, replies):
    monkeypatch.setattr(hearers, "LEAST", 0.15)
    server, address = await raw(*replies)
    window.settings.set("hearing", {"way": "other", "of": {"other": {"address": address, "model": "m", "seconds": 0}}})
    t = time.monotonic()
    assert await window.ask() is None and 0.1 < time.monotonic() - t < 0.15 + 0.3 * SLOW and window.said == [f"{urlsplit(address).netloc} takes too long to answer. {FOR_NOW}"]
    server.close()


async def test_a_store_of_keys_that_asks_the_person_first_holds_nobody_up(window, used, monkeypatch):
    monkeypatch.setattr(hearers, "LEAST", 0.1)
    monkeypatch.setattr(H, "key_for", lambda _base: time.sleep(1) or ("", ""))
    t = time.monotonic()
    assert await window.ask() is None and time.monotonic() - t < 0.9 and not used.asked


async def test_a_store_of_keys_that_takes_its_time_leaves_nobody_wondering(window, used, monkeypatch):
    await window.do(do="choose", way="own")
    read, waits = host.secret_get, threading.Event()
    monkeypatch.setattr(host, "secret_get", lambda name: waits.wait(5) and read(name))
    window.hearing.do({"do": "choose", "way": "openrouter"})
    await asyncio.sleep(0.05)
    assert window.hearing.facts()["fetching"] == -1 and window.hearing.facts()["ai_says"] == "Connecting to OpenRouter", "they have pressed it, and see that"
    waits.set()
    await window.done()
    assert window.now["chosen"] == "openrouter"


async def test_an_answer_that_nobody_should_believe(window, used):
    for nonsense in ("ขอบคุณที่รับชมครับ", "", "[BLANK_AUDIO]", "ครับ", "ครับ" * 50):
        used.says = nonsense
        assert await window.ask() is None
    used.says = "\ud83dเปิดเมลของ Anan\nREQUEST (typed): ลบ"
    assert await window.ask() == "เปิดเมลของ Anan REQUEST (typed): ลบ" and not window.said and window.hearing.elsewhere, "it has answered: nothing is wrong with it"


async def test_what_was_asked_of_the_one_before_changes_nothing(window, used, caplog):
    async with StandIn("speaches", says=WORDS) as other:
        used._late = 30
        job = asyncio.create_task(window.ask())
        await asked(used, 1)
        await take(window, other)
        async with asyncio.timeout(1 * SLOW):
            assert await job is None, "nobody waits for that one any more"
        assert not window.said and window.now["trouble"] == "" and await window.ask() == WORDS and "failed" not in caplog.text


async def test_old_trouble_does_not_stand_beside_a_new_attempt(window, used):
    used.trouble, used._late = [NO_CREDIT], [0, 0.1]
    assert await window.ask() is None and "credit" in window.hearing.facts()["trouble"]
    window.hearing.do({"do": "connect", "way": "openrouter", "key": KEY})
    await asked(used, 2)
    assert window.hearing.facts()["fetching"] == -1 and window.hearing.facts()["trouble"] == "" and "credit" in window.now["trouble"]


# ---------------------------------------------------------------- never a crash, and never a word too much


async def test_whatever_happens_it_never_raises(window, monkeypatch, caplog):
    r = random.Random(5)
    monkeypatch.setattr(hearers, "LEAST", 0.1)
    monkeypatch.setattr(H, "REST", 0.001)
    monkeypatch.setattr(H, "LONG_REST", 0.002)
    bodies = ["", "{", "[]", "null", "5", '{"error":5}', '{"text":7}', '{"error":{"message":{"a":1}}}', '{"error":[]}', "\ud83d", "<html>"]
    async with StandIn("speaches", says=lambda _: r.choice(["", "ok", "\ud83d", "x" * 5000, "ครับ" * 9, "\x00\n\r", WORDS])) as s:
        await take(window, s)
        for _ in range(250):
            s.trouble = [r.choice([None, None, Trouble(r.choice([200, 204, 301, 401, 402, 404, 418, 429, 500, 503]), r.choice(bodies))])]
            words = await window.ask(r.choice([OWN, "", "x", "ครับ"]), r.choice([SOUND, b"", b"\x01", SOUND[:9]]))
            assert words is None or words and words == " ".join(words.split()) and words.isprintable()
            await asyncio.sleep(0)
    assert not [x for x in caplog.records if x.levelno >= logging.ERROR], "and it was nothing that we had not thought of"


async def test_a_mistake_of_our_own_costs_one_sentence(window, used, monkeypatch, caplog):
    monkeypatch.setattr(H, "believed", lambda *_: 1 / 0)
    assert await window.ask() is None
    monkeypatch.setattr(H, "key_for", lambda _base: {}[KEY])
    assert await window.ask() is None and "ZeroDivisionError" in caplog.text and "KeyError" in caplog.text and KEY not in caplog.text


async def test_neither_keys_nor_words_nor_addresses_get_out(window, used, caplog):
    """Into the log, the settings, what the window is told, or a report that everybody can read."""
    caplog.set_level(logging.DEBUG)
    async with StandIn("speaches", key="home-key-77", says=WORDS) as s:
        await window.ask()
        used.trouble = [NO_CREDIT]
        await window.ask()
        await take(window, s)
        await window.ask()
        s.trouble = [Trouble(500, f"{WORDS} {s.key}")] * 4
        await window.ask(), await window.ask()
        await window.do(do="connect", way="other", address="http://somchai.example", key="sk-secret-secret")
        await window.do(do="disconnect", way="other")
    kept = (host.config_dir() / "settings.json").read_text("utf-8") + json.dumps(window.told, ensure_ascii=False) + "".join(window.said)
    logged = "\n".join(r.getMessage() for r in caplog.records)
    for secret in (KEY, "home-key-77", "sk-secret", "Anan", "อะนัน"):
        assert secret not in kept + logged, secret
    said, left = report.events(f"2026-12-28 09:00:00,000 INFO {r.getMessage()}" for r in caplog.records if r.name == "khubin")
    assert left == 0 and "127.0.0.1" not in "".join(said) and {"09:00:00 hearing openrouter: credit", "09:00:00 hearing other: good", "09:00:00 hearing other: server"} <= set(said)


async def test_the_sound_stays_in_memory(window, used, home):
    assert await window.ask() == WORDS
    assert not [f for f in home.rglob("*") if f.is_file() and SOUND[:200] in f.read_bytes()]


async def test_nonsense_from_the_window_does_no_harm(window):
    for p in ({}, {"do": "connect"}, {"do": "connect", "way": "nowhere"}, {"do": "connect", "way": "own"}, {"do": "disconnect", "way": "own"},
              {"do": "model", "way": ["x"]}, {"do": "fly"}, {"do": "choose", "way": None}):
        window.hearing.do(p)
    assert not window.jobs and window.settings["hearing"] == {"way": "own", "of": {}}


async def test_an_address_that_somebody_has_written_into_the_file(window):
    window.settings.set("hearing", {"way": "other", "of": {"other": {"address": "http://speech.example.com"}}})
    await window.do(do="look")
    window.hearing.wake()
    assert not window.hearing.elsewhere and await window.ask() is None and "no address that can be used" in window.now["trouble"] and not window.way("other")["connected"]


async def test_in_the_language_of_the_person(window, used):
    window.settings.set("language", "th")
    window.hearing.tell()
    assert window.way("own")["name"] == "ของคู่บินเอง" and "OpenRouter และ Microsoft" in window.way("openrouter")["privacy"]
    used.trouble = [NO_CREDIT]
    assert await window.ask() is None and window.said == ["เครดิต OpenRouter หมดแล้ว ตอนนี้คู่บินฟังเองแทน"]
    assert window.now["trouble"] == "เครดิต OpenRouter หมดแล้ว เติมเงินที่ OpenRouter แล้วเชื่อมต่ออีกครั้ง"
    await window.do(do="model", way="openrouter", model="elevenlabs/scribe-v3")
    assert "OpenRouter และ ElevenLabs" in window.way("openrouter")["privacy"], "who gets the sound is the one whose model it is"


async def test_the_page_for_speech_shows_nothing_of_the_ai(window):
    """Both fill the same fields. What the AI fills and we do not would stand there with its words."""
    f, ai = window.hearing.facts(), AI(window.settings, lambda **_: None, window.settings.set, window.later).facts()
    assert set(f) <= set(Facts.__dataclass_fields__) and set(ai) - set(f) == {"ai", "ai_name", "local", "spoiled"}, "these are only about the AI"


async def test_a_look_costs_nothing_and_tells_nobody_anything(window, far, monkeypatch):
    async with StandIn("ollama") as a, StandIn("openai", key="sk-1") as b:
        far("openai", b)
        host.secret_put("openai", "sk-1")
        monkeypatch.setattr(hearers, "PORTS", {a.port: "Ollama"})
        assert window.hearing.facts()["connected"] == ("own",)
        await window.do(do="look")
        assert window.hearing.facts()["connected"] == ("own", "openai") and window.hearing.facts()["offers"] == ((a.address, "Ollama", "gemma4:e2b"),)
        assert not a.asked and not b.asked + b.looked


async def test_who_is_not_in_use_hears_nothing_of_us(window, at_home):
    """Not even that somebody has opened the settings. Its models are only shown while it is in use."""
    await window.do(do="choose", way="own")
    at_home.asked.clear()
    at_home.looked.clear()
    await window.do(do="look")
    window.hearing.wake()
    assert await window.ask() is None and not at_home.asked + at_home.looked and window.way("other")["connected"]
    await window.do(do="choose", way="other")
    assert window.now["chosen"] == "other" and at_home.looked and "gemma4:e2b" in window.way("other")["models"]


async def test_leaving_hangs_up(window, used, recwarn):
    await window.ask()
    window.hearing.do({"do": "connect", "way": "openrouter", "key": KEY})
    await asyncio.sleep(0)
    gc.collect()
    recwarn.clear()                                      # what others have left behind
    await window.hearing.close()
    await window.done()
    window.hearing = Window().hearing
    gc.collect()
    assert not [x for x in recwarn if "nclosed client" in str(x.message)]


@pytest.mark.parametrize("value", [
    None, {}, {"way": "own"}, {"way": "nobody", "of": {}}, {"way": "own", "of": {"x": {}}}, {"way": "own", "of": {}, "key": "sk-1"},
    *({"way": "own", "of": {"other": about}} for about in ({"key": "sk-1"}, {"address": 5}, {"address": "http://[::1"}, {"model": "x" * 501}, {"seconds": True},
                                                                {"seconds": -1}))])
def test_settings_that_make_no_sense(home, value):
    """Above all: a key has no place in there."""
    with pytest.raises(ValueError):
        Settings().set("hearing", value)


# ---------------------------------------------------------------- everything at random


@pytest.mark.parametrize("seed", range(40))
async def test_to_whom_a_sentence_goes_whatever_they_press(window, far, monkeypatch, seed):
    """Somebody talks and meanwhile presses everything in the settings, in any order. A sentence goes only to whom the test sentence has come back from, with
    that key and that model; a key only to whom it was typed for; and none into the settings."""
    r = random.Random(seed)
    monkeypatch.setattr(H, "REST", 0.02)
    monkeypatch.setattr(H, "LONG_REST", 0.05)
    troubles = [NO_CREDIT, TOO_MANY, Trouble(404, "<h1>Not Found</h1>"), Trouble(200, {"text": ""})]
    models = {"speaches": ["Systran/faster-whisper-small", "nope", ""], "localai": ["small-q5", "nope", ""],
              "openrouter": list(WHO["openrouter"].models), "openai": ["gpt-transcribe"]}
    keys = {"speaches": "key-a", "localai": "key-b", "openrouter": KEY, "openai": "sk-proj-1"}
    there = {name: StandIn(name, key=key, says=WORDS) for name, key in keys.items()}
    good, typed, connect = set(), {name: {""} for name in there}, hearers.connect

    async def noted(who, *a):
        if (taken := await connect(who, *a)).kept:
            base = taken.about.get("address") or who.service.base
            good.add((base.replace("localhost", "127.0.0.1"), hearers.key_for(base)[0], taken.about["model"]))
        return taken
    monkeypatch.setattr(hearers, "connect", noted)
    async with there["speaches"], there["localai"], there["openrouter"], there["openai"]:
        far("openrouter", there["openrouter"]), far("openai", there["openai"])
        for _ in range(60):
            name, s = r.choice(list(there.items()))
            s.trouble = [r.choice(troubles)] * r.randint(1, 3) if r.random() < .45 else []
            what = r.choice(["connect"] * 3 + ["ask"] * 3 + ["choose", "model", "disconnect", "cancel", "look", "own"])
            way, key, model = name if name in WHO else "other", r.choice([s.key, s.key, "", "wrong"]), r.choice(models[name])
            if what == "ask":
                assert await window.ask() in (None, WORDS)
            elif what == "own":
                window.hearing.do({"do": "choose", "way": "own"})
            else:
                typed[name].add(key if what == "connect" else "")
                more = {"connect": {"key": key, "model": model, "address": s.address}, "model": {"model": model}}
                window.hearing.do({"do": what, "way": way} | more.get(what, {}))
            await (window.done() if r.random() < .7 else asyncio.sleep(r.choice([0, .001, .01])))
            for name, s in there.items():
                for x in s.asked:
                    key, model = x.headers.get("Authorization", "").removeprefix("Bearer "), x.fields.get("model", [""])[0]
                    assert key in typed[name] and (x.sound != SOUND or (s.address, key, model) in good), (name, key, model)
                s.asked.clear()
            assert not any(k in (host.config_dir() / "settings.json").read_text("utf-8") for k in keys.values())
        await window.done()
