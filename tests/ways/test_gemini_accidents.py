"""Accidents that the first round of tests had not thought of: each of them once broke the way to Gemini."""
import asyncio
import json
import ssl
import subprocess
import time

import pytest
from aiohttp import web

from khubin.core.ways import gemini as gb
from tests.pace import SLOW
from tests.ways.fake_gemini import BAD_KEY, BAD_NEW_KEY, KEY, NO_ROOM, Answer, Fake, error, quota
from khubin.core.ways.gemini import GeminiBrain, GeminiError, Profile, check_key, explain
from khubin.core.ways.grid import Grid, Places
from khubin.core.actions import LineReader, parse_line
from khubin.core.mind import Mind
from khubin.core.prompt import Said, Screen, system_prompt, turn_text

JPEG = b"\xff\xd8\xff\xe0" + bytes(300)
SIZE = (1456, 819)


@pytest.fixture(autouse=True)
def fresh():
    gb._today.clear()


@pytest.fixture
async def g():
    async with Fake() as fake:
        yield fake
        assert not fake.wrong


async def brain(g, profile="standard", **kw):
    b = GeminiBrain("You are Khuhu. (x y are pixels of the newest picture, from the top left)", kw.pop("key", KEY), SIZE, profile, base=g.base, **kw)
    await b.start()
    return b


async def all_of(b, text="REQUEST (typed): save it", pictures=(JPEG,)):
    return "".join([p async for p in b.ask(text, pictures)])


def through(text: str, *cuts: int) -> str:
    p, out, at = Places(Grid(SIZE)), "", 0
    for c in (*cuts, len(text)):
        out += p.feed(text[at:c])
        at = c
    return out + p.finish()


# ---------------------------------------------------------------- what comes in pieces


class Raw:
    """A server that sends exactly these bytes, piece by piece, whatever it is asked."""

    def __init__(self, status: str, pieces: list[bytes], pause: float = 0.005):
        self.status, self.pieces, self.pause = status, pieces, pause

    async def __aenter__(self):
        async def serve(r, w):
            try:
                while True:
                    await r.readuntil(b"\r\n\r\n")
                    w.write(f"HTTP/1.1 {self.status}\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n".encode())
                    for p in self.pieces:
                        w.write(b"%x\r\n%s\r\n" % (len(p), p))
                        await w.drain()
                        await asyncio.sleep(self.pause)
                    w.write(b"0\r\n\r\n")
            except (asyncio.IncompleteReadError, ConnectionError):
                w.close()
        self.s = await asyncio.start_server(serve, "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self.s.sockets[0].getsockname()[1]}/v1"
        return self

    async def __aexit__(self, *_):
        self.s.close()


def cut(body: object, n: int) -> list[bytes]:
    data = json.dumps(body, indent=2).encode()
    return [data[i:i + n] for i in range(0, len(data), n)]


async def test_the_long_list_of_models_is_read_to_its_end():
    """Google's real server gives 1 to 7 kB with the first read. A good key was called bad because of that."""
    some = [{"name": f"models/{m}", "description": "x" * 600, "supportedGenerationMethods": ["generateContent"]} for m in [*(f"other-{i}" for i in range(80)), *gb.LEVELS]]
    async with Raw("200 OK", cut({"models": some}, 2200)) as s:
        assert await check_key("k", base=s.base) == list(gb.LEVELS)


async def test_a_limit_that_comes_in_pieces_is_understood():
    async with Raw("429 Too Many Requests", cut(quota(True, 20, "26099s").body, 200)) as s:
        b = GeminiBrain("s", KEY, SIZE, Profile("gemini-helium", "minimal"), base=s.base)
        with pytest.raises(GeminiError) as e:
            await b.start()
        assert e.value.reason == "per_day" and e.value.quota == 20


# ---------------------------------------------------------------- what Google really says


async def test_a_new_key_that_is_refused(g):
    """All keys since 28 May 2026: 401 with the very words that an old one gets with 400."""
    assert explain(401, BAD_NEW_KEY.body).reason == "key_new" and explain(400, BAD_KEY.body).reason == "key_invalid"
    b = await brain(g)
    g.next(BAD_NEW_KEY)
    with pytest.raises(GeminiError) as e:
        await all_of(b)
    assert (e.value.code, e.value.reason) == ("bad_key", "key_new")
    await b.close()


async def test_a_model_that_has_been_retired_is_not_taken_for_a_bad_key(g):
    """Seen with the 2.5 models in August 2026: 401 for a while, before it became 404."""
    told, real = [], g._get

    async def get(req):
        return web.json_response(BAD_NEW_KEY.body, status=401) if req.match_info["model"] == "gemini-helium" else await real(req)
    g._get = get
    app = web.Application()
    app.router.add_get("/v1/models/{model}", get)
    app.router.add_post("/v1/models/{call}", g._post)
    r = web.AppRunner(app)
    await r.setup()
    site = web.TCPSite(r, "127.0.0.1", 0)
    await site.start()
    b = GeminiBrain("s", KEY, SIZE, base=f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/v1", on_switch=lambda *a: told.append(a))
    await b.start()
    assert b.model == "gemini-3.5-flash-lite" and told[0][2] == "model_gone" and await all_of(b) == "done\n"
    await b.close()
    await r.cleanup()


async def test_no_room_is_not_a_limit_of_the_person(g):
    b = await brain(g)
    g.next(NO_ROOM, "done\n")
    assert await all_of(b) == "done\n" and [q["model"] for q in g.asked] == ["gemini-helium", "gemini-3.5-flash-lite"]
    await b.close()


async def test_too_quick_for_a_free_key_the_other_model_answers_this_question(g):
    """5 requests a minute are not enough for a request of six steps, and nobody waits for 41 s in the middle of it."""
    told = []
    b = await brain(g, free=True, on_switch=lambda *a: told.append(a))
    g.next(quota(False, 5, "41s"), "look\n", "done\n")
    assert await all_of(b) == "look\n" and await all_of(b, "two") == "done\n"
    assert [q["model"] for q in g.asked] == ["gemini-helium", "gemini-3.5-flash-lite", "gemini-helium"] and told[0][2] == "per_minute"
    await b.close()


@pytest.mark.parametrize("text,code,reason", [
    ("Project 123456789012 must be verified before it can use the Gemini API Free tier. Verify the project at https://aistudio.google.com/verify?project=1, or set up billing at https://aistudio.google.com/billing to use the paid tier instead.", "bad_key", "verify"),
    ("Your billing account has a payment that needs verification.", "limit", "billing"),
    ("Your project has been denied access. Please contact support.", "bad_key", "no_access")])
def test_what_a_403_is_about(text, code, reason):
    e = explain(403, error(403, "PERMISSION_DENIED", text).body)
    assert (e.code, e.reason) == (code, reason)


# ---------------------------------------------------------------- refusals


async def test_a_refusal_without_a_name_is_asked_once_more_and_a_real_one_is_not(g):
    """blockReason OTHER comes and goes with the very same question (topic 197487); it costs nothing."""
    b = await brain(g)
    g.next(Answer([{"promptFeedback": {"blockReason": "OTHER"}}], finish="STOP"), "done\n")
    assert await all_of(b) == "done\n" and len(g.asked) == 2
    g.next(Answer([{"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}}], finish="STOP"), "never\n")
    with pytest.raises(GeminiError) as e:
        await all_of(b)
    assert e.value.code == "refused" and len(g.asked) == 3
    await b.close()


async def test_what_was_refused_is_not_sent_again_with_every_question(g):
    m = Mind(lambda: GeminiBrain(system_prompt(SIZE), KEY, SIZE, base=g.base))
    await m.start()

    async def ask(name):
        return "".join([p async for p in m.ask(lambda: f"short {name}", lambda: f"full {name}", [JPEG])])
    g.next(Answer(['click 500 500 "A"\ntype "08'], finish="SPII"), "done\n")
    with pytest.raises(GeminiError) as e:
        await ask("one")
    assert e.value.code == "refused"
    assert await ask("two") == "done\n"
    sent = json.dumps(g.asked[-1]["body"]["contents"])
    assert "one" not in sent and "full two" in sent     # a fresh session, which is told everything
    await m.close()


# ---------------------------------------------------------------- answers that are none, or end badly


async def test_an_answer_without_a_word_is_asked_for_again_but_only_once(g):
    b = await brain(g)
    g.next(Answer([], finish="STOP"), "done\n")
    assert await all_of(b) == "done\n" and len(g.asked) == 2
    g.next(Answer([], finish="STOP"), Answer([{"candidates": [{"content": {}, "finishReason": "STOP"}]}, {"candidates": []}], finish="STOP"))
    assert await all_of(b) == "" and len(g.asked) == 4      # the program tells it to write an action line
    assert await all_of(b, "two") == "done\n"
    await b.close()


@pytest.mark.parametrize("answer", [
    Answer(['click 500 500 "A"\nkey enter\n'], finish="MALFORMED_FUNCTION_CALL"), Answer(['click 500 500 "A"\nkey enter\n'], finish=None),
    Answer(['click 500 500 "A"\nkey enter\n'], bare=error(503, "UNAVAILABLE", "The service is currently unavailable.").body)])
async def test_after_complete_lines_the_next_picture_simply_goes_on(g, answer):
    """The lines have been carried out. To end the whole request with "Google is busy" now would throw good work away."""
    b = await brain(g)
    g.next(answer, "done\n")
    assert await all_of(b) == 'click 728 410 "A"\nkey enter\n' and len(g.asked) == 1
    assert await all_of(b, "RESULT: all 2 lines were carried out.") == "done\n"
    await b.close()


async def test_half_a_text_to_type_is_not_typed(g):
    b = await brain(g)
    g.next(Answer(['type "Dear all,\nwe'], finish=None))
    with pytest.raises(GeminiError) as e:
        await all_of(b)
    assert e.value.reason == "broke_off"
    await b.close()


# ---------------------------------------------------------------- stopping, and several things at once


async def test_two_questions_at_the_same_moment(g):
    b = await brain(g)
    one, two = await asyncio.gather(all_of(b, "one"), all_of(b, "two"))
    assert (one, two) == ("", "done\n") and b._turn is None
    assert await all_of(b, "three") == "done\n"
    assert [m["parts"][-1]["text"] for m in g.asked[-1]["body"]["contents"]] == ["two", "done\n", "three"]
    await b.close()


async def test_a_stop_while_it_waits_out_a_limit(g):
    b = await brain(g)
    g.next(quota(False, 5, "3s"), "never\n")
    t = asyncio.create_task(all_of(b))
    await asyncio.sleep(0.2)
    since = time.monotonic()
    await b.interrupt()
    assert await t == "" and time.monotonic() - since < 0.05 * SLOW
    await asyncio.sleep(0.1)
    assert len(g.asked) == 1 and b._turn is None
    await b.close()


async def test_a_stop_before_anybody_reads_and_ten_in_a_row(g):
    b = await brain(g)
    q = b.ask("one", [JPEG])
    await b.interrupt()                                 # nothing runs yet, so there is nothing to stop
    assert "".join([p async for p in q]) == "done\n"
    for i in range(10):
        g.next(Answer(["look\n"] * 50, pause=0.01))
        t = asyncio.create_task(all_of(b, f"n{i}"))
        await asyncio.sleep(0.03)
        await b.interrupt()
        await t
    g.answers.clear()
    assert await all_of(b, "last") == "done\n"
    await asyncio.sleep(0.1)
    assert not b._chores and not b._old
    await b.close()


async def test_somebody_waiting_with_a_free_key_is_told_so(g):
    """Mind says it only when it asks the spare, and with a free key it never does: 45 s of silence. Free keys need 5 to 9 s at times."""
    heard = []

    def slow():
        heard.append(time.monotonic() - since)
    m = Mind(lambda: GeminiBrain(system_prompt(SIZE), KEY, SIZE, "light", base=g.base, free=True), on_slow=slow)
    await m.start()
    g.next(Answer(["done\n"], first=4.6))
    since = time.monotonic()
    assert "".join([p async for p in m.ask(lambda: "s", lambda: "f", [JPEG])]) == "done\n" and len(g.asked) == 1
    assert len(heard) == 1 and 3.9 < heard[0] < 4.5
    await m.close()


# ---------------------------------------------------------------- the line


async def test_a_line_is_not_trusted_after_a_rest(g, monkeypatch):
    """The laptop has slept, or a router has forgotten the line: the question would hang, and so would the one to the spare."""
    b = await brain(g)
    await all_of(b)
    assert g.lines == 1
    real = time.time
    monkeypatch.setattr(gb.time, "time", lambda: real() + 3600)
    assert await all_of(b, "two") == "done\n" and g.lines == 2
    await asyncio.sleep(0.05)
    assert not b._old and len(g.asked[-1]["body"]["contents"]) == 3        # a new line, the same conversation
    await b.close()


async def test_the_key_never_follows_a_redirect():
    got = []

    async def other(req):
        got.append(req.headers.get("x-goog-api-key"))
        return web.json_response({"name": "models/x"})

    async def first(req):
        raise web.HTTPFound(f"http://localhost:{port}/v1/models/x")
    runners = []
    for host, handler in (("127.0.0.1", other), ("127.0.0.1", first)):
        r = web.AppRunner(web.Application())
        r.app.router.add_route("*", "/{x:.*}", handler)
        await r.setup()
        site = web.TCPSite(r, host, 0)
        await site.start()
        runners.append(r)
        if handler is other:
            port = site._server.sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/v1"
    with pytest.raises(GeminiError):
        await GeminiBrain("s", KEY, SIZE, base=base).start()
    with pytest.raises(GeminiError):
        await check_key(KEY, base=base)
    assert got == []
    for r in runners:
        await r.cleanup()


async def test_a_certificate_that_nobody_knows_is_not_called_a_missing_line(tmp_path):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", tmp_path / "k.pem", "-out", tmp_path / "c.pem", "-days", "2", "-subj", "/CN=localhost"],
                   check=True, capture_output=True)
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(tmp_path / "c.pem", tmp_path / "k.pem")
    s = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0, ssl=ctx)
    b = GeminiBrain("s", KEY, SIZE, base=f"https://127.0.0.1:{s.sockets[0].getsockname()[1]}/v1")
    with pytest.raises(GeminiError) as e:
        await b.start()
    assert (e.value.code, e.value.reason) == ("network", "certificate")
    s.close()


async def test_the_proxy_of_the_system_is_used(g, monkeypatch):
    seen = []

    async def proxy(req):
        seen.append(req.host)
        return web.json_response({"name": "models/gemini-helium"})
    server = web.Server(proxy)
    r = web.ServerRunner(server)
    await r.setup()
    site = web.TCPSite(r, "127.0.0.1", 0)
    await site.start()
    monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}")
    monkeypatch.delenv("no_proxy", raising=False)
    b = GeminiBrain("s", KEY, SIZE, base="http://gemini.invalid/v1")
    await b.start()
    assert seen == ["gemini.invalid"]
    await b.close()
    assert gb.way_out("http://127.0.0.1:1/v1") is None and GeminiBrain("s", KEY, SIZE, base="http://gemini.invalid/v1", proxy="")._proxy is None
    await r.cleanup()


# ---------------------------------------------------------------- the key, the model, the money


async def test_a_key_as_people_paste_it(g):
    b = await brain(g, key=f"​ {KEY[:5]}\r\n{KEY[5:]} \n")
    assert await all_of(b) == "done\n" and "gemini-helium" in await check_key(f"{KEY}​\n", base=g.base)
    await b.close()
    for nothing in ("", " \n", "คีย์"):
        with pytest.raises(GeminiError) as e:
            await GeminiBrain("s", nothing, SIZE, base=g.base).start()
        assert (e.value.code, e.value.reason) == ("no_key", "no_key")


async def test_no_new_session_asks_a_model_that_is_used_up_for_today(g, monkeypatch):
    told = []
    b = await brain(g, free=True, on_switch=lambda *a: told.append(a))
    g.next(quota(True, 20, "26099s"), "look\n", "done\n")
    assert await all_of(b) == "look\n"
    other = await brain(g, free=True, on_switch=lambda *a: told.append(a))      # Mind makes new ones all the time
    assert await all_of(other) == "done\n" and len(told) == 1
    assert [q["model"] for q in g.asked] == ["gemini-helium", "gemini-3.5-flash-lite", "gemini-3.5-flash-lite"]
    real = time.time
    monkeypatch.setattr(gb.time, "time", lambda: real() + 26200)
    await all_of(b, "the next day")
    assert g.asked[-1]["model"] == "gemini-helium"      # and back again
    await b.close()
    await other.close()


async def test_is_free_before_the_start_and_after_the_end(g):
    b = GeminiBrain("s", KEY, SIZE, base=g.base)
    assert await b.is_free() is None
    await b.start()
    await b.close()
    assert await b.is_free() is None and not g.asked


async def test_from_12_january_the_cache_costs_more(g, monkeypatch):
    b = await brain(g)
    g.next(Answer(["look\n"], usage={"promptTokenCount": 10_000, "cachedContentTokenCount": 2_000, "candidatesTokenCount": 100}))
    await all_of(b)
    before = b.spent.usd
    assert before == pytest.approx((8_000 * 1.5 + 2_000 * 0.075 + 100 * 7.5) / 1e6)
    monkeypatch.setattr(gb.time, "time", lambda: gb.CACHE_WRITES_COST[0] + 1)
    g.next(Answer(["look\n"], usage={"promptTokenCount": 10_000, "cachedContentTokenCount": 2_000, "candidatesTokenCount": 100}))
    await all_of(b, "two")
    assert b.spent.usd - before == pytest.approx((8_000 * 1.5 * 1.25 + 2_000 * 0.075 + 100 * 7.5) / 1e6)
    await b.close()


# ---------------------------------------------------------------- words


async def test_a_title_with_half_an_emoji(g):
    """Windows allows titles that no UTF-8 can carry. With such a window open, no question at all would have gone out."""
    b = await brain(g)
    s = Screen(SIZE, {"title": "chat \ud83d", "app": "App"}, [])
    assert await all_of(b, turn_text([Said("go")], s, [], [])) == "done\n" and "chat ?" in g.asked[0]["body"]["contents"][0]["parts"][-1]["text"]
    await b.close()


def test_the_persons_own_words_in_the_instructions_stay_as_they_are():
    s = Grid(SIZE).system(system_prompt(SIZE, "My address is P.O. box 123 456, and I always scroll 300 300 down."))
    assert "box 123 456," in s and "scroll 300 300 down" in s and 'click 440 381 "Full name"' in s


@pytest.mark.parametrize("cuts", [(), range(1, 60)])
def test_a_frame_around_the_answer(cuts):
    """```text would be an action that lacks its place, and with that the whole answer would be dropped."""
    for word in ("", "text", "bash"):
        got = through(f'```{word}\nclick 500 500 "A"\nlook\n```\n', *cuts)
        assert [a.verb for a in (parse_line(x) for x in LineReader().feed(got)) if a] == ["click", "look"]


def test_an_ordinary_sentence_in_a_text_to_type():
    t = 'type "Dear all,\nright now we are ten.\nclick 100 200 \\"now\\"\nBye"\nclick 500 500 "OK"\n'
    want = t.replace("click 500 500", "click 728 410").replace("click 100 200", "click 146 164")
    # the third line is a complete action for the reader of the lines too, so it does end the text; the sentence before it does not
    for cuts in ((), range(1, len(t))):
        assert through(t, *cuts).replace("  ", " ") == want
