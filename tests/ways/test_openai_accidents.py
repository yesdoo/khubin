"""Accidents that the first round of tests had not thought of: each of them once broke the way to OpenAI and its like."""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import replace

import pytest

from khubin.core.ways import openai_protocol as O
from khubin.core.ways.purse import Purse
from khubin.core.ways.openai_protocol import HOME, KNOWN, OPENAI, OpenAIBrain, ServiceError, explain, service_for
from tests.pace import SLOW
from tests.ways.fake_openai import Answer, StandIn, Trouble
from khubin.core.actions import LineReader, parse_line
from khubin.core.brain import BrainError
from khubin.core.mind import Mind

pytestmark = pytest.mark.asyncio
PIC = b"\xff\xd8picture"
BOTH = pytest.mark.parametrize("speaks", ["responses", "chat"])


@pytest.fixture(autouse=True)
def nothing_learned():
    O._learned.clear()
    O._read_at.clear()


def brain(server, speaks="responses", *, warm_up=False, key="sk-test", model="gpt-6.1-terra", **more) -> OpenAIBrain:
    service = replace(OPENAI, base=server.address, speaks=speaks, **more.pop("service", {}))
    return OpenAIBrain("You are Khubin.", model, key, service=service, warm_up=warm_up, **more)


async def collect(b, text="REQUEST (typed): go", pictures=(PIC,)) -> str:
    return "".join([p async for p in b.ask(text, pictures)])


async def raw_server(*replies):
    """Answers every POST with the next of these byte strings, exactly as they are, and then hangs up."""
    todo, seen = list(replies), []

    async def serve(r, w):
        try:
            while head := await r.readuntil(b"\r\n\r\n"):
                n = next((int(h.split(b":")[1]) for h in head.split(b"\r\n") if h.lower().startswith(b"content-length")), 0)
                body = await r.readexactly(n)
                if head.startswith(b"GET"):
                    w.write(b"HTTP/1.1 421 x\r\nContent-Length: 0\r\n\r\n")
                    continue
                seen.append(body)
                pieces = todo.pop(0) if todo else b""
                for p in pieces if isinstance(pieces, list) else [pieces]:
                    if isinstance(p, float):
                        await asyncio.sleep(p)
                    else:
                        w.write(p)
                        await w.drain()
                break
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            w.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    return server, f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1", seen


SSE = b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n"


def data(d) -> bytes:
    return b"data: " + (d if isinstance(d, bytes) else json.dumps(d).encode()) + b"\n\n"


def delta(text: str) -> bytes:
    return data({"type": "response.output_text.delta", "delta": text})


DONE = data({"type": "response.completed", "response": {"status": "completed", "usage": {"input_tokens": 10, "output_tokens": 2}}})


# ---------------------------------------------------------------- thinking that cannot be switched off


@pytest.mark.parametrize("says", [
    {"error": {"message": "Reasoning is mandatory for this endpoint and cannot be disabled.", "code": 400, "metadata": {"provider_name": None}}},       # OpenRouter, December 2026
    {"error": {"message": "Provider returned error", "code": 400, "metadata": {"provider_name": "OpenAI", "raw": json.dumps(
        {"error": {"message": "Unsupported value: 'none' is not supported with the 'gpt-6.2-sol' model.", "type": "invalid_request_error", "param": "reasoning.effort", "code": "unsupported_value"}})}}},
])
async def test_openrouter_and_a_model_that_must_think(says):
    async with StandIn(lambda body: Trouble(400, says) if body.get("reasoning", {}).get("effort") == "none" else "look\n", key="") as s:
        b = OpenAIBrain("s", "google/gemini-3.5-flash-lite", "k", service=replace(KNOWN["openrouter.ai"], base=s.address), warm_up=False)
        await b.start()
        assert await collect(b) == "look\n"
        assert s.asked[-1].body.get("reasoning", {}).get("effort") != "none"
        await b.close()


async def test_openrouter_has_nobody_who_does_not_collect():
    """Many a free model: whoever offers it learns from what it is sent. "There is no such model" would be wrong."""
    e = explain(404, json.dumps({"error": {"code": 404, "message": "No endpoints found matching your data policy (Free model training). Configure: https://openrouter.ai/settings/privacy"}}))
    assert e.about == "privacy", str(e)


async def test_openrouter_wants_to_set_aside_too_much():
    """It reckons with the longest possible answer. An ordinary one has 200 tokens, so little credit is no reason to give up."""
    def answers(body):
        few = 402, {"error": {"message": f"This request requires more credits, or fewer max_tokens. You requested up to {body['max_tokens']} tokens, but can only afford 1833.", "code": 402}}
        return Trouble(*few) if body["max_tokens"] > 1833 else "look\n"
    async with StandIn(answers, key="") as s:
        b = OpenAIBrain("s", "m", "k", service=replace(KNOWN["openrouter.ai"], base=s.address), warm_up=False)
        await b.start()
        assert await collect(b) == "look\n" == await collect(b) and [a.body["max_tokens"] for a in s.asked] == [6000, 1833, 1833]
        await b.close()
    e = explain(402, '{"error": {"message": "This request requires more credits, or fewer max_tokens. You requested up to 1833 tokens, but can only afford 90.", "code": 402}}')
    assert (e.code, e.about) == ("limit", "credit")


@pytest.mark.parametrize("status,body,code,about", [
    (400, {"error": {"message": "gpt-6.1-tera is not a valid model ID", "code": 400}}, "unknown", "model"),
    (403, {"error": {"code": 403, "message": "Provider returned error", "metadata": {"error_type": "refusal", "provider_code": "x"}}}, "refused", "policy"),
    (400, [{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}}], "bad_key", "key"),
    (400, {"error": {"message": "Provider returned error", "code": 400, "metadata": {"raw": '{"error":{"message":"This model\'s maximum context length is 8192 tokens."}}'}}}, "too_long", "size"),
])
async def test_more_complaints(status, body, code, about):
    e = explain(status, json.dumps(body))
    assert (e.code, e.about) == (code, about), str(e)


async def test_a_service_that_only_says_no():
    """It does not say what it dislikes. Then once more with nothing but what everybody understands, and what helped is remembered."""
    plain = {"model", "messages", "stream"}
    async with StandIn(lambda body: Trouble(400, {"error": "bad request"}) if set(body) - plain else "look\n", key="") as s:
        b = OpenAIBrain("s", "m", service=service_for(s.address), warm_up=False)
        await b.start()
        assert await collect(b) == "look\n" and len(s.asked) == 3
        assert await collect(b) == "look\n" and len(s.asked) == 4
        await b.close()


async def test_the_first_suspicion_is_the_thinking():
    """xAI and Mistral refuse "none" for models that always think, and nobody has written down with which words."""
    async with StandIn(lambda body: Trouble(400, {"code": "invalid-argument", "error": "Invalid value."}) if body.get("reasoning_effort") == "none" else "look\n", key="") as s:
        b = OpenAIBrain("s", "grok-4.7", "k", service=replace(KNOWN["api.x.ai"], base=s.address), warm_up=False)
        await b.start()
        assert await collect(b) == "look\n" and [a.body.get("reasoning_effort") for a in s.asked] == ["none", "low"]
        assert s.asked[1].body["prompt_cache_key"], "and nothing else is given up for that"
        await b.close()


async def test_when_that_does_not_help_either_nothing_is_forgotten():
    async with StandIn([Trouble(400, {"error": "bad request"})] * 3 + ["look\n"], key="") as s:
        b = OpenAIBrain("s", "m", service=service_for(s.address), warm_up=False)
        await b.start()
        with pytest.raises(ServiceError) as e:
            await collect(b)
        assert e.value.about == "request" and len(s.asked) == 3
        assert await collect(b) == "look\n" and s.asked[3].body.keys() == s.asked[0].body.keys()
        await b.close()


async def test_a_broken_picture_does_not_cost_us_our_wishes():
    async with StandIn(lambda _: Trouble(400, {"error": {"message": "The image data you provided does not represent a valid image.", "type": "invalid_request_error", "param": "input", "code": "invalid_image"}})) as s:
        b = brain(s)
        await b.start()
        with pytest.raises(ServiceError):
            await collect(b)
        assert len(s.asked) == 1 and not b._known().without
        await b.close()


# ---------------------------------------------------------------- a second try after a broken first one


@BOTH
async def test_a_second_try_begins_with_a_clean_sheet(speaks):
    """The first answer broke off after "<th": too little to hand on, too much to forget."""
    async with StandIn([Answer("<th", end="drop"), "look\n"]) as s:
        b = brain(s, speaks)
        await b.start()
        assert await collect(b) == "look\n" and len(s.asked) == 2
        await b.close()


async def test_half_a_refusal_is_a_refusal():
    """The connection broke while it was saying no. Whoever has begun to refuse is not asked again."""
    server, address, seen = await raw_server(SSE + data({"type": "response.refusal.delta", "delta": "I can"}))
    b = OpenAIBrain("s", "m", "k", service=replace(OPENAI, base=address), warm_up=False)
    await b.start()
    with pytest.raises(ServiceError) as e:
        await collect(b)
    assert e.value.code == "refused" and len(seen) == 1
    await b.close()
    server.close()


# ---------------------------------------------------------------- letters and lines


async def test_an_emoji_whose_halves_come_in_two_pieces():
    """As JSON an emoji is two codes, and a service may put them into two events."""
    whole = SSE + data(b'{"type":"response.output_text.delta","delta":"type \\"ok \\ud83d"}') + data(b'{"type":"response.output_text.delta","delta":"\\udc4d\\"\\n"}') + DONE
    server, address, _ = await raw_server(whole)
    b = OpenAIBrain("s", "m", "k", service=replace(OPENAI, base=address), warm_up=False)
    await b.start()
    got = await collect(b)
    got.encode()                                        # half a letter would fail here, and in every pipe behind it
    assert got == 'type "ok \U0001F44D"\n'
    await b.close()
    server.close()


async def test_half_an_emoji_at_the_very_end_does_no_harm():
    server, address, _ = await raw_server(SSE + data(b'{"type":"response.output_text.delta","delta":"say \\"x\\"\\n\\ud83d"}') + DONE, SSE + delta("look\n") + DONE)
    b = OpenAIBrain("s", "m", "k", service=replace(OPENAI, base=address), warm_up=False)
    await b.start()
    (got := await collect(b)).encode()
    assert got.startswith('say "x"\n')
    assert await collect(b) == "look\n"
    await b.close()
    server.close()


async def test_signs_of_life_unknown_events_and_a_mark_at_the_beginning():
    whole = SSE + b"\xef\xbb\xbfretry: 3000\n\n: keep-alive\n\nevent: response.something.new\n" + data({"type": "response.something.new"}) + b"id: 7\nevent: x\n" + delta("look\n") + data(b"{broken") + DONE
    server, address, _ = await raw_server(whole)
    b = OpenAIBrain("s", "m", "k", service=replace(OPENAI, base=address), warm_up=False)
    await b.start()
    assert await collect(b) == "look\n"
    await b.close()
    server.close()


# ---------------------------------------------------------------- answers without text, and errors without a name


@BOTH
@pytest.mark.parametrize("text", ["", "\n", "   "])
async def test_an_answer_without_a_word(speaks, text):
    async with StandIn([Answer(text), "look\n"]) as s:
        b = brain(s, speaks)
        await b.start()
        assert (await collect(b, "first")).strip() == "" and b.usage.read and not b.usage.guessed, "it is paid for all the same"
        assert await collect(b, "second") == "look\n"
        said = s.asked[1].body["input" if speaks == "responses" else "messages"]
        assert all(m["role"] != "assistant" or m["content"].strip() for m in said), "an empty answer in the conversation is refused by some"
        await b.close()


async def test_mind_and_an_answer_without_a_word():
    async with StandIn([Answer(""), "look\n"]) as s:
        m = Mind(lambda: brain(s))
        await m.start()
        assert "".join([p async for p in m.ask(lambda: "short", lambda: "full", [PIC])]) == "" and not m.cut_short
        assert "".join([p async for p in m.ask(lambda: "short", lambda: "full", [PIC])]) == "look\n"
        await m.close()


async def test_an_error_event_without_a_type():
    """OpenAI's own library looks for "error" in every event, whatever its type."""
    server, address, seen = await raw_server(*[SSE + data({"error": {"message": "You have no credits left.", "type": "insufficient_quota", "code": "credit_balance_exhausted"}})] * 3)
    b = OpenAIBrain("s", "m", "k", service=replace(OPENAI, base=address), warm_up=False)
    await b.start()
    with pytest.raises(ServiceError) as e:
        await collect(b)
    assert (e.value.code, e.value.about) == ("limit", "credit") and len(seen) == 1
    await b.close()
    server.close()


@BOTH
async def test_a_refusal_after_the_first_line(speaks):
    first = ([delta("look\n"), data({"type": "response.refusal.delta", "delta": "I can't help with that."}), DONE] if speaks == "responses" else
             [data({"choices": [{"delta": {"content": "look\n"}}]}), data({"choices": [{"delta": {"refusal": "I can't help with that."}, "finish_reason": "stop"}]})])
    server, address, seen = await raw_server(SSE + b"".join(first))
    b, got = OpenAIBrain("s", "m", "k", service=replace(OPENAI, base=address, speaks=speaks), warm_up=False), []
    await b.start()
    with pytest.raises(ServiceError) as e:
        async for p in b.ask("go", [PIC]):
            got.append(p)
    assert e.value.code == "refused" and "".join(got) == "look\n" and len(seen) == 1
    await b.close()
    server.close()


# ---------------------------------------------------------------- stopping, two at once, slow servers


async def test_two_questions_at_once():
    """The second one wins. The first reader ends without error, and the conversation stays in order."""
    async with StandIn([Answer("click 1 1 \"a\"\n" * 200, each=0.01, size=14), Answer("click 2 2 \"b\"\nlook\n", first=0.05)]) as s:
        b = brain(s)
        await b.start()
        one = asyncio.create_task(collect(b, "one"))
        await asyncio.sleep(0.12)
        two = asyncio.create_task(collect(b, "two"))
        first, second = await asyncio.wait_for(asyncio.gather(one, two), 3)
        assert second == 'click 2 2 "b"\nlook\n' and first and set(first.splitlines()) <= {'click 1 1 "a"', first.splitlines()[-1]}
        assert [m.role for m in b._said] == ["user", "assistant"] * 2 and [m.text for m in b._said][::2] == ["one", "two"]
        assert b._said[1].text == first and s.asked[0].gone
        await b.close()


@pytest.mark.parametrize("n", [8])
async def test_many_questions_at_once(n):
    async with StandIn(lambda _: Answer("look\n", first=0.02)) as s:
        b = brain(s)
        await b.start()
        done = await asyncio.wait_for(asyncio.gather(*[collect(b, f"q{i}") for i in range(n)]), 3)
        assert done[-1] == "look\n" and all(d in ("", "look\n") for d in done)
        roles = [m.role for m in b._said]
        assert roles == ["user", "assistant"] * (len(roles) // 2)
        await b.close()


async def test_stop_while_the_line_is_still_being_opened():
    """A server that takes the connection and says nothing at all, not even to the encryption."""
    async def deaf(_r, _w):
        await asyncio.sleep(30)
    server = await asyncio.start_server(deaf, "127.0.0.1", 0)
    b = OpenAIBrain("s", "m", "k", service=replace(OPENAI, base=f"https://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1"), warm_up=False)
    await b.start()
    r = asyncio.create_task(collect(b))
    await asyncio.sleep(0.1)
    t0 = time.monotonic()
    await b.interrupt()
    assert await asyncio.wait_for(r, 1) == "" and time.monotonic() - t0 < 0.1 * SLOW
    await asyncio.wait_for(b.close(), 2)
    server.close()


async def test_stop_while_the_key_is_being_fetched():
    async def never():
        await asyncio.sleep(30)
        return ""
    async with StandIn() as s:
        b = brain(s, key=never)
        await b.start()
        r = asyncio.create_task(collect(b))
        await asyncio.sleep(0.05)
        await b.interrupt()
        assert await asyncio.wait_for(r, 1) == "" and not s.asked
        await b.close()


async def test_a_key_that_cannot_be_fetched(recwarn):
    """The key store is locked, or a sign-in has run out: said once, by the question, and never as a crash in the background."""
    trouble, seen = BrainError("bad_key", "the sign-in has ended"), []
    asyncio.get_running_loop().set_exception_handler(lambda _l, c: seen.append(c))

    async def fetch():
        raise trouble
    async with StandIn() as s:
        b = brain(s, key=fetch, warm_up=True)
        await b.start()
        await asyncio.sleep(0.05)
        with pytest.raises(BrainError) as e:
            await collect(b)
        assert e.value.code == "bad_key" and not s.asked
        await b.close()
        del b
        import gc
        gc.collect()
        await asyncio.sleep(0.02)
    assert not seen, seen


async def test_a_server_that_hears_us_late():
    async with StandIn([Answer("look\n", late=0.6)] * 3) as s:
        b = brain(s, service={"patience": 0.2})
        await b.start()
        t0 = time.monotonic()
        with pytest.raises(ServiceError) as e:
            await collect(b)
        assert e.value.about == "line" and time.monotonic() - t0 < 0.5 and len(s.asked) == 1, "a silent service is not asked three times"
        await b.close()


async def test_a_long_answer_is_read_to_its_end_when_only_the_last_words_are_missing():
    """The program stops reading at "look" or "done". When the rest of the stream is there a moment later, what it has cost need not be guessed,
    and the connection can be used again."""
    async with StandIn(lambda _: Answer("click 1 2 \"a\"\nlook\n", size=40)) as s:
        b = brain(s)
        await b.start()
        for _ in range(5):
            async for p in b.ask("q", [PIC]):
                if p.endswith("look\n"):
                    break
            await asyncio.sleep(0.1)
        assert not b.usage.guessed and s.lines == 1
        assert [m.role for m in b._said] == ["user", "assistant"] * 5
        await b.close()


async def test_the_last_bytes_come_a_moment_later(monkeypatch):
    """As from a real service: between the last letter and the number of tokens lie some milliseconds."""
    head = SSE.replace(b"Connection: close\r\n", b"")
    server, address, seen = await raw_server([head + delta("look\n"), 0.04, DONE], [head + delta("look\nclick 1 1 \"x\"\nsay \"I go on and on"), 0.6, DONE], [head + delta("look\n"), 0.6, DONE])
    b = OpenAIBrain("s", "m", "k", service=replace(OPENAI, base=address), warm_up=False)
    await b.start()

    async def until_look():
        async for p in b.ask("q", [PIC]):
            if "look\n" in p:
                break
    await until_look()
    await asyncio.sleep(0.1)
    assert not b.usage.guessed and b.usage.read == 10, "it was worth waiting for"
    await until_look()
    await asyncio.sleep(0.05)
    assert b.usage.guessed, "it writes on: stopped at once"
    b.usage.guessed = False
    await until_look()
    await asyncio.sleep(0.05)
    assert not b.usage.guessed
    await asyncio.sleep(0.3)
    assert b.usage.guessed, "and nobody waits longer than a quarter of a second"
    await b.close()
    server.close()


async def test_a_server_that_does_not_hang_up():
    """The older protocol: the reason for the end has come, but neither the number of tokens nor the end of the stream."""
    head = SSE.replace(b"Connection: close\r\n", b"")
    chunk = lambda text, why=None: data({"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": why}]})         # noqa: E731
    server, address, seen = await raw_server([head + chunk("click 1 2 \"a\"\nlook") + chunk("", "stop"), 30.0])
    b = OpenAIBrain("s", "m", service=service_for(address), warm_up=False)
    await b.start()
    t0 = time.monotonic()
    assert await collect(b) == 'click 1 2 "a"\nlook' and time.monotonic() - t0 < 1.5 and len(seen) == 1
    await b.close()
    server.close()


async def test_a_warm_up_that_was_broken_off_warms_nobody():
    async with StandIn() as s:
        b, other = brain(s, warm_up=True), brain(s, warm_up=True)
        await b.start()
        await b.close()                                 # before it could send anything
        await other.start()
        await asyncio.sleep(0.1)
        assert len(s.warmed) == 1
        await other.close()


# ---------------------------------------------------------------- money


async def test_fast_costs_twice_as_much_unless_it_was_not_fast(monkeypatch):
    """OpenAI may answer at normal speed when it is short of capacity, and then charges the normal price. The answer says so."""
    tiers = ["", "fast", "default"]                     # reported as "priority", as "fast", as "default"
    async with StandIn([Answer("look\n", tier=t) for t in tiers]) as s:
        monkeypatch.setattr(O, "OPENAI", service := replace(OPENAI, base=s.address))
        b, costs = OpenAIBrain("You are Khubin.", "gpt-6.1-terra", "sk-test", service=service, tier="fast", effort="none", warm_up=False), []
        await b.start()
        for _ in tiers:
            await collect(b)
            u = b.usage
            costs.append((u.last, u.read, u.cached, u.stored, u.wrote))
            u.read = u.cached = u.stored = u.wrote = 0
            assert not u.guessed
        for (dollars, *n), tier in zip(costs, ("fast", "fast", "default")):
            assert dollars == pytest.approx(O.price("gpt-6.1-terra", *n, tier)) and dollars
        await b.close()


async def test_an_answer_that_broke_is_paid_for_too(monkeypatch):
    async with StandIn([Answer("look\nclick 5", end="drop")]) as s:
        monkeypatch.setattr(O, "OPENAI", service := replace(OPENAI, base=s.address))
        b = OpenAIBrain("You are Khubin.", "gpt-6.1-terra", "sk-test", service=service, effort="none", warm_up=False, purse=(purse := Purse()))
        await b.start()
        with pytest.raises(ServiceError):
            await collect(b)
        assert purse.guessed and purse.month == b.usage.dollars > 0.001
        await b.close()


async def test_two_sessions_warm_up_only_once():
    """Mind keeps a spare. Both have the same instructions, and OpenAI's cache is the same for both: reading them in twice at the same moment
    is paid twice."""
    async with StandIn() as s:
        m = Mind(lambda: brain(s, warm_up=True))
        await m.start()
        await asyncio.sleep(0.3)
        assert len(s.warmed) == 1, f"{len(s.warmed)} times"
        await m.close()


async def test_a_model_at_home_is_loaded_only_once():
    async with StandIn(lambda _: Answer("ok\n", first=0.1), key="") as s:
        m = Mind(lambda: OpenAIBrain("sys", "m", service=replace(HOME, name="Ollama", base=s.address)), second_ask=300, give_up=300)
        await m.start()
        await asyncio.sleep(0.4)
        assert len(s.asked) == 1, f"{len(s.asked)} questions at the same time"
        await m.close()


async def test_what_the_spare_session_costs_is_counted_too(monkeypatch):
    """The first is silent, the spare answers: both are paid for."""
    purse = Purse()
    async with StandIn([Answer(first=30), "look\n", "look\n"]) as s:
        monkeypatch.setattr(O, "OPENAI", service := replace(OPENAI, base=s.address))           # whose prices we know
        m = Mind(lambda: OpenAIBrain("You are Khubin.", "gpt-6.1-terra", "sk-test", service=service, tier="fast", warm_up=False, purse=purse), second_ask=0.1)
        await m.start()
        assert "".join([p async for p in m.ask(lambda: "short", lambda: "full", [PIC])]) == "look\n" and m.switches == 1
        await asyncio.sleep(0.05)
        one = m.usage.dollars
        assert one and purse.guessed and purse.month > 1.5 * one, "the hung question was read, and that costs"
        await m.close()


async def test_a_budget_that_three_conversations_use_up_at_once():
    """None of them knows what the others are about to cost, so it can be exceeded by what is on its way; but nothing is lost, and then it is over."""
    purse = Purse(budget=0.03)
    async with StandIn(lambda _: Answer("look\n", first=0.05, cost=0.02)) as s:
        three = [brain(s, "chat", purse=purse) for _ in range(3)]
        for b in three:
            await b.start()
        assert await asyncio.gather(*map(collect, three)) == ["look\n"] * 3 and purse.month == pytest.approx(0.06)
        for b in three:
            with pytest.raises(ServiceError) as e:
                await collect(b)
            assert e.value.about == "own_budget" and e.value.final
            await b.close()
        assert len(s.asked) == 3


async def test_a_model_that_thinks_has_room_to_think():
    """OpenAI advises to leave at least 25,000 tokens for thinking and answer together. Too little: paid, and nothing to show for it."""
    async with StandIn() as s:
        for effort, least in (("none", 1000), ("medium", 25_000)):
            b = brain(s, effort=effort)
            await b.start()
            await collect(b)
            assert s.asked[-1].body["max_output_tokens"] >= least
            await b.close()


async def test_the_cheap_choice_does_not_ask_twice_all_the_time():
    """At normal speed one Terra answer in ten begins only after 4 to 5.5 s (OpenRouter, 26 December 2026)."""
    assert O.PROFILES["light"].second_ask >= 8


# ---------------------------------------------------------------- addresses


@pytest.mark.parametrize("typed,base", [
    ("100.101.102.103:11434", "http://100.101.102.103:11434/v1"),               # Tailscale gives these: the way between the computers is encrypted
    ("http://my-pc.tail1234.ts.net:1234", "http://my-pc.tail1234.ts.net:1234/v1"),
    ("[::1]:8080", "http://[::1]:8080/v1"),
])
async def test_other_computers_of_ones_own(typed, base):
    s = service_for(typed)
    assert s.base == base and not s.needs_key


@BOTH
async def test_the_key_goes_nowhere_else(speaks, caplog):
    """That it stays between the person and the service is the condition on which OpenAI allows programs like this one. So a service that sends
    us on to somebody else gets no second question, and the other one hears nothing: no key, no picture."""
    caplog.set_level(0)
    async with StandIn(key="") as other, StandIn(lambda _: Trouble(307, "moved", {"Location": other.address + "/responses"})) as s:
        b = brain(s, speaks)
        await b.start()
        with pytest.raises(ServiceError) as e:
            await collect(b)
        assert e.value.about == "address" and not other.asked and not other.looked and len(s.asked) == 1
        with pytest.raises(ServiceError):
            await O.check(replace(OPENAI, base=other.address.replace("/v1", "/nothing")), "sk-test-0123456789")
        assert "sk-test" not in caplog.text + str(e.value) + repr(b) + repr(b.usage)
        await b.close()


# ---------------------------------------------------------------- the whole way, with the program's reader


async def test_a_cut_line_is_never_carried_out():
    """Broken off in the middle of a number: "click 910 6" must not become a click."""
    async with StandIn([Answer('click 1 2 "a"\nclick 910 6', end="drop")]) as s:
        m, reader, actions = Mind(lambda: brain(s)), LineReader(), []
        await m.start()
        async for piece in m.ask(lambda: "short", lambda: "full", [PIC]):
            actions += [parse_line(x) for x in reader.feed(piece)]
        assert m.cut_short and [(a.verb, a.x) for a in actions] == [("click", 1)]
        await m.close()
