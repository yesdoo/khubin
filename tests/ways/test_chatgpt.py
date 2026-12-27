"""The sign-in and the conversation against a stand-in for OpenAI (fake_chatgpt.py). No account, no key, nothing leaves this computer."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import time
from contextlib import aclosing
from urllib.parse import parse_qs, urlsplit

import aiohttp
import pytest

from khubin import __version__
from khubin.core.brain import BrainError
from khubin.core.ways import chatgpt
from khubin.core.ways.chatgpt import Account, ChatGPTBrain, Places
from khubin.host.kept_file import KeptFile
from tests.pace import SLOW
from tests.ways import fake_chatgpt
from tests.ways.fake_chatgpt import Key, Person, StandIn

SEEDS = int(os.environ.get("SEEDS", 12))
PICTURE = b"\xff\xd8\xff" + bytes(range(256)) * 200             # 51 KB that begin like a JPEG


class World:
    """OpenAI, the browser of the person, and the file in which the app keeps the sign-in."""

    def __init__(self):
        self.openai, self.file, self.pages, self.tasks = StandIn(), None, [], []

    def browse(self, address: str) -> None:                     # called from a thread
        self.opened = address
        asyncio.run_coroutine_threadsafe(self._visit(address), self.loop)

    async def _visit(self, address: str) -> None:
        async with aiohttp.ClientSession() as s, s.get(address) as r:
            self.pages.append((r.status, await r.text()))

    def save(self, record: dict) -> None:
        self.file = json.loads(json.dumps(record))              # it has to survive a file

    def account(self, **more) -> Account:
        a = Account(**{"kept": self.file, "save": self.save, "places": self.places, "browse": self.browse, **more})
        self.tasks.append(a)
        return a

    async def signed_in(self) -> Account:
        a = self.account()
        await a.sign_in()
        return a


@pytest.fixture
async def world():
    w = World()
    w.loop, w.url = asyncio.get_running_loop(), await w.openai.start()
    w.places = Places(auth=w.url, api=w.url + "/v1")
    yield w
    for a in w.tasks:
        await a.close()
    await w.openai.stop()


async def ask(account: Account, messages, *, model="gpt-6.1-terra", effort="low"):
    """One question over HTTP, without a conversation around it."""
    request = {"model": model, "input": [chatgpt.said(*m) for m in messages], "store": False, "reasoning": {"effort": effort}}
    async with aclosing(chatgpt._over_http(account, await account.token(), request, "one")) as events, aclosing(chatgpt._pieces(events, chatgpt.Answer())) as pieces:
        async for piece in pieces:
            yield piece


async def until(what, seconds: float = 3.0):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "it has not come"
        await asyncio.sleep(0.01)


# ---------------------------------------------------------------- signing in


async def test_first_sign_in_registers_this_app(world):
    a = await world.signed_in()
    q = world.openai.asked[0]
    assert q["client_id"] == "dynamic_agent_client" and q["agent_name_hint"] == "Khubin"
    assert a.signed_in and world.file["client"].startswith("oaiapp_") and world.file["email"] == "person@example.com"
    assert world.file["host"] == q["ext_agent_host_id"]
    assert world.pages[0][0] == 200 and "เชื่อมต่อ ChatGPT แล้ว" in world.pages[0][1]
    assert await a.token() == world.file["access"]
    assert [m.id for m in await a.models()] == ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"]


async def test_the_next_sign_in_keeps_the_registration(world):
    a = await world.signed_in()
    first = dict(world.file)
    assert await a.sign_out()
    assert world.file == {k: first[k] for k in ("host", "client", "subject")}       # nothing about the person
    await a.sign_in()
    q = world.openai.asked[1]
    assert q["client_id"] == first["client"] and "agent_name_hint" not in q and "id_token_hint" not in q and "login_hint" not in q
    assert q["ext_agent_host_id"] == first["host"] and q["state"] != world.openai.asked[0]["state"]
    assert len({world.file["client"], first["client"]}) == 1


async def test_a_worn_out_sign_in_is_renewed_without_choosing_the_account(world):
    a = await world.signed_in()
    shown, first = [], world.file["id_token"]
    await a.sign_in(shown.append)
    q = world.openai.asked[1]
    assert q["login_hint"] == "person@example.com" and q["id_token_hint"] == first
    assert "id_token_hint" not in shown[0]                      # what may become a QR code stays short
    assert len(shown[0]) < 900
    # Everybody on this computer can see with what a browser is started, and Windows opens no address of more than 2,000 characters.
    assert world.opened.startswith("http://127.0.0.1:") and len(world.opened) < 60


async def test_only_the_first_who_comes_to_our_door_gets_the_hint(world):
    a = await world.signed_in()
    first, opened = world.file["id_token"], []
    a._browse = opened.append
    job = asyncio.create_task(a.sign_in())
    await until(lambda: opened)
    async with aiohttp.ClientSession() as s:
        to = []
        for _ in range(2):
            async with s.get(opened[0], allow_redirects=False) as r:
                assert r.status == 302 and r.headers["Cache-Control"] == "no-store"
                to.append(r.headers["Location"])
        assert first in to[0] and first not in to[1] and to[0].startswith(to[1]) and "login_hint=" in to[1]
        async with s.get(opened[0][:-1], allow_redirects=False) as r:
            assert r.status == 404
    world.browse(to[1])                                         # and with that one it works too
    await job
    assert a.signed_in and world.file["id_token"] != first


async def test_they_say_no(world):
    world.openai.person.says = "no"
    a = world.account()
    with pytest.raises(BrainError) as e:
        await a.sign_in()
    assert e.value.code == "declined" and not a.signed_in and world.file is None and not world.openai.granted
    await until(lambda: world.pages)
    assert "ยังไม่ได้เชื่อมต่อ" in world.pages[0][1]


async def test_signed_in_but_not_with_their_plan(world):
    world.openai.person.says = "no_plan"
    a = world.account()
    with pytest.raises(BrainError) as e:
        await a.sign_in()
    assert e.value.code == "no_plan" and not a.signed_in and "access" not in world.file and len(world.openai.revoked) == 1
    world.openai.person.says = "yes"
    await a.sign_in()
    q = world.openai.asked[1]
    assert q["prompt"] == "consent" and q["client_id"] == world.file["client"] and a.signed_in and "consent" not in world.file


async def test_another_account(world):
    a = await world.signed_in()
    old = dict(world.file)
    world.openai.person = Person("user-2", "second@example.com", says="no")
    with pytest.raises(BrainError):
        await a.sign_in(other=True)
    assert world.file == old                                    # the first one stays until the second is there
    world.openai.person.says = "no_plan"
    with pytest.raises(BrainError):
        await a.sign_in(other=True)
    assert world.file == old and a.signed_in
    world.openai.person.says = "yes"
    await a.sign_in(other=True)
    assert world.file["email"] == "second@example.com" and world.file["client"] != old["client"] and world.file["host"] == old["host"]
    assert old["refresh"] in {r["token"] for r in world.openai.revoked}


async def test_the_wrong_account_comes_back(world):
    a = await world.signed_in()
    old = dict(world.file)
    world.openai.person = Person("user-2", "second@example.com")
    with pytest.raises(BrainError) as e:
        await a.sign_in()
    assert e.value.code == "other_account" and world.file == old


@pytest.mark.parametrize("forge", [
    {"key": Key("k1")}, {"nonce": "somebody else's"}, {"aud": ["oaiapp_other"]}, {"iss": "https://example.com"}, {"exp": 1},
    {"sub": ""}, {"head": {"alg": "none"}}, {"head": {"kid": "unknown"}}, {"aud": ["oaiapp_other", "x"], "azp": "oaiapp_other"}])
async def test_a_forged_identity_is_not_believed(world, forge):
    world.openai.forge = forge
    a = world.account()
    with pytest.raises(BrainError) as e:
        await a.sign_in()
    assert e.value.code == "unknown" and not a.signed_in and "access" not in world.file and world.openai.revoked


async def test_strangers_at_the_door(world):
    """Any page in the browser can call 127.0.0.1. That must neither sign anybody in nor end the waiting."""
    a = world.account(browse=lambda address: None)
    shown = []
    job = asyncio.create_task(a.sign_in(shown.append))
    await until(lambda: shown)
    q = parse_qs(urlsplit(shown[0]).query)
    door = q["redirect_uri"][0]
    async with aiohttp.ClientSession() as s:
        for url, headers in ((f"{door}?code=x&state=wrong", {}), (door, {}), (f"{door}?error=access_denied", {}),
                             (f"{door}?code=x&state={q['state'][0]}", {"Host": "evil.example"}), (door.replace("/auth/callback", "/"), {})):
            async with s.get(url, headers=headers) as r:
                assert r.status in (400, 404)
        async with s.post(f"{door}?code=x&state={q['state'][0]}") as r:
            assert r.status == 405
    assert not job.done()
    world.browse(shown[0])
    await job
    assert a.signed_in


async def test_signing_in_on_another_device(world):
    a = world.account(browse=lambda address: 1 / 0)             # no browser here
    shown = []
    job = asyncio.create_task(a.sign_in(shown.append))
    await until(lambda: shown)
    async with aiohttp.ClientSession() as s, s.get(shown[0], allow_redirects=False) as r:       # their phone
        ended = r.headers["Location"]
    assert not a.paste("https://chatgpt.com/") and not a.paste("hello") and not a.paste(ended.replace("state=", "state=x"))
    assert a.paste("  " + ended.removeprefix("http://") + "\n")                                # as browsers show it
    await job
    assert a.signed_in and not a.paste(ended)


async def test_beginning_again_ends_the_first_attempt(world):
    a = world.account(browse=lambda address: None)
    first = asyncio.create_task(a.sign_in())
    await asyncio.sleep(0.05)
    a._browse = world.browse
    await a.sign_in()
    with pytest.raises(BrainError) as e:
        await first
    assert e.value.code == "cancelled" and a.signed_in


async def test_nobody_finishes_and_giving_up(world):
    a = world.account(browse=lambda address: None)
    with pytest.raises(BrainError) as e:
        await a.sign_in(seconds=0.05)
    assert e.value.code == "timed_out"
    job = asyncio.create_task(a.sign_in())
    await asyncio.sleep(0.05)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    assert a._attempt is None


async def test_the_code_is_refused_but_the_registration_stays(world):
    world.openai.token_trouble = [(400, {"error": "invalid_grant"})]
    a = world.account()
    with pytest.raises(BrainError) as e:
        await a.sign_in()
    assert e.value.code == "not_allowed" and set(world.file) == {"host", "client"}      # mostly an account without a paid plan
    await until(lambda: world.pages)
    assert "ยังไม่ได้เชื่อมต่อ" in world.pages[0][1]
    await a.sign_in()
    assert world.openai.asked[1]["client_id"] == world.file["client"] and a.signed_in


async def test_signing_out_overtakes_signing_in(world):
    a = world.account()
    job = asyncio.create_task(a.sign_in())
    await until(lambda: world.openai.granted)
    await a.sign_out()
    with pytest.raises(BrainError) as e:
        await job
    assert e.value.code == "cancelled" and not a.signed_in and "access" not in world.file and world.openai.revoked


async def test_without_a_connection_signing_out_still_forgets(world):
    a = await world.signed_in()
    world.openai.revoke_status = 503
    assert await a.sign_out() is False and not a.signed_in and "refresh" not in world.file and "id_token" not in world.file
    with pytest.raises(BrainError) as e:
        await a.token()
    assert e.value.code == "signed_out"


# ---------------------------------------------------------------- staying signed in


def older(a: Account, seconds: float) -> None:
    a.kept["ends"] -= seconds
    a.kept["renew"] -= seconds


async def test_ten_requests_at_once_renew_it_once(world):
    world.openai.soonest = 0
    a = await world.signed_in()
    old = a.kept["access"]
    older(a, 3600)
    assert len(set(await asyncio.gather(*(a.token() for _ in range(10))))) == 1
    assert a.kept["access"] != old and world.file["access"] == a.kept["access"] and world.file["email"]
    assert [f["grant_type"] for f in world.openai.granted] == ["authorization_code", "refresh_token"]
    assert "scope" not in world.openai.granted[1]


async def test_whoever_waited_goes_away_and_the_new_token_is_still_kept(world):
    world.openai.soonest = 0
    a = await world.signed_in()
    old = a.kept["refresh"]
    older(a, 3600)
    job = asyncio.create_task(a.token())
    await asyncio.sleep(0.005)
    job.cancel()
    await until(lambda: world.file["refresh"] != old)
    older(a, 3600)
    await a.token()                                             # and that one is good


async def test_a_slow_renewal_is_not_cut_off(world, monkeypatch):
    """OpenCode gave up after 30 seconds. The old token was used up, the new one lost: github.com/anomalyco/opencode/pull/71423"""
    monkeypatch.setattr(chatgpt, "PATIENCE", 0.05)
    world.openai.soonest = 0
    a = await world.signed_in()
    old = a.kept["refresh"]
    older(a, 3600)
    world.openai.slow = 0.3
    for _ in range(2):
        with pytest.raises(BrainError) as e:
            await a.token()
        assert e.value.code == "network" and a.signed_in
    await until(lambda: world.file["refresh"] != old)
    assert await a.token() == world.file["access"] and len(world.openai.granted) == 2


async def test_a_late_renewal_does_not_undo_a_new_sign_in(world):
    world.openai.soonest = 0
    a = await world.signed_in()
    older(a, 3600)
    job = asyncio.create_task(a.token())
    await asyncio.sleep(0.005)
    a.kept = new = {**a.kept, "access": "of the new one", "ends": time.time() + 3600, "renew": time.time() + 3000}
    await job
    assert a.kept is new and world.file["access"] != "of the new one"


async def test_never_renewed_too_early(world):
    a = await world.signed_in()
    assert 3240 < a.kept["renew"] - time.time() < 3300 and 3500 < a.kept["ends"] - time.time() <= 3600
    with pytest.raises(BrainError) as e:                        # OpenAI turns down a token that is still young: renewing would be refused too
        await a.token(refused=a.kept["access"])
    assert e.value.code == "signed_out" and a.signed_in and len(world.openai.granted) == 1


async def test_it_is_renewed_while_nobody_asks(world, monkeypatch):
    world.openai.soonest = 0
    a = await world.signed_in()
    old = a.kept["access"]
    real = asyncio.sleep
    a._watching.cancel()
    await real(0.01)
    monkeypatch.setattr(chatgpt.asyncio, "sleep", lambda s: real(min(s, 0.01)))
    older(a, 3400)                                              # due, but still good
    assert await a.token() == old                               # nobody waits for it
    await until(lambda: a.kept["access"] != old)


@pytest.mark.parametrize("trouble, kept", [
    ((400, {"error": "invalid_grant", "error_reason": "refresh_token_invalidated"}), {"client", "email", "id_token", "host", "subject", "name"}),
    ((400, {"error": "refresh_token_reused"}), {"client", "email", "id_token", "host", "subject", "name"}),
    ((400, {"error": "invalid_client"}), {"email", "host", "name"})])
async def test_the_sign_in_has_ended(world, trouble, kept):
    a = await world.signed_in()
    older(a, 3600)
    world.openai.token_trouble = [trouble]
    with pytest.raises(BrainError) as e:
        await a.token()
    assert e.value.code == "signed_out" and not a.signed_in and set(world.file) == kept


@pytest.mark.parametrize("trouble", [(503, "upstream"), (403, "<html>blocked</html>"), (429, {"error": "slow_down"}), (520, "<html>")])
async def test_a_passing_trouble_does_not_sign_them_out(world, trouble):
    world.openai.soonest = 0
    a = await world.signed_in()
    older(a, 3600)
    world.openai.token_trouble = [trouble]
    a._watching.cancel()
    with pytest.raises(BrainError) as e:
        await a.token()
    assert e.value.code != "signed_out" and a.signed_in
    assert await a.token() == world.file["access"]


async def test_no_connection_does_not_sign_them_out(world):
    a = await world.signed_in()
    a.places = Places(auth="http://127.0.0.1:9", api="http://127.0.0.1:9/v1")
    older(a, 3600)
    with pytest.raises(BrainError) as e:
        await a.token()
    assert e.value.code == "network" and a.signed_in


async def test_a_file_that_cannot_be_written(world, caplog):
    def save(record):
        raise OSError(f"no space for {record}")
    a = Account(None, save, places=world.places, browse=world.browse)
    world.tasks.append(a)
    await a.sign_in()
    assert a.signed_in and await a.token()
    assert a.kept["access"] not in caplog.text and "OSError" in caplog.text


# ---------------------------------------------------------------- one question


async def test_ask_over_http(world):
    a = await world.signed_in()
    world.openai.answers = ['click 512 304 "ช่องค้นหา"\ntype "ข่าว"\nkey enter\n']
    got = [p async for p in ask(a, [("developer", "You are Khubin"), ("user", "ค้นหาข่าว", [PICTURE, PICTURE])])]
    assert "".join(got) == 'click 512 304 "ช่องค้นหา"\ntype "ข่าว"\nkey enter\n' and len(got) > 5
    kind, q, headers, size = world.openai.requests[-1]
    assert kind == "http" and q["store"] is False and q["stream"] is True and q["input"][0]["role"] == "developer"
    parts = q["input"][1]["content"]
    assert [p["type"] for p in parts] == ["input_text", "input_image", "input_image"] and parts[0]["text"] == "ค้นหาข่าว"
    assert parts[1]["image_url"].startswith("data:image/jpeg;base64,") and parts[1]["detail"] == "original"
    assert headers["User-Agent"] == f"Khubin/{__version__}" and headers["session-id"]


async def test_stopping_a_single_question(world):
    a = await world.signed_in()
    world.openai.answers, world.openai.pace = ["one two three four five six seven eight\n" * 20], 0.02
    async with aclosing(ask(a, [("user", "count")])) as answer:
        async for _ in answer:
            break
    await until(lambda: world.openai.broken_off == 1)


@pytest.mark.parametrize("answer, code", [
    ({"status": 429, "body": {"error": {"code": "subscription_sharing_usage_limit_exceeded", "message": "limit"}}}, "limit"),
    ({"status": 429, "body": {"error": {"code": "subscription_sharing_workplace_individual_usage_limit_exceeded"}}}, "limit"),
    ({"text": "click 1", "fail": {"code": "subscription_sharing_usage_limit_exceeded", "message": "limit"}}, "limit"),
    ({"status": 403, "body": {"error": {"code": "subscription_sharing_user_not_eligible"}}}, "not_allowed"),
    ({"status": 403, "body": {"error": {"code": "subscription_sharing_v2_user_not_eligible"}}}, "not_allowed"),
    ({"status": 403, "body": {"detail": "not served from here"}}, "not_allowed"),
    ({"status": 403, "body": {"error": {"code": "misalignment_policy_violation"}}}, "refused"),
    ({"status": 401, "body": {"detail": "no signed identity"}}, "signed_out"),
    ({"status": 503, "body": {"error": {"code": "subscription_sharing_usage_unavailable"}}}, "overloaded"),
    ({"status": 503, "body": {"detail": "direct routing is off"}}, "overloaded"),
    ({"status": 520, "body": "<html>520: Web server is returning an unknown error</html>"}, "overloaded"),
    ({"status": 429, "body": {"error": {"code": "slow_down"}}}, "overloaded"),
    ({"status": 400, "body": {"error": {"code": "context_length_exceeded"}}}, "too_long"),
    ({"status": 400, "body": {"error": {"code": "model_not_found"}}}, "unknown"),
    ({"text": "", "refusal": "I cannot help with that"}, "refused"),
    ({"text": "click 1 2", "cut": True}, "network"),
])
async def test_what_went_wrong(world, answer, code):
    a = await world.signed_in()
    world.openai.answers = [answer]
    with pytest.raises(BrainError) as e:
        async for _ in ask(a, [("user", "x")]):
            pass
    assert e.value.code == code
    assert a.kept["access"] not in repr(e.value) and a.signed_in


async def test_the_words_of_the_person_do_not_come_back_in_an_error(world):
    a = await world.signed_in()
    e = chatgpt.explain(422, {"detail": [{"type": "list_type", "loc": ["body", "input"], "msg": "Input should be a valid list", "input": "my secret"}]})
    assert "my secret" not in str(e) and e.about == "body.input" and e.code == "unknown"


# ---------------------------------------------------------------- a conversation


async def heard(brain: ChatGPTBrain, text: str, *pictures: bytes) -> str:
    return "".join([p async for p in brain.ask(text, pictures)])


async def brain_of(world, account: Account | None = None, **more) -> ChatGPTBrain:
    b = ChatGPTBrain(account or await world.signed_in(), "You are Khubin", **{"warm_up": False, **more})
    world.brain = b
    await b.start()
    return b


@pytest.fixture(autouse=True)
async def tidy(world):
    yield
    if b := getattr(world, "brain", None):
        await b.close()
        assert not b._chores or all(t.done() for t in b._chores)


async def test_a_question_carries_only_what_is_new(world):
    b = await brain_of(world, warm_up=True)
    world.openai.answers = ["done", "click 1 2 \"A\"\nlook", "done \"ok\""]
    assert await heard(b, "first", PICTURE) == 'click 1 2 "A"\nlook'
    assert await heard(b, "second", PICTURE) == 'done "ok"'
    warm, one, two = (q for _, q, _, _ in world.openai.requests)
    assert warm["input"][0]["role"] == "developer" and "previous_response_id" not in warm
    assert [i["role"] for i in one["input"]] == ["user"] and one["previous_response_id"].startswith("resp_")
    assert two["previous_response_id"] != one["previous_response_id"] and two["store"] is False and "stream" not in two
    assert world.openai.lines == 1 and {k for k, *_ in world.openai.requests} == {"ws"}
    assert b.usage.pictures == 2 and b.usage.tokens == 607 and b.last.cached == 500 and b.healthy
    assert len({h["session-id"] for *_, h, _ in world.openai.requests}) == 1


@pytest.mark.parametrize("sockets", [True, 403])
async def test_interrupted_at_once(world, sockets):
    world.openai.sockets = sockets
    b = await brain_of(world)
    world.openai.answers, world.openai.pace = ["click 1 2\n" * 200, "done"], 0.02
    got = []

    async def read():
        async for p in b.ask("go", [PICTURE]):
            got.append(p)
    job = asyncio.create_task(read())
    await until(lambda: len(got) > 5)
    asked, n = time.monotonic(), len(got)
    await b.interrupt()
    await job
    assert time.monotonic() - asked < 0.05 * SLOW and len(got) == n
    await until(lambda: world.openai.broken_off == 1)           # they do not go on writing at the expense of the plan
    assert time.monotonic() - asked < 1.0
    if sockets is True:
        await until(lambda: world.openai.lines == 2)            # the next line is open before anybody asks
    world.openai.pace = 0
    assert await heard(b, "and now this", PICTURE) == "done"
    q = world.openai.requests[-1][1]
    assert "previous_response_id" not in q and [i["role"] for i in q["input"]] == ["developer", "user", "assistant", "user"]
    assert q["input"][2]["content"].startswith("".join(got))    # what was carried out is part of the conversation


async def test_a_short_answer_ends_by_itself_and_the_line_stays(world):
    b = await brain_of(world)
    world.openai.answers, world.openai.pace = ["click 1 2\nlook\nand so on", "done"], 0.02
    async with aclosing(b.ask("go")) as answer:                 # the reader has what it needs and goes away, as core/turn.py does
        async for p in answer:
            if "look" in p:
                break
    assert await heard(b, "next") == "done"
    assert world.openai.lines == 1 and world.openai.requests[-1][1]["previous_response_id"] and world.openai.broken_off == 0


async def test_interrupted_before_the_first_word(world):
    b = await brain_of(world)
    world.openai.first = 5
    job = asyncio.create_task(heard(b, "go", PICTURE))
    await until(lambda: world.openai.requests)
    t = time.monotonic()
    await b.interrupt()
    assert await job == "" and time.monotonic() - t < 0.05 * SLOW
    world.openai.first = 0
    assert await heard(b, "again") == "done\n"
    assert [i["role"] for i in world.openai.requests[-1][1]["input"]] == ["developer", "user", "user"]


async def test_a_newer_question_ends_the_older_one(world):
    b = await brain_of(world)
    world.openai.answers, world.openai.pace = ["wait 1\n" * 300, "done"], 0.02
    job = asyncio.create_task(heard(b, "old"))
    await until(lambda: world.openai.requests)
    await asyncio.sleep(0.1)
    world.openai.pace = 0.0
    assert await heard(b, "new") == "done"
    assert (await job).startswith("wait")


async def test_the_line_is_cut_between_two_questions(world):
    b = await brain_of(world)
    await heard(b, "first", PICTURE)
    for ws in list(world.openai.live):
        await ws.close()
    await until(lambda: not b._line.alive)
    assert await heard(b, "second", PICTURE) == "done\n"
    q = world.openai.requests[-1][1]
    assert world.openai.lines == 2 and [i["role"] for i in q["input"]] == ["developer", "user", "assistant", "user"]
    assert {h["session-id"] for *_, h, _ in world.openai.requests} == {q["prompt_cache_key"]}       # OpenAI's cache goes by it


async def test_the_line_is_dead_and_nobody_has_told_us(world, monkeypatch):
    """Not even a ping is answered. The picture is larger than what the system takes off our hands at once: sending it must not hang us."""
    monkeypatch.setattr(chatgpt._Line, "DEAD", 0.5)
    b = await brain_of(world)
    await heard(b, "first")
    world.openai.answers = [{"dead": True}, "done"]
    await heard_first(world, b)
    assert await heard(b, "second", b"\xff\xd8\xff" + os.urandom(6_000_000)) == "done" and world.openai.lines == 2


async def heard_first(world, b) -> None:
    """Let the stand-in fall asleep over a question that nobody waits for, so that the next one meets a dead line."""
    await b._line._ws.send_str(json.dumps({"type": "response.create", "model": "gpt-6.1-terra", "store": False, "input": [chatgpt.said("user", "x")]}))
    await until(lambda: len(world.openai.answers) == 1)


async def test_openai_is_slow_and_is_not_asked_twice(world, monkeypatch):
    """The line answers our pings, so OpenAI is at work. To ask once more would use the plan twice."""
    monkeypatch.setattr(chatgpt._Line, "DEAD", 0.5)
    b = await brain_of(world)
    await heard(b, "first")
    world.openai.answers = [{"text": "done", "late": 3}]
    n = len(world.openai.requests)
    assert await heard(b, "second") == "done" and len(world.openai.requests) == n + 1 and world.openai.lines == 1


async def test_openai_never_answers(world, monkeypatch):
    monkeypatch.setattr(chatgpt._Line, "STUCK", 1.5)
    b = await brain_of(world)
    world.openai.answers = [{"mute": True}]
    with pytest.raises(BrainError) as e:
        await heard(b, "go")
    assert e.value.code == "overloaded" and len(world.openai.requests) == 1


async def test_the_computer_has_slept(world):
    b = await brain_of(world)
    await heard(b, "first")
    b._line._heard -= 3600
    assert not b._line.alive and await heard(b, "second") == "done\n" and world.openai.lines == 2


async def test_openai_has_forgotten_the_conversation(world):
    b = await brain_of(world)
    await heard(b, "first")
    b._told = "resp_nobody_knows"
    assert await heard(b, "second") == "done\n"
    assert [i["role"] for i in world.openai.requests[-1][1]["input"]] == ["developer", "user", "assistant", "user"]


async def test_only_the_newest_pictures_are_sent_again(world):
    b = await brain_of(world)
    for n in range(6):
        await heard(b, f"question {n}", PICTURE)
    b._hang_up()
    await heard(b, "last", PICTURE, PICTURE)
    items = world.openai.requests[-1][1]["input"]
    kinds = [[p["type"] for p in i["content"]] for i in items if i["role"] == "user"]
    assert kinds == [["input_text", "input_text"]] * 5 + [["input_text", "input_image"], ["input_text", "input_image", "input_image"]]
    assert chatgpt._pictures(b._items) == 3 and b.usage.pictures == 8


@pytest.mark.parametrize("status", [403, 404, 426, 503])
async def test_where_websockets_do_not_get_through(world, status):
    world.openai.sockets = status
    b = await brain_of(world)
    big = b"\xff\xd8\xff" + bytes(300_000)
    for n in range(4):
        assert await heard(b, f"question {n}", big) == "done\n"
    kinds = [(k, size) for k, _, _, size in world.openai.requests]
    assert {k for k, _ in kinds} == {"http"} and max(size for _, size in kinds) < 1_000_100
    last = world.openai.requests[-1][1]
    assert chatgpt._pictures(last["input"]) == 2 and "previous_response_id" not in last      # a third would be too much


async def test_the_token_has_expired_on_the_way(world):
    world.openai.soonest = 0
    a = await world.signed_in()
    b = await brain_of(world, a)
    await heard(b, "first")
    older(a, 3400)
    world.openai.expire()                                       # the clock of this computer is wrong, or the line is older than the token
    assert await heard(b, "second") == "done\n" and a.signed_in
    assert len({h["Authorization"] for *_, h, _ in world.openai.requests}) == 2


async def test_the_line_goes_on_with_its_old_token(world):
    """The sign-in was renewed meanwhile. That the old token is turned down does not mean that the new one is."""
    world.openai.soonest = 0
    a = await world.signed_in()
    b = await brain_of(world, a)
    await heard(b, "first")
    world.openai._access.pop(a.kept["access"])
    await a._renew()
    assert await heard(b, "second") == "done\n" and a.signed_in and world.openai.lines == 2


async def test_disconnected_in_the_settings_of_chatgpt(world):
    b = await brain_of(world)
    world.openai.expire()
    with pytest.raises(BrainError) as e:
        await heard(b, "first")
    assert e.value.code == "signed_out"


async def test_what_makes_it_better_but_is_not_accepted(world):
    world.openai.efforts, world.openai.tiers = {"low", "medium"}, {"default"}
    b = await brain_of(world, effort="none", fast=True)
    assert await heard(b, "first") == "done\n" and b.effort == "low" and not b.fast
    n = len(world.openai.requests)
    await heard(b, "second")
    assert len(world.openai.requests) == n + 1 and "service_tier" not in world.openai.requests[-1][1]
    other = ChatGPTBrain(b.account, "You are Khubin", effort="none", fast=True, warm_up=False)       # the next session does not ask again
    await other.start()
    assert await heard(other, "first") == "done\n" and len(world.openai.requests) == n + 2 and other.effort == "low" and not other.fast
    await other.close()


async def test_a_field_that_does_nothing_here_is_dropped_when_it_is_refused(world):
    b = await brain_of(world)
    world.openai.answers = [{"status": 400, "body": {"error": {"code": "subscription_sharing_unsupported_capability", "param": "prompt_cache_key"}}}, "done"]
    assert await heard(b, "first") == "done" and "prompt_cache_key" not in world.openai.requests[-1][1]


async def test_an_account_whose_model_has_no_higher_speed(world):
    b = await brain_of(world, model="gpt-6-luna")
    await heard(b, "first")
    assert not b.fast and "service_tier" not in world.openai.requests[-1][1] and len(world.openai.requests) == 1


async def test_fast_costs_more_and_is_asked_for(world):
    b = await brain_of(world, fast=True, effort="none")
    await heard(b, "first")
    q = world.openai.requests[-1][1]
    assert q["service_tier"] == "priority" and q["reasoning"] == {"effort": "none"}


@pytest.mark.parametrize("profile, model, effort, fast", [("standard", "gpt-6.1-terra", "none", True), ("careful", "gpt-6.2-sol", "medium", False),
                                                          ("light", "gpt-6.1-terra", "none", False)])
async def test_profiles(world, profile, model, effort, fast):
    b = await brain_of(world, profile=profile)
    await heard(b, "first")
    q = world.openai.requests[-1][1]
    assert q["model"] == b.model == model and q["reasoning"] == {"effort": effort} and (q.get("service_tier") == "priority") == b.fast == fast


async def test_an_account_without_our_model(world, monkeypatch):
    monkeypatch.setattr(fake_chatgpt, "MODELS", [m for m in fake_chatgpt.MODELS if m["slug"] == "gpt-6-luna"])      # as on the Go plan
    b = await brain_of(world)
    assert b.model == "gpt-6-luna" and await heard(b, "first") == "done\n"


async def test_the_limit_in_the_middle_of_an_answer(world):
    b = await brain_of(world)
    world.openai.answers = [{"text": "click 1 2\ncli", "fail": {"code": "subscription_sharing_usage_limit_exceeded", "message": "x"}}]
    got = []
    with pytest.raises(BrainError) as e:
        async for p in b.ask("go"):
            got.append(p)
    assert e.value.code == "limit" and "".join(got) == "click 1 2\ncli" and len(world.openai.requests) == 1     # never tried again


async def test_a_stopped_conversation_is_not_tried_again(world):
    b = await brain_of(world)
    world.openai.answers = [{"status": 403, "body": {"error": {"type": "invalid_request_error", "code": "misalignment_policy_violation"}}}]
    with pytest.raises(BrainError) as e:
        await heard(b, "go")
    assert e.value.code == "refused" and len(world.openai.requests) == 1


async def test_the_answer_breaks_off(world):
    b = await brain_of(world)
    world.openai.answers = [{"text": "click 1 2\ncli", "cut": True}, "done"]
    with pytest.raises(BrainError) as e:
        await heard(b, "go", PICTURE)
    assert e.value.code == "network"
    assert await heard(b, "again") == "done"
    assert world.openai.requests[-1][1]["input"][2]["content"].startswith("click 1 2")


async def test_two_messages_in_one_answer(world):
    b = await brain_of(world)
    world.openai.answers = [{"text": ["click 1 2 \"A\"", "done \"ok\""]}]
    assert await heard(b, "go") == 'click 1 2 "A"\ndone "ok"'


async def test_an_answer_without_end(world, monkeypatch):
    monkeypatch.setattr(chatgpt, "LONGEST", 500)
    b = await brain_of(world)
    world.openai.answers = ["wait 100\n" * 1000, "done"]
    with pytest.raises(BrainError):
        await heard(b, "go")
    assert await heard(b, "again") == "done"


async def test_half_a_character_in_the_title_of_a_window(world):
    b = await brain_of(world)
    await heard(b, "SCREEN: \ud83d is in front, 😀 behind")
    assert world.openai.requests[-1][1]["input"][-1]["content"][0]["text"] == "SCREEN: ? is in front, 😀 behind"


async def test_signed_out_brain_does_not_start(world):
    b = ChatGPTBrain(world.account(), "You are Khubin")
    with pytest.raises(BrainError) as e:
        await b.start()
    assert e.value.code == "signed_out" and not b.healthy


async def test_closing_in_the_middle(world):
    b = await brain_of(world, warm_up=True)
    world.openai.answers, world.openai.pace = ["done", "wait 1\n" * 300], 0.02
    job = asyncio.create_task(heard(b, "go"))
    await until(lambda: len(world.openai.requests) == 2)
    t = time.monotonic()
    await b.close()
    await asyncio.wait_for(job, 1)
    assert time.monotonic() - t < 1 and not b.healthy
    await until(lambda: not world.openai.live)


async def test_nothing_secret_in_the_log(world, caplog):
    caplog.set_level(logging.DEBUG)
    world.openai.soonest, world.openai.sockets = 0, 403
    a = await world.signed_in()
    b = await brain_of(world, a)
    older(a, 3600)
    await heard(b, "my secret words", PICTURE)
    await a.sign_out()
    seen = {v for f in world.openai.granted for k, v in f.items() if k in ("code", "refresh_token", "code_verifier")} | {
        h["Authorization"].removeprefix("Bearer ") for *_, h, _ in world.openai.requests}
    assert len(seen) > 3 and not any(x in caplog.text for x in (*seen, "my secret words", "person@example.com"))


END = {"type": "response.completed", "response": {"id": "resp_given", "output": []}}


@pytest.mark.parametrize("seed", range(SEEDS))
async def test_anything_in_any_order(world, monkeypatch, seed):
    """Whatever happens in whatever order: every question ends, nothing hangs, and the conversation stays in one piece."""
    rng = random.Random(seed)
    real = asyncio.timeout
    monkeypatch.setattr(chatgpt.asyncio, "timeout", lambda s: real({1: 0.02, 8: 0.15}.get(s, s)))       # between two looks; for the handshake
    for what, seconds in (("KNOCK", 0.1), ("DEAD", 0.15), ("STUCK", 0.4)):
        monkeypatch.setattr(chatgpt._Line, what, seconds)
    monkeypatch.setattr(chatgpt, "LET_GO", 0.05)
    world.openai.soonest, world.openai.pace, world.openai.slow = 0, 0.001, 0.02
    a = await world.signed_in()
    b = await brain_of(world, a, warm_up=rng.random() < 0.5)
    o, asked, n = world.openai, [], 0
    for _ in range(30):
        await asyncio.sleep(rng.choice((0, 0, 0.01, 0.06)))
        match rng.randrange(9):
            case 0:
                for ws in list(o.live):
                    await ws.close()
            case 1 if b._line:
                b._line._heard -= 3600
            case 2:
                older(a, 3600)
            case 3:
                if a._renewing:                         # one that expires on its way to us has never been a good one
                    await asyncio.wait([a._renewing])
                o.expire()
                older(a, 3500)
            case 4:
                o.sockets = rng.choice((True, 403))
                a.plain_until = 0.0
        o.answers = [rng.choice(("done", "click 1 2\nlook", "wait 1\n" * 60, "", {"mute": True}, {"dead": True}, {"text": "done", "late": 0.2},
                                 {"text": "click 1 2\nty", "cut": True}, {"events": [{"type": "response.refusal.delta", "delta": "no"}, END]},
                                 {"status": 503, "body": {"error": {"code": "server_is_overloaded"}}},
                                 {"text": "say", "fail": {"code": "subscription_sharing_usage_limit_exceeded"}}))]
        jobs = []
        for _ in range(3 if rng.random() < 0.15 else 1):        # three at the same moment: the newest ends the others
            n += 1
            jobs.append((n, asyncio.create_task(heard(b, f"question {n}", PICTURE))))
        if rng.random() < 0.4:
            await asyncio.sleep(rng.random() * 0.1)
            await b.interrupt() if rng.random() < 0.5 else jobs[-1][1].cancel()
        for number, job in jobs:
            try:
                asked.append((number, await asyncio.wait_for(job, 5)))
            except asyncio.CancelledError:
                pass
            except BrainError as e:
                assert e.code in ("network", "overloaded", "limit", "refused")
    o.answers, o.sockets, a.plain_until = [], True, 0.0
    assert await heard(b, "the last one") == "done\n"
    b._hang_up()
    assert await heard(b, "once more") == "done\n"
    items = o.requests[-1][1]["input"]
    said = [int(i["content"][0]["text"].split()[1]) for i in items if i["role"] == "user" and "question" in i["content"][0]["text"]]
    assert said == sorted(set(said)) and {n for n, text in asked if text} <= set(said) and items[0]["role"] == "developer"
    assert chatgpt._pictures(items) <= 3
    await b.close()
    left = [t.get_name() for t in asyncio.all_tasks() if t.get_name().startswith("chatgpt") and not t.done()]
    assert set(left) <= {"chatgpt-stay"}


async def test_a_refusal_that_is_told_only_in_its_own_events(world):
    """On this route the end of an answer may come without the answer itself."""
    b = await brain_of(world)
    end = {"type": "response.completed", "response": {"id": "resp_1", "output": [], "usage": {"input_tokens": 5}}}
    world.openai.answers = [{"events": [{"type": "response.refusal.delta", "delta": "I can't "}, {"type": "response.refusal.delta", "delta": "do that."}, end]},
                            {"events": [{"type": "response.output_text.delta", "delta": "click 1 2 \"A\"\nclick 9"},
                                        {"type": "response.refusal.done", "refusal": "No."}, end]}]
    with pytest.raises(BrainError) as e:
        await heard(b, "go")
    assert e.value.code == "refused" and "I can't do that." in str(e.value) and len(world.openai.requests) == 1
    with pytest.raises(BrainError) as e:                        # so that nobody carries out "click 9"
        await heard(b, "go on")
    assert e.value.code == "refused"


async def test_an_answer_that_is_cut_short_is_no_answer(world):
    """Otherwise its last line would be carried out: click 910 6 instead of click 910 640."""
    b = await brain_of(world)
    world.openai.answers = [{"events": [{"type": "response.output_text.delta", "delta": "click 100 200 \"A\"\nclick 910 6"},
                                        {"type": "response.incomplete", "response": {"id": "r", "incomplete_details": {"reason": "max_output_tokens"}}}]}]
    got = []
    with pytest.raises(BrainError) as e:
        async for p in b.ask("go"):
            got.append(p)
    assert e.value.code == "unknown" and "".join(got).endswith("910 6") and len(world.openai.requests) == 1


async def test_an_answer_without_a_word(world):
    b = await brain_of(world)
    world.openai.answers = ["", "done"]
    assert await heard(b, "go", PICTURE) == "" and await heard(b, "again") == "done" and b.healthy and world.openai.lines == 1


@pytest.mark.parametrize("sockets", [True, 403])
async def test_three_questions_at_once(world, sockets):
    """Only the newest gets an answer, and never a piece of somebody else's."""
    world.openai.sockets, world.openai.pace = sockets, 0.01
    b = await brain_of(world)
    world.openai.answers = ["A " * 200, "B " * 20, "C " * 20]
    first = asyncio.create_task(heard(b, "one"))
    await until(lambda: world.openai.requests)
    second, third = asyncio.create_task(heard(b, "two")), asyncio.create_task(heard(b, "three"))
    one, two, three = await asyncio.wait_for(asyncio.gather(first, second, third), 10)
    assert set(one) <= set("A ") and two == "" and three == "B " * 20 and len(world.openai.requests) == 2


async def test_stopped_while_it_still_waits_for_the_line(world):
    """Before the first word there is the warm-up, and there is the last answer that is just ending. Stop is stop."""
    world.openai.first = 0.6
    b = await brain_of(world, warm_up=True)
    job = asyncio.create_task(heard(b, "never sent"))
    await until(lambda: world.openai.requests)
    await b.interrupt()
    assert await job == "" and world.openai.lines == 1 and b.usage.pictures == 0
    world.openai.first, world.openai.pace, world.openai.answers = 0, 0.02, ["x " * 500, "done"]
    n = len(world.openai.requests)
    got = []

    async def long():
        async for p in b.ask("long"):
            got.append(p)
    old = asyncio.create_task(long())
    await until(lambda: got)
    waiting = asyncio.create_task(heard(b, "never sent either"))
    await asyncio.sleep(0.1)
    await b.interrupt()
    await old
    assert await waiting == "" and got[0].startswith("x") and len(world.openai.requests) == n + 1
    assert await heard(b, "and now") == "done"
    assert not any("never" in str(q["input"]) for _, q, _, _ in world.openai.requests)


async def silent(world) -> tuple[asyncio.AbstractServer, str]:
    """Takes every connection and never says a word."""
    async def take(reader, writer):
        while await reader.read(65536):
            pass
        writer.close()
    s = await asyncio.start_server(take, "127.0.0.1", 0)
    return s, f"ws://127.0.0.1:{s.sockets[0].getsockname()[1]}/v1/responses"


async def test_the_wish_for_a_websocket_is_never_answered(world, monkeypatch):
    """Some that stand in between do that. It must end, and HTTP has to take over."""
    monkeypatch.setattr(chatgpt, "HANDSHAKE", 0.3)
    a = await world.signed_in()
    s, nowhere = await silent(world)
    real = a.http.ws_connect
    monkeypatch.setattr(a.http, "ws_connect", lambda url, **more: real(nowhere, **more))
    b = await brain_of(world, a)
    assert await asyncio.wait_for(heard(b, "first", PICTURE), 5) == "done\n" and {k for k, *_ in world.openai.requests} == {"http"}
    s.close()


async def test_a_line_that_opens_but_lets_nothing_pass(world, monkeypatch):
    monkeypatch.setattr(chatgpt._Line, "KNOCK", 0.2)
    monkeypatch.setattr(chatgpt._Line, "DEAD", 0.3)
    b = await brain_of(world)
    world.openai.answers = [{"dead": True}, {"dead": True}, "done"]
    assert await asyncio.wait_for(heard(b, "first"), 10) == "done" and [k for k, *_ in world.openai.requests] == ["ws", "ws", "http"]


async def test_much_thai_over_http(world):
    """The gateway counts bytes, and a Thai letter has three."""
    world.openai.sockets = 403
    b = await brain_of(world)
    for _ in range(5):
        assert await heard(b, "ทดสอบ" * 2600, b"\xff\xd8\xff" + bytes(225_000)) == "done\n"
    assert max(size for *_, size in world.openai.requests) < 1 << 20


async def test_an_answer_torn_apart_at_every_byte(world):
    """HTTP: pieces end in the middle of a Thai letter, of a line, of a pair of CR and LF, and there are comments in between."""
    from aiohttp import web
    text = 'click 512 304 "ช่องค้นหา 😀"\ntype "สวัสดีครับ"\n'
    lines = [": keep-alive", ""]
    for i in range(0, len(text), 3):
        lines += ["event: response.output_text.delta", "data: " + json.dumps({"type": "response.output_text.delta", "delta": text[i:i + 3]}, ensure_ascii=False), ""]
    lines += ["data:" + json.dumps({"type": "response.completed", "response": {"id": "r", "output": [], "usage": None}}), "", ""]

    async def answer(r):
        await r.read()
        out = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await out.prepare(r)
        for x in "\r\n".join(lines).encode():
            await out.write(bytes([x]))
        return out
    app = web.Application()
    app.router.add_post("/v1/responses", answer)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    a = await world.signed_in()
    a.places = Places(world.url, f"http://127.0.0.1:{runner.addresses[0][1]}/v1")
    assert "".join([p async for p in ask(a, [("user", "x")])]) == text
    await runner.cleanup()


@pytest.mark.parametrize("status, page", [(403, "<html>Sorry, you have been blocked</html>"), (200, "<html>Welcome to the hotel</html>"), (302, "")])
async def test_a_page_of_somebody_in_between_says_nothing_about_the_account(world, status, page):
    """github.com/anomalyco/opencode/issues/69700: a VPN got a 403 at the last step of the sign-in. Nobody has to buy a plan for that."""
    world.openai.token_trouble = [(status, page)]
    a = world.account()
    with pytest.raises(BrainError) as e:
        await a.sign_in()
    assert e.value.code == "network"
    await a.sign_in()
    world.openai.answers = [{"status": 403, "body": page or "<html>"}]
    with pytest.raises(BrainError) as e:
        async for _ in ask(a, [("user", "x")]):
            pass
    assert e.value.code == "network" and a.signed_in


@pytest.mark.parametrize("status", [400, 401])
async def test_chatgpt_no_longer_knows_our_registration(world, status):
    """Then the next try has to make a new one, and not go on with the dead one for ever."""
    a = await world.signed_in()
    world.openai.token_trouble = [(status, {"error": "invalid_client"})]
    with pytest.raises(BrainError) as e:
        await a.sign_in()
    assert e.value.code == "signed_out" and set(world.file) == {"host"}
    await a.sign_in()
    assert world.openai.asked[-1]["client_id"] == "dynamic_agent_client" and a.signed_in


async def test_a_young_token_is_turned_down_after_a_change_of_the_plan(world):
    """github.com/anomalyco/opencode/issues/74578: 401 token_expired for half an hour. It cannot be renewed yet; one click helps."""
    a = await world.signed_in()
    b = await brain_of(world, a)
    world.openai.answers = [{"status": 401, "body": {"error": {"code": "token_expired", "message": "Provided authentication token is expired."}}}]
    with pytest.raises(BrainError) as e:
        await heard(b, "go")
    assert e.value.code == "signed_out" and a.signed_in and len(world.openai.granted) == 1
    await a.sign_in()
    assert await heard(b, "go") == "done\n"


async def test_a_401_without_a_word_signs_nobody_out_by_accident(world, monkeypatch):
    monkeypatch.setattr(chatgpt, "DOUBT", 0.01)
    a = await world.signed_in()
    b = await brain_of(world, a)
    world.openai.sockets = [401]
    assert await heard(b, "go") == "done\n" and len(world.openai.granted) == 1 and world.openai.lines == 1
    b._hang_up()
    world.openai.sockets = [401]                                # another day
    assert await heard(b, "go") == "done\n" and len(world.openai.granted) == 1
    b._hang_up()
    world.openai.sockets = 401
    with pytest.raises(BrainError) as e:                        # but whom they have thrown out in ChatGPT hears of it
        await heard(b, "go")
    assert e.value.code == "signed_out" and a.signed_in and len(world.openai.granted) == 1


@pytest.mark.parametrize("kept", [{"access": "x"}, {"access": "x", "refresh": "y", "client": 7, "ends": "soon", "renew": None}, {"access": 5}])
async def test_half_a_sign_in_in_the_file_is_none(world, kept):
    world.file = kept
    a = world.account()
    with pytest.raises(BrainError) as e:
        await a.token()
    assert e.value.code == "signed_out" and not a.signed_in
    await a.sign_in()
    assert await a.token()


# ---------------------------------------------------------------- two processes with one sign-in


def two(world, tmp_path) -> tuple[Account, Account]:
    """Each has its own copy in memory and shares only the file, like two processes."""
    kept = KeptFile(tmp_path / "chatgpt.json")
    return tuple(world.account(kept=kept.load(), save=kept.save, file=kept) for _ in range(2))


async def test_two_processes_renew_at_the_same_moment(world, tmp_path):
    """A used token ends the sign-in, so the second has to wait and take what the first one got."""
    world.openai.soonest = 0
    await two(world, tmp_path)[0].sign_in()
    a, b = two(world, tmp_path)
    a.kept["ends"] = b.kept["ends"] = 0
    n = len(world.openai.granted)
    one, other = await asyncio.gather(a.token(), b.token())
    assert one == other and len(world.openai.granted) == n + 1 and a.kept["refresh"] == b.kept["refresh"]


async def test_another_process_has_renewed_signed_out_and_signed_in(world, tmp_path):
    world.openai.soonest = 0
    await two(world, tmp_path)[0].sign_in()
    a, b = two(world, tmp_path)
    a.kept["ends"] = 0
    new = await a.token()
    b.kept["ends"] = 0
    n = len(world.openai.granted)
    assert await b.token() == new and len(world.openai.granted) == n        # not renewed once more
    assert await b.sign_out()
    a.kept["ends"] = 0
    with pytest.raises(BrainError) as e:
        await a.token()
    assert e.value.code == "signed_out" and len(world.openai.granted) == n
    await b.sign_in()                                                       # in the settings window, say
    assert await a.token() == await b.token()


async def test_signing_out_ends_the_token_of_the_other_process(world, tmp_path):
    """Its older one is used up: to revoke that would be answered with yes, and the sign-in would live on for 30 days."""
    world.openai.soonest = 0
    await two(world, tmp_path)[0].sign_in()
    a, b = two(world, tmp_path)
    a.kept["ends"] = 0
    await a.token()
    assert await b.sign_out()
    with pytest.raises(BrainError) as e:                                    # OpenAI does not know it any more
        await world.account(kept={**a.kept, "ends": 0}, save=lambda r: None).token()
    assert e.value.code == "signed_out"


async def test_what_could_not_be_written_is_newer_than_the_file(world, tmp_path):
    world.openai.soonest = 0
    await two(world, tmp_path)[0].sign_in()
    a, _ = two(world, tmp_path)
    save, a._save = a._save, lambda r: (_ for _ in ()).throw(OSError(28, "no space"))
    for _ in range(2):                                                      # the second time the file still has the used one
        a.kept["ends"] = 0
        await a.token()
    a._save = save
    a.kept["ends"] = 0
    await a.token()
    assert a._file.load()["refresh"] == a.kept["refresh"]


async def test_nobody_may_listen_on_this_computer(world, monkeypatch):
    async def start(self):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(chatgpt.web.TCPSite, "start", start)
    with pytest.raises(BrainError) as e:
        await world.account().sign_in()
    assert e.value.code == "unknown" and "127.0.0.1" in str(e.value)


async def test_no_browser_and_a_browser_that_never_comes_back(world):
    """webbrowser says False or raises, or the person closes the page: the address was shown, and Cancel ends it at once."""
    for browse in (lambda a: False, lambda a: (_ for _ in ()).throw(OSError("no browser"))):
        shown, a = [], world.account(browse=browse)
        job = asyncio.create_task(a.sign_in(shown.append))
        await until(lambda: shown)
        await asyncio.sleep(0.05)
        assert not job.done()
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
        port = int(parse_qs(urlsplit(shown[0]).query)["redirect_uri"][0].split(":")[2].split("/")[0])
        with pytest.raises(OSError):                                        # the door is closed again
            await asyncio.open_connection("127.0.0.1", port)
