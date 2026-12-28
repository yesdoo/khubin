"""The conversation through the API, against a stand-in on this computer that speaks the same stream and keeps the same rules."""
import asyncio
import inspect
import json
import os
import socket
import sys
import time
from contextlib import aclosing
from datetime import date
from types import SimpleNamespace

import pytest

from khubin import host
from khubin.core.ways import claude as brain_api
from khubin.core.ways import keys, net, purse
from khubin.core.ways.claude import PRICES, Account, ApiBrain, ApiError, ApiProfile, Line, check_key, cost, explain, words
from khubin.core.ways.purse import Purse
from tests.pace import SLOW
from tests.ways.fake_claude import GOOD_KEY, PICTURE, Answer, FakeClaude, bad, model
from khubin.core.brain import Brain, BrainError, Usage, load
from khubin.core.mind import Mind

SYSTEM = "You are Khubin. " + "Write action lines and nothing else. " * 200        # as long as the real one: some 3,000 tokens
JPEG = b"\xff\xd8\xff\xe0" + b"picture" * 40


@pytest.fixture
async def claude():
    async with FakeClaude() as c:
        yield c


@pytest.fixture
async def line(claude):
    line = Line(GOOD_KEY, base=claude.url)
    yield line
    await line.close()


async def read(brain, text="REQUEST: go", pictures=(JPEG,)):
    return "".join([p async for p in brain.ask(text, pictures)])


async def until(what, seconds=2.0):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "waited too long"
        await asyncio.sleep(0.002)


# ---------------------------------------------------------------- the conversation


async def test_the_answer_comes_in_pieces_and_the_conversation_grows(claude, line):
    claude.script = [Answer('click 640 312 "ชื่อ"\nlook\n', pieces=5), Answer('done "เรียบร้อยครับ"\n')]
    b = ApiBrain(SYSTEM, line=line)
    await b.start()
    pieces = [p async for p in b.ask("REQUEST: เปิดเมล", [JPEG])]
    assert "".join(pieces) == 'click 640 312 "ชื่อ"\nlook\n' and len(pieces) > 4
    assert await read(b, "RESULT: all 2 lines were carried out.") == 'done "เรียบร้อยครับ"\n'
    first, second = claude.asked
    assert first.headers["authorization"] == f"Bearer {GOOD_KEY}" and first.headers["accept-encoding"] == "identity"
    assert first.body["model"] == "claude-opus-5-6" and first.body["output_config"] == {"effort": "low"} and first.body["stream"] is True
    assert [m["role"] for m in second.body["messages"]] == ["user", "assistant", "user"]
    assert second.body["messages"][:1] == first.body["messages"]                    # nothing that was sent is ever changed
    assert second.body["messages"][1]["content"] == [{"type": "text", "text": 'click 640 312 "ชื่อ"\nlook\n'}]
    assert b.usage.pictures == 2 and b.usage.tokens == second.read + second.written + second.usage["input_tokens"]
    await b.close()


async def test_letters_that_are_cut_in_the_middle(claude, line):
    """A Thai letter is three bytes long, and the network cuts where it likes."""
    text = 'type "ขอเลื่อนนัดเป็นบ่ายสามค่ะ 🙂"\nkey enter "ส่งข้อความ"\n'
    claude.script = [Answer(text, pieces=3, chop=1), Answer(text, pieces=1, chop=7)]
    b = ApiBrain(SYSTEM, line=line)
    assert await read(b) == text
    assert await read(b) == text
    await b.close()


async def test_what_is_read_from_the_cache(claude, line):
    """Every question reads all that stood in the one before it and pays the full price only for what is new."""
    claude.script = [Answer("look\n", thought="hm") for _ in range(12)]
    b = ApiBrain(SYSTEM, line=line)
    for _ in range(12):
        await read(b, "SCREEN: nothing special. " * 6)
    first, *later = claude.asked
    assert first.read == 0 and first.usage["cache_creation"]["ephemeral_1h_input_tokens"] > 2900
    for before, q in zip(claude.asked, later):
        whole = before.read + before.written
        assert q.read == whole and q.usage["input_tokens"] == 0
        assert PICTURE < q.written < PICTURE + 200 and q.usage["cache_creation"]["ephemeral_1h_input_tokens"] == 0
    await b.close()


async def test_a_conversation_that_claude_has_forgotten_is_over(claude, line, monkeypatch):
    """To go on with it would mean to pay for all of its pictures again."""
    m = mind_of(line)
    await m.start()
    await through(m)
    await through(m)
    clock = time.time
    monkeypatch.setattr(brain_api.time, "time", lambda: clock() + 295)
    claude.minutes = 6
    await through(m)
    assert [q.last_text for q in claude.asked] == ["full", "short", "full"] and [len(q.body["messages"]) for q in claude.asked] == [1, 3, 1]
    assert claude.asked[2].read == claude.asked[0].usage["cache_creation"]["ephemeral_1h_input_tokens"] > 2900
    await m.close()


async def test_two_conversations_share_the_standing_instructions(claude, line):
    a, b = ApiBrain(SYSTEM, line=line), ApiBrain(SYSTEM, line=line)
    await read(a)
    await read(b)
    assert claude.asked[1].read > 2900
    await a.close()
    await b.close()


async def test_thoughts_go_back_as_they_came(claude, line):
    """The stand-in refuses a thought whose past has been changed, as Opus 5.6 does."""
    claude.script = [Answer("look\n", thought="first"), Answer("click 1 2\nclick 3 4\nclick 5 6\n", thought="second", pause=0.02), Answer("look\n", thought="third"), Answer()]
    b = ApiBrain(SYSTEM, line=line)
    await read(b)
    async for _ in b.ask("go on", [JPEG]):
        await b.interrupt()                             # broken off after the thought was complete
    await read(b)
    await read(b)
    sent = claude.asked[-1].body["messages"]
    assert [len(m["content"]) for m in sent if m["role"] == "assistant"] == [2, 2, 2] and len(claude.asked) == 4
    await b.close()


# ---------------------------------------------------------------- stopping


async def test_an_answer_that_is_interrupted_ends_at_once(claude, line):
    claude.script = [Answer("click 1 2\n" * 200, pieces=10, pause=0.005), Answer("click 9 9\n")]
    b, got = ApiBrain(SYSTEM, line=line), []

    async def go():
        async for p in b.ask("REQUEST: a", [JPEG]):
            got.append(p)

    t = asyncio.create_task(go())
    await until(lambda: len(got) == 3)
    began = time.monotonic()
    await b.interrupt()
    await t                                             # without an error
    assert time.monotonic() - began < 0.05 * SLOW
    await until(lambda: claude.asked[0].hung_up_at)
    assert claude.asked[0].hung_up_at - began < 0.05 and claude.asked[0].words_sent < 12
    assert await read(b, "NO: b") == "click 9 9\n"
    sent = claude.asked[1].body["messages"]
    assert sent[1] == {"role": "assistant", "content": [{"type": "text", "text": "".join(got)}]}       # what was read, and no more
    assert claude.asked[1].read == claude.asked[0].read + claude.asked[0].written     # and the cache has not suffered
    await b.close()


async def test_a_reader_who_leaves_with_the_last_line_does_not_cut_the_line(claude, line):
    """The app stops reading at "look" or "done", a moment before Claude says that this was all."""
    claude.script = [Answer("click 1 2\nlook\n", pieces=5) for _ in range(3)] + [Answer("look\nclick 3 4\nclick 5 6\n" * 50, pieces=5, pause=0.005)]
    told, b = [], None
    b = ApiBrain(SYSTEM, line=line, on_usage=lambda u: told.append(u.last_usd))
    for n in range(4):
        got = ""
        async with aclosing(b.ask("go on", [JPEG])) as answer:
            async for p in answer:
                got += p
                if got.endswith("look\n"):
                    break
        await until(lambda: len(told) == n + 1)
        await asyncio.sleep(0.01)
    a, _, c, d = claude.asked
    assert len({q.port for q in claude.asked}) == 1 and told[0] == pytest.approx(cost("claude-opus-5-6", a.usage | {"output_tokens": 9}))
    assert not c.hung_up_at and d.hung_up_at and d.words_sent < 6                   # this one went on, and nobody listened
    await b.close()


async def test_when_the_reader_goes_away_the_answer_ends_too(claude, line):
    claude.script = [Answer("a\n" * 500, pause=0.01)]
    b = ApiBrain(SYSTEM, line=line)
    t = asyncio.create_task(read(b))
    await until(lambda: claude.asked and claude.asked[0].words_sent > 2)
    t.cancel()
    await until(lambda: claude.asked[0].hung_up_at)
    assert await read(b) == "done\n"
    await b.close()


async def test_interrupted_before_the_first_word_the_question_counts_as_not_asked(claude, line):
    claude.script = [Answer("late\n", first=5)]
    b = ApiBrain(SYSTEM, line=line)
    t = asyncio.create_task(read(b))
    await until(lambda: claude.asked)
    await b.interrupt()
    assert await t == "" and b.usage.pictures == 0
    await until(lambda: claude.asked[0].hung_up_at)
    await read(b)
    assert len(claude.asked[-1].body["messages"]) == 1
    await b.close()


async def test_a_new_question_overtakes_the_old_answer(claude, line):
    claude.script = [Answer("a\n" * 500, pause=0.01), Answer("b\n")]
    b = ApiBrain(SYSTEM, line=line)
    old = asyncio.create_task(read(b))
    await until(lambda: claude.asked and claude.asked[0].words_sent > 2)
    assert await read(b, "NO: this") == "b\n"
    assert (await old).startswith("a\na")
    await b.close()


async def test_after_a_stop_a_connection_is_open_again(claude, line):
    claude.script = [Answer("a\n" * 500, pause=0.01)]
    b = ApiBrain(SYSTEM, line=line)
    async for _ in b.ask("x", [JPEG]):
        break                                           # as when a turn is cancelled
    await until(lambda: claude.gets)
    await until(lambda: line.warm)
    ports = {q.port for q in claude.asked}
    await read(b)
    await read(b)
    assert claude.asked[1].port not in ports and claude.asked[2].port == claude.asked[1].port
    await b.close()


# ---------------------------------------------------------------- the line


async def test_the_connection_is_there_before_the_question_and_stays(claude, line):
    b = ApiBrain(SYSTEM, line=line)
    await b.start()
    await until(lambda: line.warm)
    assert claude.gets == ["/v1/models/claude-opus-5-6"] and not claude.asked          # that has cost nothing
    for _ in range(3):
        await read(b)
        await asyncio.sleep(0.01)
    assert len({q.port for q in claude.asked}) == 1
    await b.close()


async def test_a_connection_that_the_other_side_has_given_up(line, claude):
    """It closes idle connections without a word, and that may cross with our question."""
    b = ApiBrain(SYSTEM, line=line)
    await read(b)
    await asyncio.sleep(0.02)

    async def broken(*a, _real=line._http.request, _n=[0], **k):
        _n[0] += 1
        if _n[0] < 3:
            raise brain_api.aiohttp.ServerDisconnectedError()
        return await _real(*a, **k)

    line._http.request, began = broken, time.monotonic()
    assert await read(b) == "done\n" and time.monotonic() - began < 0.2 * SLOW        # without the pause that a real problem gets
    await b.close()


async def test_without_a_network_the_person_hears_of_it_soon(monkeypatch):
    with socket.socket() as s:                          # an address where nobody listens
        s.bind(("127.0.0.1", 0))
        line = Line(GOOD_KEY, base=f"http://127.0.0.1:{s.getsockname()[1]}")
    monkeypatch.setattr(brain_api, "PAUSES", (0.05, 0.05, 0.05))
    b, began = ApiBrain(SYSTEM, line=line), time.monotonic()
    with pytest.raises(BrainError) as e:
        await read(b)
    assert (e.value.code, e.value.reason) == ("network", "offline") and time.monotonic() - began < (12 if sys.platform == "win32" else 2)       # Windows itself tries for 2 s
    other, began = ApiBrain(SYSTEM, line=line), time.monotonic()
    with pytest.raises(BrainError):
        await read(other)                               # Mind asks the spare now: it need not find out for itself
    assert time.monotonic() - began < 0.05 * SLOW
    await line.close()


async def test_a_name_that_nobody_knows(monkeypatch):
    monkeypatch.setattr(brain_api, "PAUSES", (0.01, 0.01, 0.01))
    line = Line(GOOD_KEY, base="http://nobody.invalid")
    with pytest.raises(BrainError) as e:
        await read(ApiBrain(SYSTEM, line=line))
    assert (e.value.code, e.value.reason) == ("network", "offline")
    await line.close()


@pytest.mark.parametrize("no_gzip", [False, True])
async def test_a_long_question_is_packed_where_that_is_understood(claude, line, no_gzip):
    claude.no_gzip, big = no_gzip, JPEG + bytes(range(256)) * 200
    b = ApiBrain(SYSTEM, line=line)
    await read(b, pictures=[])                          # too short to be worth it
    for _ in range(2):
        assert await read(b, pictures=[big]) == "done\n"
    assert ["content-encoding" in q.headers for q in claude.asked] == [False, not no_gzip, not no_gzip]
    assert line.packs is not no_gzip and claude.refused_packs == no_gzip           # it is tried once, and then never again
    assert len(claude.asked[-1].body["messages"]) == 5
    await b.close()


async def test_a_refusal_that_has_nothing_to_do_with_the_packing(claude, line):
    claude.script, big = [bad(NO_MONEY)] * 2, JPEG + bytes(range(256)) * 200
    b = ApiBrain(SYSTEM, line=line)
    with pytest.raises(BrainError) as e:
        await read(b, pictures=[big])
    assert e.value.reason == "credit" and len(claude.asked) == 2 and line.packs is None
    assert await read(b, pictures=[big]) == "done\n" and line.packs
    claude.script = [bad(NO_MONEY)]                     # known to work: one question is enough now
    with pytest.raises(BrainError):
        await read(b, pictures=[big])
    assert len(claude.asked) == 4
    await b.close()


async def test_after_a_sleep_nobody_relies_on_the_old_connections(claude, line, monkeypatch):
    b, ahead = ApiBrain(SYSTEM, line=line), [0.0]
    monkeypatch.setattr(brain_api, "time", SimpleNamespace(monotonic=time.monotonic, time=lambda: time.time() + ahead[0]))
    await read(b)
    await read(b)
    claude.dead = {q.port for q in claude.asked}
    assert len(claude.dead) == 1 and line.warm
    ahead[0] = 3600                                     # the lid was closed for an hour; the other clock has stood still
    assert not line.warm and await asyncio.wait_for(read(b), 1) == "done\n"
    assert claude.asked[-1].port not in claude.dead and line.warm
    await b.close()


async def test_after_a_change_of_the_network_the_spare_takes_a_new_connection(claude, line, monkeypatch):
    monkeypatch.setattr(brain_api, "DOUBT", 0.03)
    a, b = ApiBrain(SYSTEM, line=line), ApiBrain(SYSTEM, line=line)
    claude.script = [Answer(first=0.02), Answer(first=0.02)]
    await asyncio.gather(read(a), read(b))              # two connections are open now
    claude.dead = {q.port for q in claude.asked}
    assert len(claude.dead) == 2
    m = mind_of(line, second_ask=0.05)
    await m.start()
    assert await asyncio.wait_for(through(m), 1) == "done\n" and m.switches == 1
    assert await asyncio.wait_for(through(m), 1) == "done\n" and not {q.port for q in claude.asked[2:]} & claude.dead
    assert len(claude.asked) == 4                       # and the first question was not cut off and asked again for that
    await m.close()


async def test_a_proxy_that_wants_a_password(monkeypatch):
    async def proxy(r, w):
        await r.readuntil(b"\r\n\r\n")
        w.write(b"HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n")
        await w.drain()
        w.close()

    async with await asyncio.start_server(proxy, "127.0.0.1", 0) as server:
        monkeypatch.setattr(brain_api, "way_out", lambda host: f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}")
        line = Line(GOOD_KEY, base="https://claude.invalid")
        with pytest.raises(BrainError) as e:
            await read(ApiBrain(SYSTEM, line=line))
        assert (e.value.code, e.value.reason) == ("network", "blocked") and GOOD_KEY not in str(e.value)
        await line.close()


@pytest.mark.parametrize("found,way", [({}, None), ({"https": "proxy.example:8080"}, "http://proxy.example:8080"), ({"https": "http://p:1"}, "http://p:1"),
                                       ({"https": "socks4://p:1"}, None), ({"http": "http://p:1"}, None)])
def test_the_way_out(monkeypatch, found, way):
    monkeypatch.setattr(net, "getproxies", lambda: found)
    monkeypatch.setattr(net, "proxy_bypass", lambda host: False)
    assert net.way_out("https://api.anthropic.com") == way


async def test_instructions_in_the_cache_before_the_first_question(claude, line):
    b, spare = ApiBrain(SYSTEM, line=line), ApiBrain(SYSTEM, line=line)
    await asyncio.gather(b.warm(), spare.warm())
    await b.warm()
    assert len(claude.asked) == 1 and claude.asked[0].body["max_tokens"] == 0 and "stream" not in claude.asked[0].body
    assert b.usage.last_usd + spare.usage.last_usd == pytest.approx(cost("claude-opus-5-6", claude.asked[0].usage))
    await read(b)
    assert claude.asked[1].read == claude.asked[0].written > 2900
    await b.close()


# ---------------------------------------------------------------- what can go wrong


ON_JAN_1 = 1798761600                                   # 2027-01-01 00:00 UTC
SPENT = "You have reached your API usage limits: your organization has crossed its monthly API usage threshold, set based on your organization's API tier. You will regain access on 2027-01-01 at 00:00 UTC."
MINE = "You have reached your specified API usage limits. You will regain access on 2027-01-01 at 00:00 UTC."
NO_MONEY = "Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing to upgrade or purchase credits."
SEVERAL = "This API key is not scoped to a workspace, so this request must include the anthropic-workspace-id header with the ID of the workspace to use. Add the header, or use an API key that is scoped to a workspace."


@pytest.mark.parametrize("answer,code,reason,tries,resets_at", [
    (bad("API key is invalid.", "authentication_error", 401), "bad_key", "key", 1, None),
    (bad("Your API key does not have permission to use the specified resource.", "permission_error", 403), "bad_key", "not_allowed", 1, None),
    (bad(SEVERAL), "bad_key", "workspace", 1, None),
    (bad("This organization is on hold.", code="organization_on_hold"), "bad_key", "on_hold", 1, None),
    (bad("This organization has been disabled."), "bad_key", "on_hold", 1, None),
    (bad("Request not allowed", "forbidden", 403), "network", "blocked", 1, None),
    (Answer(status=403, error="<html><head><title>Access denied</title></head><body>Your IT department</body></html>"), "network", "blocked", 1, None),
    (Answer(status=302, error="<a href='https://login.example'>sign in</a>", headers={"location": "https://login.example"}), "network", "blocked", 1, None),
    (bad(NO_MONEY), "limit", "credit", 1, None),
    (bad(NO_MONEY, "billing_error", 402), "limit", "credit", 1, None),
    (bad(SPENT, "rate_limit_error", 429, "enforced_spend_limit_reached"), "limit", "spend_cap", 1, ON_JAN_1),
    (bad(MINE), "limit", "own_limit", 1, ON_JAN_1),
    (bad("This request would exceed your organization's rate limit", "rate_limit_error", 429, retry_after="37"), "limit", "rate", 1, "in 37 s"),
    (bad("slow down", "rate_limit_error", 429, "ramp_limit_exceeded", retry_after="0.01"), "limit", "rate", 4, "in 0 s"),
    (bad("Overloaded", "overloaded_error", 529), "overloaded", "", 4, None),
    (bad("Internal server error", "api_error", 500), "overloaded", "", 4, None),
    (bad("Internal server error", "api_error", 500, x_should_retry="false"), "overloaded", "", 1, None),
    (Answer(status=502, error="<html><head><title>502 Bad Gateway</title></head><body>cloudflare</body></html>"), "overloaded", "", 4, None),
    (bad("prompt is too long: 1000501 tokens > 1000000 maximum"), "too_long", "", 1, None),
    (bad("Request exceeds the maximum size", "request_too_large", 413), "too_long", "", 1, None),
    (bad("In order to access this model, your organization or workspace must have data retention enabled."), "unknown", "retention", 1, None),
    (bad("messages: something is odd"), "unknown", "", 1, None),
])
async def test_what_an_error_means(claude, line, monkeypatch, answer, code, reason, tries, resets_at):
    monkeypatch.setattr(brain_api, "PAUSES", (0.01, 0.01, 0.01))
    claude.script = [answer] * 9
    b = ApiBrain(SYSTEM, line=line)
    with pytest.raises(BrainError) as e:
        await read(b)
    assert (e.value.code, e.value.reason, len(claude.asked)) == (code, reason, tries)
    want = time.time() + float(resets_at.split()[1]) if isinstance(resets_at, str) else resets_at
    assert e.value.resets_at == (pytest.approx(want, abs=2) if want else None)
    assert GOOD_KEY not in str(e.value) and b.usage.usd == 0        # failed questions are not charged
    claude.script = []
    assert await read(b) == "done\n" and len(claude.asked[-1].body["messages"]) == 1
    await b.close()


async def test_a_short_pause_that_claude_asks_for_holds_for_everybody(claude, line):
    claude.script = [bad("slow down", "rate_limit_error", 429, retry_after="0.3")]
    a, b, began = ApiBrain(SYSTEM, line=line), ApiBrain(SYSTEM, line=line), time.monotonic()
    first = asyncio.create_task(read(a))
    await until(lambda: claude.asked)
    await asyncio.sleep(0.05)
    assert await read(b) == "done\n" == await first
    assert all(q.at - began >= 0.29 for q in claude.asked[1:])
    await a.close()
    await b.close()


async def test_busy_for_a_moment(claude, line, monkeypatch):
    monkeypatch.setattr(brain_api, "PAUSES", (0.01, 0.01, 0.01))
    claude.script = [bad("Overloaded", "overloaded_error", 529)] * 2 + [Answer("look\n")]
    b = ApiBrain(SYSTEM, line=line)
    assert await read(b) == "look\n" and len(claude.asked) == 3
    await b.close()


async def test_stopped_while_waiting_for_another_try(claude, line):
    claude.script = [bad("Overloaded", "overloaded_error", 529)] * 9
    b = ApiBrain(SYSTEM, line=line)
    t = asyncio.create_task(read(b))
    await until(lambda: claude.asked)
    await asyncio.sleep(0.05)
    await b.interrupt()
    assert await t == "" and b.usage.usd == 0           # Claude has not done anything
    await asyncio.sleep(0.5)
    assert len(claude.asked) == 1
    await b.close()


OVERLOADED = bad("Overloaded", "overloaded_error", 529).error


@pytest.mark.parametrize("trouble", [dict(error=OVERLOADED, after=0), dict(drop=0), dict(drop=-1, thought="hm")])
async def test_broken_before_the_first_word_is_asked_again(claude, line, monkeypatch, trouble):
    monkeypatch.setattr(brain_api, "PAUSES", (0.01, 0.01, 0.01))
    claude.script = [Answer("never\n", **trouble), Answer("look\n", thought="again")]
    b = ApiBrain(SYSTEM, line=line)
    assert await read(b) == "look\n"
    await b.close()


@pytest.mark.parametrize("text,charged", [("", False), ("click 1 2\n", True)])
async def test_what_claude_refuses_does_not_stay_in_the_conversation(claude, line, text, charged):
    claude.script = [Answer("look\n"), Answer(text, stop="refusal", details={"type": "refusal", "category": "cyber", "explanation": "no"}), Answer()]
    b = ApiBrain(SYSTEM, line=line)
    await read(b)
    before = b.usage.usd
    with pytest.raises(BrainError) as e:
        await read(b, "REQUEST: something bad")
    assert (e.value.code, e.value.reason) == ("refused", "cyber") and (b.usage.usd > before) == charged
    await read(b, "REQUEST: something else")
    assert len(claude.asked[-1].body["messages"]) == 3 and "bad" not in str(claude.asked[-1].body["messages"])
    await b.close()


async def test_a_model_that_has_been_retired(claude, line):
    """This program may be older than the end of its model."""
    claude.models = [model("claude-opus-7", "opus", "2028-02-01T00:00:00Z"), model("claude-opus-6-5", "opus", "2027-09-01T00:00:00Z"),
                     model("claude-opus-9", "opus", "2029-02-01T00:00:00Z", lifecycle="retired"), model("claude-haiku-7", "haiku", "2028-03-01T00:00:00Z")]
    b = ApiBrain(SYSTEM, line=line)
    assert await read(b) == "done\n" and claude.asked[-1].body["model"] == "claude-opus-7"
    assert not b.usage.priced and b.usage.usd > 0       # a guess, so that a budget still stops something
    n = len(claude.asked)
    await read(ApiBrain(SYSTEM, line=line))                  # the next conversation knows it already
    assert len(claude.asked) == n + 1
    await b.close()


# ---------------------------------------------------------------- money


def test_what_an_answer_costs():
    used = {"input_tokens": 100, "cache_read_input_tokens": 3000, "cache_creation_input_tokens": 1700, "output_tokens": 80,
            "cache_creation": {"ephemeral_1h_input_tokens": 0, "ephemeral_5m_input_tokens": 1700}}
    assert cost("claude-opus-5-6", used) == pytest.approx((100 * 4 + 3000 * .2 + 1700 * 5 + 80 * 20) / 1e6)
    assert cost("claude-opus-5-6", used | {"cache_creation": {"ephemeral_1h_input_tokens": 1000}}) == pytest.approx((100 * 4 + 3000 * .2 + 1000 * 8 + 700 * 5 + 80 * 20) / 1e6)
    assert cost("claude-haiku-5-5", used) == pytest.approx((100 * .1 + 3000 * .01 + 1700 * .125 + 80 * .5) / 1e6)
    long = used | {"cache_read_input_tokens": 99_000}
    assert cost("claude-haiku-5-5", long) == pytest.approx(5 * (100 * .1 + 99_000 * .01 + 1700 * .125 + 80 * .5) / 1e6)
    assert cost("claude-opus-9", used) is None
    assert set(PRICES) >= {p.model for p in brain_api.PROFILES.values()}


async def test_an_answer_that_we_have_hung_up_on_is_charged_too(claude, line):
    told = []
    claude.script = [Answer("click 1 2\n" * 300, pieces=10, pause=0.005), Answer("x", first=5)]
    b = ApiBrain(SYSTEM, line=line, on_usage=lambda u: told.append(u.last_usd))
    n = 0
    async for _ in b.ask("REQUEST: a", [JPEG]):
        n += 1
        if n == 20:
            await b.interrupt()
    await until(lambda: told)
    q = claude.asked[0]
    assert told[0] == pytest.approx(cost("claude-opus-5-6", q.usage | {"output_tokens": 80}), rel=0.02)
    t = asyncio.create_task(read(b))                    # this one gets no beginning at all
    await until(lambda: len(claude.asked) == 2)
    await b.interrupt()
    await t
    assert told[1] > PICTURE * 5 / 1e6
    await b.close()


def test_the_purse(tmp_path, monkeypatch):
    day = [date(2026, 12, 30)]

    class Date(date):
        @classmethod
        def today(cls):
            return day[0]

    monkeypatch.setattr(purse, "date", Date)
    p = Purse(tmp_path / "spent.json", budget=1.0)
    p.add(0.4)
    day[0] = date(2026, 12, 31)
    p.add(0.5)
    assert (p.today, round(p.month, 6), p.empty) == (0.5, 0.9, False)
    p = Purse(tmp_path / "spent.json", budget=1.0)
    p.add(0.1)
    assert (p.today, round(p.month, 6), p.empty) == (0.6, 1.0, True)
    day[0] = date(2027, 1, 1)
    assert (p.today, p.month, p.empty) == (0, 0, False)
    (tmp_path / "spent.json").write_text("{broken")
    assert Purse(tmp_path / "spent.json").month == 0


def test_what_cannot_be_written_down_leaves_nothing_behind(tmp_path, monkeypatch):
    """Windows does not put a new file in the place of one that somebody just reads. The sum counts all the same, and is written with the next sentence."""
    p, replace = Purse(tmp_path / "spent.json"), os.replace

    def refused(*_):
        raise PermissionError(13, "Access is denied")
    monkeypatch.setattr(os, "replace", refused)
    for _ in range(3):
        p.add(0.1)
    assert not list(tmp_path.iterdir())
    monkeypatch.setattr(os, "replace", replace)
    p.add(0.1)
    assert [f.name for f in tmp_path.iterdir()] == ["spent.json"] and round(Purse(tmp_path / "spent.json").month, 6) == 0.4


def test_a_budget_that_is_taken_back_warns_no_more():
    p, u = Purse(budget=1.0), Usage()
    p.add(0.9)
    p.show(u)
    assert u.warning and u.limit == "budget"
    p.budget = 0
    p.show(u)
    assert not u.warning and not u.limit and u.used is None


async def test_a_budget_that_is_used_up_stops_before_the_question(claude, line):
    own = Purse(budget=0.02)
    b = ApiBrain(SYSTEM, line=line, purse=own)
    await read(b)                                       # the first question of the hour writes the instructions down: 3.5 cents
    assert b.usage.warning and b.usage.limit == "budget" and b.usage.used > 1 and b.usage.month == own.month > 0.02
    with pytest.raises(BrainError) as e:
        await read(b)
    assert (e.value.code, e.value.reason) == ("limit", "budget") and len(claude.asked) == 1 and e.value.fix
    await b.close()


# ---------------------------------------------------------------- the key


async def test_a_good_key(claude, line):
    k = await check_key(line)
    assert k.ok and k.pictures_a_minute == 1000 and len(claude.asked) == 1
    q = claude.asked[0]
    assert q.body["model"] == "claude-haiku-5-5" and cost(q.body["model"], q.usage | {"output_tokens": 1}) < 0.00001


@pytest.mark.parametrize("key,script,reason", [
    ("sk-ant-api03-wrong", [], "key"), (GOOD_KEY, [bad(NO_MONEY)], "credit"), (GOOD_KEY, [bad(SEVERAL)], "workspace")])
async def test_a_key_that_is_no_good(claude, key, script, reason):
    claude.script, line = script, Line(key, base=claude.url)
    k = await check_key(line)
    assert not k.ok and k.error.reason == reason
    await line.close()


async def test_a_good_key_while_claude_is_busy(claude, line):
    claude.script = [bad("Overloaded", "overloaded_error", 529)]
    assert (await check_key(line)).ok


# ---------------------------------------------------------------- together with Mind


def mind_of(line, **k):
    return Mind(lambda: ApiBrain(SYSTEM, line=line), **k)


async def through(mind, short="short", full="full"):
    return "".join([p async for p in mind.ask(lambda: short, lambda: full, [JPEG])])


async def test_a_long_request_goes_on_in_a_fresh_conversation(claude, line):
    m = mind_of(line)
    await m.start()
    for _ in range(17):
        await through(m)
    assert [q.last_text for q in claude.asked] == ["full"] + ["short"] * 14 + ["full", "short"]
    assert [len(q.body["messages"]) for q in claude.asked[13:]] == [27, 29, 1, 3] and claude.asked[15].read > 2900
    await m.close()


async def test_the_spare_answers_when_the_first_hangs(claude, line):
    claude.script = [Answer(hang=True), Answer("rescued\n")]
    m = mind_of(line, second_ask=0.05)
    await m.start()
    assert await through(m) == "rescued\n" and m.switches == 1
    await until(lambda: claude.asked[0].hung_up_at)     # nobody waits for the first any more
    assert await through(m) == "done\n" and claude.asked[-1].last_text == "short"
    await m.close()


async def test_a_problem_that_a_second_try_cannot_fix_reaches_the_person_at_once(claude, line):
    claude.script = [bad(NO_MONEY)] * 3
    m = mind_of(line)
    await m.start()
    with pytest.raises(BrainError) as e:
        await through(m)
    assert e.value.reason == "credit" and len(claude.asked) == 1
    await m.close()


async def test_nothing_is_left_running(claude, line):
    before = asyncio.all_tasks()
    claude.script = [Answer("a\n" * 100, pause=0.01), Answer(hang=True)]
    m = mind_of(line, second_ask=0.05)
    await m.start()
    t = asyncio.create_task(through(m))
    await until(lambda: claude.asked and claude.asked[0].words_sent > 1)
    await m.close()
    await asyncio.wait([t], timeout=1)
    await asyncio.sleep(0.1)
    left = [x for x in asyncio.all_tasks() - before if not x.done() and x.get_name().startswith(("brain", "mind"))]
    assert not left


def test_messages_of_the_api_that_we_have_to_recognise_by_their_words():
    """No code comes with these three. When this test has to be changed, brain_api.explain has to be changed too."""
    assert explain(400, {}, bad(NO_MONEY).error).reason == "credit"
    assert explain(400, {}, bad(MINE).error).reason == "own_limit"
    assert explain(400, {}, bad(SEVERAL).error).reason == "workspace"


async def test_haiku_without_thinking(claude, line):
    b = ApiBrain(SYSTEM, model=ApiProfile("claude-haiku-5-5", "low", "haiku", thinking="disabled"), line=line)
    assert await read(b) == "done\n" and claude.asked[0].body["thinking"] == {"type": "disabled"}
    await b.close()


async def test_the_bar_opens_while_a_long_conversation_still_answers(claude, line):
    """Then Mind asks whether it is healthy, and would close it in the middle of its answer."""
    m = mind_of(line)
    await m.start()
    for _ in range(14):
        await through(m)
    claude.script = [Answer("click 1 2\n" * 30, pieces=5, pause=0.003)]
    t = asyncio.create_task(through(m))
    await until(lambda: len(claude.asked) == 15 and claude.asked[-1].words_sent > 3)
    await m.start()
    assert await t == "click 1 2\n" * 30
    await m.close()


async def test_half_a_line_of_a_broken_answer_is_not_carried_out(claude, line):
    claude.script = [Answer('click 1 2\nclick 910 640 "Save"\n', pieces=1, drop=19)]
    m = mind_of(line)
    await m.start()
    assert await through(m) == "click 1 2\nclick 910" and m.cut_short
    await through(m)
    assert not m.cut_short
    await m.close()


# ---------------------------------------------------------------- the end of an answer that is no end


@pytest.mark.parametrize("trouble", [dict(error=OVERLOADED, after=4), dict(drop=4), dict(stop="max_tokens")])
async def test_an_answer_that_ends_in_the_middle_of_a_line_is_an_error(claude, line, trouble):
    """A reader who knows nothing but the interface of brain.py must never take half a line for a whole one."""
    text = 'click 1 2\nclick 910 640 "Save"\n' if "stop" not in trouble else "click 1 2\nclick "
    claude.script = [Answer(text, pieces=4, **trouble)]
    b, got = ApiBrain(SYSTEM, line=line), []
    with pytest.raises(BrainError) as e:
        async for p in b.ask("REQUEST: go", [JPEG]):
            got.append(p)
    assert "".join(got) == "click 1 2\nclick " and len(claude.asked) == 1 and not e.value.final and b.usage.usd > 0 and b.healthy
    assert await read(b) == "done\n"
    assert claude.asked[1].body["messages"][1]["content"][0]["text"] == "click 1 2\nclick "     # what was yielded stays part of it
    await b.close()


async def test_an_answer_that_ends_after_a_whole_line_is_none(claude, line):
    claude.script = [Answer("click 1 2\nlook\n", pieces=5, drop=2)]
    b = ApiBrain(SYSTEM, line=line)
    assert await read(b) == "click 1 2\n" and len(claude.asked) == 1 and await read(b) == "done\n"
    await b.close()


async def test_cut_after_claude_has_said_that_this_was_all(claude, line):
    claude.script = [Answer('done "ok"', pieces=3, drop=4)]
    b = ApiBrain(SYSTEM, line=line)
    assert await read(b) == 'done "ok"' and len(claude.asked) == 1
    await b.close()


@pytest.mark.parametrize("size", [1, 2, 3, 7, 64])
async def test_thai_in_chunks_of_any_size(claude, line, size):
    text = 'type "สวัสดีครับ ที่นี่ร้านน้ำปั่น 🥤 ก็ยังเปิดอยู่"\ndone "เรียบร้อย"\n'
    claude.script = [Answer(text, pieces=1, chop=size, thought="hm")]
    b, got = ApiBrain(SYSTEM, line=line), []
    async for p in b.ask("คำขอ", [JPEG]):
        got.append(p)
    assert "".join(got) == text and "\ufffd" not in "".join(got)
    await b.close()


@pytest.mark.parametrize("pause", [0, 0.03])
async def test_nothing_is_read_after_a_stop(claude, line, pause):
    """A slow reader, and more words waiting for it: what it still got after the stop would be missing in the conversation."""
    claude.script = [Answer("wait 1\n" * 40, pieces=7, pause=pause)]
    b, got = ApiBrain(SYSTEM, line=line), []
    async for p in b.ask("REQUEST: a", [JPEG]):
        got.append(p)
        if len(got) == 2:
            await asyncio.sleep(0.1)                    # much more, or all of it, is there by now
            await b.interrupt()
    assert got == ["wait 1\n"] * 2
    await read(b)
    assert claude.asked[1].body["messages"][1]["content"][0]["text"] == "wait 1\n" * 2
    await b.close()


async def test_stopped_before_anything_has_left_this_computer(claude, line):
    b = ApiBrain(SYSTEM, line=line)
    await b.start()
    t = asyncio.create_task(read(b))
    await asyncio.sleep(0)
    await b.interrupt()
    assert await asyncio.wait_for(t, 0.2) == "" and b.usage.pictures == 0 and b.healthy
    assert await read(b) == "done\n"
    await b.close()


async def test_two_questions_at_once_in_two_conversations(claude, line):
    claude.script = [Answer("a\n" * 60, pieces=2, pause=0.002, thought="x"), Answer("ข\n" * 60, pieces=2, pause=0.002, thought="y")]
    a, b = ApiBrain(SYSTEM, line=line), ApiBrain(SYSTEM, line=line)
    one = asyncio.create_task(read(a, "one"))
    await until(lambda: claude.asked)
    assert await asyncio.gather(one, read(b, "two")) == ["a\n" * 60, "ข\n" * 60]
    assert [q.last_text for q in claude.asked] == ["one", "two"] and claude.asked[0].port != claude.asked[1].port
    await asyncio.gather(read(a), read(b))              # and each goes on with its own thoughts
    await a.close()
    await b.close()


async def test_refused_in_the_middle_after_a_good_line(claude, line):
    """The person hears of it, nobody asks once more, and the next request does not suffer."""
    claude.script = [Answer("click 1 2\n", stop="refusal", details={"type": "refusal", "category": "bio", "explanation": None}), Answer("look\n")]
    m, got = mind_of(line), []
    await m.start()
    with pytest.raises(BrainError) as e:
        async for p in m.ask(lambda: "short", lambda: "full", [JPEG]):
            got.append(p)
    assert (e.value.code, e.value.final, "".join(got), len(claude.asked)) == ("refused", True, "click 1 2\n", 1)
    assert await through(m) == "look\n" and len(claude.asked[1].body["messages"]) == 1
    await m.close()


async def test_every_error_has_words_for_the_person():
    for code, reason in [("no_key", ""), ("limit", "rate"), ("limit", "credit"), ("limit", "budget"), ("limit", "own_limit"), ("limit", "spend_cap"), ("refused", "cyber"),
                         ("overloaded", ""), ("too_long", ""), ("unknown", ""), ("unknown", "model"), ("unknown", "retention"), ("unknown", "cut_off"),
                         *(("bad_key", r) for r in ("key", "not_allowed", "workspace", "on_hold")),
                         *(("network", r) for r in ("offline", "blocked", "certificate", "silent", "broken_off"))]:
        says, fix = words(ApiError(code, reason))
        assert len(says) == 2 and all(says) and isinstance(fix, (str, tuple))
        assert (reason in ("rate", "cyber", "")) or ApiError(code, reason).says or (code, reason) in {("network", "offline")}, (code, reason)
    assert not ApiError("too_long").final and ApiError("network", "blocked").final and not ApiError("network", "offline").final


# ---------------------------------------------------------------- what belongs to the person: the key and the money


@pytest.fixture
async def account(claude, home, monkeypatch):
    a = Account(claude.url)
    monkeypatch.setattr(brain_api, "ACCOUNT", a)
    yield a
    await a.close()


def test_it_is_the_brain_that_everybody_gets():
    assert [*ApiBrain.models] == ["standard", "careful", "light"] and set(ApiBrain.models.values()) <= set(PRICES)
    promised = {n for n, x in vars(Brain).items() if not n.startswith("_") and (callable(x) or isinstance(x, (classmethod, property)))} | set(Brain.__annotations__)
    b = ApiBrain(SYSTEM, "light")
    assert not [n for n in promised if not hasattr(b, n)] and not b.healthy
    assert list(inspect.signature(ApiBrain.__init__).parameters)[1:4] == list(inspect.signature(Brain.__init__).parameters)[1:]


async def test_without_a_key_it_does_not_even_begin(account, claude):
    b = ApiBrain(SYSTEM)
    with pytest.raises(BrainError) as e:
        await b.start()
    assert e.value.code == "no_key" and e.value.final and not b.healthy and not claude.gets
    await b.close()


async def test_a_key_from_the_clipboard_to_the_first_answer(account, claude, home):
    t = await account.take(f'  export ANTHROPIC_API_KEY="{GOOD_KEY}"\n')
    assert t.kept and not t.code and t.says[1] == "It works" and host.secret_get(brain_api.SECRET) == GOOD_KEY
    m = Mind(lambda: ApiBrain(SYSTEM))
    await m.start()
    assert await through(m) == "done\n" and claude.asked[-1].port == claude.asked[0].port       # the connection is open already
    assert account.purse.today > 0 and json.loads((host.state_dir() / "spent-claude.json").read_text())["today"] > 0
    line = account._line
    await m.close()
    await until(lambda: line._http is None)             # with the last conversation the connections go too
    await account.forget()
    with pytest.raises(BrainError):
        await ApiBrain(SYSTEM).start()


@pytest.mark.parametrize("pasted,code,kept", [("sk-ant-admin01-" + "a" * 60, "bad_key", False), ("sk-ant-oat01-" + "a" * 60, "bad_key", False), ("hello", "no_key", False),
                                              ("sk-ant-api03-Ab...xyz", "bad_key", False), ("sk-ant-api03-" + "w" * 60, "bad_key", False), (GOOD_KEY, "limit", True)])
async def test_a_key_that_is_not_right(account, claude, pasted, code, kept):
    host.secret_put(brain_api.SECRET, "the one before")
    claude.script = [bad(NO_MONEY)]
    t = await account.take(pasted)
    assert (t.kept, t.code) == (kept, code) and all(t.says) and host.secret_get(brain_api.SECRET) == (GOOD_KEY if kept else "the one before")


async def test_a_full_disk(account, claude, monkeypatch):
    def full(*_):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(host, "secret_put", full)
    t = await account.take(GOOD_KEY)
    b = ApiBrain(SYSTEM)
    assert t.kept and "saved" in t.says[1] and await read(b) == "done\n"
    await b.close()


async def test_another_key_while_an_answer_comes(account, claude):
    host.secret_put(brain_api.SECRET, GOOD_KEY)
    claude.script = [Answer("a\n" * 50, pause=0.005)]
    old = ApiBrain(SYSTEM)
    t = asyncio.create_task(read(old))
    await until(lambda: claude.asked and claude.asked[0].words_sent > 2)
    host.secret_put(brain_api.SECRET, "sk-ant-api03-" + "w" * 60)
    new = ApiBrain(SYSTEM)
    await new.start()
    assert new.line is not old.line and await t == "a\n" * 50
    with pytest.raises(BrainError) as e:
        await read(new)
    assert e.value.code == "bad_key" and e.value.final
    await old.close()
    await new.close()


async def test_a_key_that_has_run_out_is_noticed_at_the_start(account, claude):
    told = []
    await ApiBrain.watch(told.append, None)
    assert not told and not claude.gets                 # no key: start() says so
    host.secret_put(brain_api.SECRET, GOOD_KEY)
    await ApiBrain.watch(told.append, None)
    assert not told
    host.secret_put(brain_api.SECRET, "sk-ant-api03-" + "w" * 60)
    await ApiBrain.watch(told.append, None)
    assert [e.code for e in told] == ["bad_key"] and not claude.asked


@pytest.mark.parametrize("key,script,ok,has", [("", [], [False], "no Claude key yet"), (GOOD_KEY, [], [True], "works"), ("sk-ant-api03-" + "w" * 60, [], [False], "does not work"),
                                               (GOOD_KEY, [bad(NO_MONEY)], [False], "credit"),
                                               (GOOD_KEY, [Answer(headers={"anthropic-ratelimit-requests-limit": "10"})], [True, None], "works")])
async def test_what_the_doctor_says(account, claude, key, script, ok, has):
    claude.script = script
    if key:
        host.secret_put(brain_api.SECRET, key)
    lines = await asyncio.to_thread(ApiBrain.check)     # the doctor has no loop
    assert [c.ok for c in lines] == ok and has in lines[0].en and all(isinstance(x, str) for c in lines for thai in (True, False) for x in c.lines(thai))
    assert not key or key not in str(lines)


def test_a_key_for_a_desk_of_the_bench(home, monkeypatch):
    """The bench hands over the name of a file and writes that down, never the key."""
    host.secret_put(brain_api.SECRET, "the person's own")
    assert brain_api.on_a_desk() == {} and keys.read(brain_api.SECRET) == "the person's own"
    (home / "key").write_text(GOOD_KEY + "\n")
    monkeypatch.setenv("KHUBIN_KEY_FILE", str(home / "key"))
    assert keys.read(brain_api.SECRET) == "the person's own", "for which AI is it?"
    monkeypatch.setenv("KHUBIN_AI", "claude")
    assert load() is ApiBrain and keys.read(brain_api.SECRET) == GOOD_KEY
    assert brain_api.on_a_desk() == {"env": {"KHUBIN_AI": "claude", "KHUBIN_KEY_FILE": str(home / "key")}}
