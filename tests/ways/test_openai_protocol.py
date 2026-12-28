"""The sessions with an API key, against a stand-in that speaks both protocols. No key, no network."""
from __future__ import annotations

import asyncio
import datetime
import json
import socket
import ssl
import sys
import time
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import pytest

from khubin.core.ways import openai_protocol as O
from khubin.core.ways import net
from khubin.core.ways.openai_protocol import GONE, HOME, KNOWN, OPENAI, OpenAIBrain, ServiceError, check, explain, price, service_for
from tests.pace import SLOW
from tests.ways.fake_openai import Answer, StandIn, Trouble
from khubin.core.actions import LineReader, parse_line
from khubin.core.brain import BrainError
from khubin import host
from khubin.core.mind import Mind
from khubin.core.texts import TEXTS
from khubin.core.ways.purse import Purse
from khubin.host import linux, mac

pytestmark = pytest.mark.asyncio
PIC = b"\xff\xd8\xffpicture"
BOTH = pytest.mark.parametrize("speaks", ["responses", "chat"])


@pytest.fixture(autouse=True)
def nothing_learned():
    O._learned.clear()


def brain(server: StandIn, speaks: str = "responses", *, warm_up=False, key="sk-test", model="gpt-6.2-sol", **more) -> OpenAIBrain:
    service = replace(OPENAI if speaks == "responses" else KNOWN["api.openai.com"], base=server.address, speaks=speaks, **more.pop("service", {}))
    return OpenAIBrain("You are Khubin.", model, key, service=service, warm_up=warm_up, **more)


async def collect(b, text="REQUEST (typed): go", pictures=(PIC,)) -> str:
    return "".join([p async for p in b.ask(text, pictures)])


async def failing(b, *a) -> ServiceError:
    with pytest.raises(ServiceError) as e:
        async with asyncio.timeout(10):
            await collect(b, *a)
    return e.value


# ---------------------------------------------------------------- an ordinary conversation


@BOTH
async def test_an_answer_comes_piece_by_piece_and_becomes_part_of_the_conversation(speaks):
    async with StandIn(['click 512 304 "ค้นหา"\nlook\n', 'done "เสร็จแล้วครับ"\n']) as s:
        b = brain(s, speaks)
        await b.start()
        pieces = [p async for p in b.ask("REQUEST (typed): ค้นหา", [PIC])]
        assert "".join(pieces) == 'click 512 304 "ค้นหา"\nlook\n' and len(pieces) > 3
        assert await collect(b, "RESULT: all 2 lines were carried out.") == 'done "เสร็จแล้วครับ"\n'
        first, second = [a.body for a in s.asked]
        said = second["input" if speaks == "responses" else "messages"]
        assert [m["role"] for m in said] == ["developer" if speaks == "responses" else "system", "user", "assistant", "user"]
        assert said[:2] == first["input" if speaks == "responses" else "messages"], "the beginning must stay the same, or the cache is of no use"
        assert said[2]["content"] == 'click 512 304 "ค้นหา"\nlook\n'
        assert b.usage.pictures == 2 and b.usage.tokens > 2800 and b.healthy
        assert s.lines == 1, "the second question must use the open connection"
        await b.close()
        assert not b.healthy


async def test_what_openai_is_told():
    async with StandIn() as s:
        b = brain(s, effort="low", tier="fast")
        await b.start()
        await collect(b)
        r = s.asked[0].body
        assert r["store"] is False, "otherwise every picture of the screen is kept for 30 days"
        assert r["stream"] is True and r["reasoning"] == {"effort": "low"} and r["service_tier"] == "fast"
        system, user = r["input"]
        assert system["content"][0] == {"type": "input_text", "text": "You are Khubin.", "prompt_cache_breakpoint": {"mode": "explicit"}}
        text, picture = user["content"]
        assert text["type"] == "input_text" and picture["type"] == "input_image" and picture["detail"] == "original"
        assert picture["image_url"].startswith("data:image/jpeg;base64,/9j") and "instructions" not in r
        assert s.asked[0].headers["Authorization"] == "Bearer sk-test"
        assert r["image"] == {"context_compression": "disabled"}, "nobody shall make the pictures coarser behind our back"
        await b.close()


@pytest.mark.skipif(not O.zstd, reason="needs Python 3.14 or backports.zstd")
async def test_questions_travel_packed():
    async with StandIn(["look\n", Trouble(400, {"error": {"message": "Invalid zstd data.", "type": "invalid_request_error", "code": None, "param": None}}), "look\n"]) as s:
        b = brain(s)
        await b.start()
        assert await collect(b, "ค้นหา") == "look\n"
        a = s.asked[0]
        assert a.headers["Content-Encoding"] == "zstd" and int(a.headers["Content-Length"]) < 0.8 * a.bytes
        assert a.body["input"][1]["content"][0]["text"] == "ค้นหา"
        assert await collect(b) == "look\n", "when a proxy or the service cannot do anything with it, then without"
        assert "Content-Encoding" not in s.asked[2].headers
        await b.close()


async def test_what_other_services_are_told():
    async with StandIn(key="") as s:
        b = OpenAIBrain("sys", "some/model", "k", service=replace(KNOWN["openrouter.ai"], base=s.address), warm_up=False)
        await b.start()
        await collect(b)
        r = s.asked[0].body
        assert r["messages"][0] == {"role": "system", "content": "sys"}
        assert r["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,") and "detail" not in r["messages"][1]["content"][1]["image_url"]
        assert r["reasoning"] == {"effort": "none", "exclude": True} and r["provider"]["data_collection"] == "deny" and r["session_id"]
        assert r["provider"]["ignore"] == ["azure"], "it makes pictures smaller, and then every place is wrong"
        assert r["max_tokens"] and "store" not in r and "max_completion_tokens" not in r
        await b.close()


async def test_a_message_without_picture_is_plain_text_for_simple_servers():
    async with StandIn() as s:
        b = brain(s, "chat")
        await b.start()
        await collect(b, "hello", ())
        assert s.asked[0].body["messages"][1] == {"role": "user", "content": "hello"}
        await b.close()


# ---------------------------------------------------------------- the stream


@BOTH
@pytest.mark.parametrize("torn", [1, 2, 7, 50])
@pytest.mark.parametrize("crlf", [False, True])
async def test_the_stream_may_be_torn_apart_anywhere(speaks, torn, crlf):
    text = 'type "สวัสดีครับ 👋 กำลังไป"\nkey enter "ส่งข้อความถึงอนันต์"\n'
    async with StandIn([Answer(text, torn=torn, crlf=crlf, size=5)]) as s:
        b = brain(s, speaks)
        await b.start()
        assert await collect(b) == text
        await b.close()


async def test_a_second_message_begins_on_a_new_line():
    async with StandIn([Answer('click 1 2 "a"', second='click 3 4 "b"\n', phase="commentary"), "done\n"]) as s:
        b = brain(s)
        await b.start()
        assert await collect(b) == 'click 1 2 "a"\nclick 3 4 "b"\n'
        await collect(b)
        assert s.asked[1].body["input"][2]["phase"] == "commentary", "OpenAI wants its mark back"
        await b.close()


@pytest.mark.parametrize("wrote,heard", [
    ("<think>click 1 1 \"no\"\nhm</think>\nclick 5 6 \"yes\"\n", 'click 5 6 "yes"\n'),
    ("```text\nclick 5 6 \"yes\"\nlook\n```\n", 'click 5 6 "yes"\nlook\n'),
    ("```\nlook\n```", "look\n"),
    ("  <think></think>look", "look"),
    ("click 5 6 \"a ``` b <think> c\"\n", 'click 5 6 "a ``` b <think> c"\n'),
    ("<b>not thinking</b>\nlook\n", "<b>not thinking</b>\nlook\n"),
])
@pytest.mark.parametrize("size", [1, 3, 100])
async def test_thinking_and_code_blocks_never_reach_the_reader(wrote, heard, size):
    async with StandIn([Answer(wrote, size=size)]) as s:
        b = brain(s, "chat")
        await b.start()
        assert await collect(b) == heard
        await b.close()


async def test_thinking_beside_the_text_and_text_in_lists():
    async with StandIn([Answer("look\n", thinking='click 1 1 "no"\n', as_list=True)]) as s:
        b = brain(s, "chat")
        await b.start()
        assert await collect(b) == "look\n"
        await b.close()


async def test_a_server_that_cannot_stream():
    async with StandIn([Answer("look\n", whole=True)]) as s:
        b = brain(s, "chat")
        await b.start()
        assert await collect(b) == "look\n"
        await b.close()


# ---------------------------------------------------------------- stopping


@BOTH
async def test_interrupt_hangs_up_at_once_and_keeps_what_was_said(speaks):
    async with StandIn([Answer('click 1 2 "a"\n' * 500, each=0.01, size=14), "done\n"]) as s:
        b = brain(s, speaks)
        await b.start()
        got = []

        async def read():
            async for p in b.ask("first", [PIC]):
                got.append(p)

        r = asyncio.create_task(read())
        while len(got) < 5:
            await asyncio.sleep(0.005)
        t0 = time.monotonic()
        await b.interrupt()
        await asyncio.wait_for(r, 1)
        assert time.monotonic() - t0 < 0.05 * SLOW, "ends without error, and at once"
        n = len(got)
        while s.asked[0].gone is None:
            assert time.monotonic() - t0 < 1, "the service goes on writing, and the person pays"
            await asyncio.sleep(0.005)
        assert len(got) == n and s.asked[0].wrote < 60
        assert await collect(b, "second") == "done\n"
        said = s.asked[1].body["input" if speaks == "responses" else "messages"]
        assert said[2] == {"role": "assistant", "content": "".join(got)} | ({"phase": "final_answer"} if speaks == "responses" else {})
        assert b.usage.guessed and b.usage.pictures == 2
        await b.close()


@BOTH
@pytest.mark.parametrize("silent", ["late", "first"])
async def test_a_question_without_any_answer_is_forgotten(speaks, silent):
    async with StandIn([Answer(**{silent: 5}), "done\n"]) as s:
        b = brain(s, speaks)
        await b.start()
        r = asyncio.create_task(collect(b, "first"))
        while not s.asked:
            await asyncio.sleep(0.005)
        await b.interrupt()
        assert await r == ""
        await asyncio.sleep(0.03)
        assert s.asked[0].gone, "the service must hear of it, even before it has said a word"
        await collect(b, "first again")
        said = s.asked[1].body["input" if speaks == "responses" else "messages"]
        assert [m["role"] for m in said][1:] == ["user"], "two questions in a row confuse simple servers, and the picture would be old"
        await b.close()


async def test_whoever_goes_away_ends_the_answer():
    async with StandIn([Answer("look\n" * 500, each=0.01), Answer(first=30), "done\n"]) as s:
        b = brain(s)
        await b.start()
        async for _ in b.ask("one"):
            break                                       # the reader has had enough
        r = asyncio.create_task(collect(b, "two"))      # and asks something else at once
        await asyncio.sleep(0.05)
        r.cancel()
        with pytest.raises(asyncio.CancelledError):
            await r
        assert await collect(b, "three") == "done\n"
        await asyncio.sleep(0.05)
        assert s.asked[0].gone and s.asked[1].gone
        await b.close()


async def test_close_ends_everything():
    async with StandIn([Answer(first=30)]) as s:
        b = brain(s, warm_up=True)
        await b.start()
        r = asyncio.create_task(collect(b))
        await asyncio.sleep(0.05)
        await asyncio.wait_for(b.close(), 1)
        assert await asyncio.wait_for(r, 1) == ""
        with pytest.raises(BrainError):
            await collect(b)
        me = asyncio.current_task()
        assert not [t for t in asyncio.all_tasks() if t is not me and t.get_name().startswith("brain")]


# ---------------------------------------------------------------- when something is wrong

OPENAI_SAYS = {
    "wrong key": (401, {"message": "Incorrect API key provided: sk-abc.", "type": "invalid_request_error", "param": None, "code": "invalid_api_key"}, "bad_key", "key"),
    "no right": (403, {"message": "You have insufficient permissions for this operation. Missing scopes: api.responses.write.", "type": "invalid_request_error", "param": None, "code": None}, "bad_key", "key"),
    "no credit": (429, {"message": "You have no credits left.", "type": "insufficient_quota", "param": None, "code": "credit_balance_exhausted"}, "limit", "credit"),
    "old no credit": (429, {"message": "You exceeded your current quota, please check your plan and billing details.", "type": "insufficient_quota", "param": None, "code": "insufficient_quota"}, "limit", "credit"),
    "own limit": (429, {"message": "Project spend limit reached.", "type": "insufficient_quota", "param": None, "code": "project_spend_limit_exceeded"}, "limit", "budget"),
    "their limit": (429, {"message": "Usage limit reached.", "type": "insufficient_quota", "param": None, "code": "organization_usage_limit_exceeded"}, "limit", "budget"),
    "country": (403, {"message": "Country, region, or territory not supported", "type": "request_forbidden", "param": None, "code": "unsupported_country_region_territory"}, "unknown", "region"),
    "no model": (404, {"message": "The model `gpt-9` does not exist or you do not have access to it.", "type": "invalid_request_error", "param": None, "code": "model_not_found"}, "unknown", "model"),
    "too long": (400, {"message": "Your input exceeds the context window of this model.", "type": "invalid_request_error", "param": "input", "code": "context_length_exceeded"}, "too_long", "size"),
    "policy": (400, {"message": "Invalid prompt: your prompt was flagged as potentially violating our usage policy.", "type": "invalid_request_error", "param": None, "code": "invalid_prompt"}, "refused", "policy"),
    "cyber": (400, {"message": "This request was blocked.", "type": "invalid_request_error", "param": None, "code": "cyber_policy"}, "refused", "policy"),
    "misaligned": (403, {"message": "This conversation was stopped.", "type": "invalid_request_error", "param": None, "code": "misalignment_policy_violation"}, "refused", "policy"),
    "overloaded": (503, {"message": "The model is overloaded.", "type": "service_unavailable_error", "param": None, "code": "server_is_overloaded"}, "overloaded", "server"),
    "broken": (500, {"message": "The server had an error while processing your request", "type": "server_error", "param": None, "code": None}, "overloaded", "server"),
}


@pytest.mark.parametrize("name", OPENAI_SAYS)
async def test_complaints_of_openai(name):
    status, error, code, about = OPENAI_SAYS[name]
    async with StandIn(lambda _: Trouble(status, {"error": error})) as s:
        b = brain(s)
        await b.start()
        e = await failing(b)
        assert (e.code, e.about) == (code, about) and error["message"][:20] in str(e)
        assert len(s.asked) == (3 if status >= 500 else 1), "only what may pass by itself is tried again"
        assert b.healthy and b.usage.pictures == 0
        await b.close()


OTHERS_SAY = {
    "OpenRouter: no credit": (402, {"error": {"code": 402, "message": "Insufficient credits. Add more using https://openrouter.ai/credits"}}, "limit", "credit"),
    "OpenRouter: too many at once": (402, {"error": {"code": 402, "message": "In-flight budget exhausted", "metadata": {"reason": "in_flight_budget_exhausted", "limit_source": "openrouter_in_flight_budget"}}}, "overloaded", "rate"),
    "OpenRouter: budget": (403, {"error": {"code": 403, "message": "Key limit exceeded", "metadata": {"limit_source": "openrouter_key_limit"}}}, "limit", "budget"),
    "OpenRouter: no pictures": (404, {"error": {"code": 404, "message": "No endpoints found that support image input"}}, "unknown", "pictures"),
    "OpenRouter: privacy": (404, {"error": {"code": 404, "message": "No endpoints found matching your data policy (Paid model training)."}}, "unknown", "privacy"),
    "OpenRouter: provider": (502, {"error": {"code": 502, "message": "Provider returned error", "metadata": {"error_type": "provider_unavailable"}}}, "overloaded", "server"),
    "OpenRouter: moderation": (403, {"error": {"code": 403, "message": "Input was flagged", "metadata": {"reasons": ["x"]}}}, "refused", "policy"),
    "xAI: wrong key": (400, {"code": "invalid-argument", "error": "Incorrect API key provided: xa***. You can obtain an API key from https://console.x.ai."}, "bad_key", "key"),
    "xAI: no credit": (403, {"code": "permission-denied", "error": "Your team has used all available credits."}, "limit", "credit"),
    "Mistral: wrong key": (401, {"detail": "Invalid API Key"}, "bad_key", "key"),
    "Mistral: no credit": (402, {"object": "error", "message": "Out of credits. Top up your balance to restore access.", "type": "x", "param": None, "code": "2308"}, "limit", "credit"),
    "Mistral: no model": (400, {"object": "error", "message": "Invalid model: nope", "type": "invalid_model", "param": None, "code": "1500"}, "unknown", "model"),
    "Groq: too big": (413, {"error": {"message": "Request too large for model x on tokens per minute (TPM): Limit 8000, Requested 9500", "type": "tokens", "code": "rate_limit_exceeded"}}, "too_long", "size"),
    "Groq: blind": (400, {"error": {"message": "messages[1].content must be a string", "type": "invalid_request_error"}}, "unknown", "pictures"),
    "Ollama: no model": (404, {"error": {"message": "model \"nope\" not found, try pulling it first", "type": "api_error", "param": None, "code": None}}, "unknown", "model"),
    "Ollama: proxy": (502, {"error": "upstream error"}, "overloaded", "server"),
    "vLLM: blind": (400, {"error": {"message": "Qwen3-8B is not a multimodal model", "type": "BadRequestError", "param": None, "code": 400}}, "unknown", "pictures"),
    "vLLM: too long": (400, {"object": "error", "message": "This model's maximum context length is 8192 tokens. However, you requested 9000 tokens.", "type": "BadRequestError", "code": 400}, "too_long", "size"),
    "LM Studio: nothing loaded": (400, {"error": "No models loaded. Please load a model in the developer page."}, "unknown", "model"),
    "OpenAI: too fast on a small account": (429, {"error": {"message": "Rate limit reached for gpt-6.1-terra in organization org-x on tokens per min (TPM): Limit 30000, Used 29000, Requested 5000. Please try again in 8s. "
                                            "You can increase your rate limit by adding a payment method to your account at https://platform.openai.com/account/billing.", "type": "tokens", "code": "rate_limit_exceeded"}}, "overloaded", "rate"),
    "OpenRouter: limit of the key": (403, {"error": {"code": 403, "message": "Key limit exceeded (total limit). Manage it using https://openrouter.ai/settings/keys"}}, "limit", "budget"),
    "Groq: too fast": (429, {"error": {"message": "Rate limit reached for model `qwen/qwen3.8-27b` in organization `org_x` service tier `on_demand` on tokens per minute (TPM): Limit 8000, Used 7500, Requested 4000. "
                             "Please try again in 26s. Need more tokens? Upgrade to Dev Tier today at https://console.groq.com/settings/billing", "type": "tokens", "code": "rate_limit_exceeded"}}, "overloaded", "rate"),
    "Groq: retired": (400, {"error": {"message": "The model `x` has been decommissioned and is no longer supported.", "type": "invalid_request_error", "code": "model_decommissioned"}}, "unknown", "model"),
    "Mistral: nothing paid yet": (402, {"object": "error", "message": "You need a subscription to access this API.", "type": "billing_no_api_budget_configured", "param": None, "code": "2314"}, "limit", "credit"),
    "Mistral: what is included is used up": (402, {"object": "error", "message": "API budget exhausted.", "type": "billing_api_budget_exhausted", "param": None, "code": "2303"}, "limit", "credit"),
    "Mistral: own limit": (402, {"object": "error", "message": "API key spending limit of 5 EUR reached.", "type": "billing_spend_limit_api_key", "param": None, "code": "2313"}, "limit", "budget"),
    "Mistral: full": (429, {"object": "error", "message": "Not enough capacity available for this request, please retry later.", "type": "backend_out_of_capacity", "param": None, "code": "3505"}, "overloaded", "rate"),
    "xAI: a new team": (403, {"code": "permission-denied", "error": "Your newly created team doesn't have any credits or licenses yet. You can purchase those on https://console.x.ai"}, "limit", "credit"),
    "DeepSeek: no model": (400, {"error": {"message": "The supported API model names are deepseek-v4-pro or deepseek-flash, but you passed deepseek.", "type": "invalid_request_error", "param": None, "code": "invalid_request_error"}}, "unknown", "model"),
    "DeepSeek: no model, in fewer words": (400, {"error": {"message": "Model Not Exist", "type": "invalid_request_error", "param": None, "code": "invalid_request_error"}}, "unknown", "model"),
    "GitHub: no model": (400, {"error": {"message": "The requested model is not supported.", "code": "model_not_supported", "param": "model", "type": "invalid_request_error"}}, "unknown", "model"),
    "Moonshot: no model": (404, {"error": {"message": "Not found the model kimi-x or Permission denied", "type": "resource_not_found_error"}}, "unknown", "model"),
    "Moonshot: not for this key": (403, {"error": {"message": "model \"kimi-x\" is not allowed by the model access policy bound to this API key", "type": "permission_denied_error"}}, "unknown", "model"),
    "Groq: not for this key": (403, {"error": {"message": "The model `x` is blocked at the organization level. Please have the org admin enable this model in the org settings.", "type": "permissions_error", "code": "model_permission_blocked_org"}}, "unknown", "model"),
    "LiteLLM: not for this key": (401, {"error": {"message": "key not allowed to access model. This key can only access models=['a']. Tried to access x", "type": "key_model_access_denied", "param": None, "code": "401"}}, "unknown", "model"),
    "New API: no model": (503, {"error": {"message": "No available channel for model x under group default (distributor)", "type": "new_api_error"}}, "unknown", "model"),
    "New API: no model, in Chinese": (503, {"error": {"message": "当前分组 default 下对于模型 x 无可用渠道", "type": "new_api_error"}}, "unknown", "model"),
    "no model, in Chinese": (400, {"error": {"message": "模型不存在，请检查模型代码。", "code": "1211"}}, "unknown", "model"),
    "OpenRouter: only somebody whom we leave out has it": (404, {"error": {"message": "No allowed providers are available for the selected model.", "code": 404}}, "unknown", "model"),
    "no model, says a list of the names": (422, {"detail": [{"type": "enum", "loc": ["body", "model"], "msg": "Input should be 'a' or 'b'", "input": "x"}]}, "unknown", "model"),
    "no model, says only which field it is": (400, {"error": {"message": "Not one of ours.", "type": "invalid_request_error", "param": "model", "code": None}}, "unknown", "model"),
    "unsupported model": (400, {"error": {"message": "Unsupported model: x", "type": "invalid_request_error"}}, "unknown", "model"),
    "a retired model": (404, {"error": "The model x was deprecated and is no longer accessible."}, "unknown", "model"),
    "the model is there, but a wish of ours is not": (400, {"error": {"message": "Switching off the thinking with this model is not supported.", "type": "invalid_request_error"}}, "unknown", "request"),
    "the key may look into the list, but not ask": (403, {"error": {"message": "You have insufficient permissions for this operation. Missing scopes: model.request.", "type": "invalid_request_error"}}, "bad_key", "key"),
    "a wrong address, where the list of models was looked for": (404, {"message": "The route v1/models could not be found."}, "unknown", "address"),
    "a page about models at a wrong address": (404, "<!DOCTYPE html><title>Not found</title><p>Every model of the season", "unknown", "address"),
    "the model is there, but blind": (400, {"error": {"message": "This model is not supported with images.", "type": "invalid_request_error"}}, "unknown", "pictures"),
    "a page of a firewall": (403, "<html><body><h1>Blocked by your organisation</h1></body></html>", "network", "line"),
    "a page of Cloudflare": (522, "<!DOCTYPE html><title>522: Connection timed out</title>", "overloaded", "server"),
    "a wrong address": (404, "<html>404 page not found</html>", "unknown", "address"),
}


@pytest.mark.parametrize("name", OTHERS_SAY)
async def test_complaints_of_other_services(name):
    status, body, code, about = OTHERS_SAY[name]
    e = explain(status, body if isinstance(body, str) else json.dumps(body))
    assert (e.code, e.about) == (code, about), str(e)


async def test_what_only_the_headers_say():
    busy, slow = '{"error": {"code": "server_is_overloaded", "message": "x"}}', '{"message": "Rate limit exceeded", "type": "rate_limited", "code": "1300"}'
    assert explain(503, busy).wait and explain(503, busy, {"x-should-retry": "false"}).wait is None
    assert explain(429, slow, {"x-ratelimit-limit-req-minute": "60"}).about == "rate"
    assert explain(429, slow, {"x-ratelimit-limit-req-minute": "0"}).about == "credit", "Mistral, before anybody has paid: that does not pass by itself"


@pytest.mark.parametrize("after", ["nan", "inf", "-inf", "1e999", "-5", "1" + "0" * 400, "soon", "Fri, 31 Dec 99999 23:59:59 GMT"])
@pytest.mark.parametrize("field", ["retry-after", "retry-after-ms"])
async def test_a_wait_that_makes_no_sense_is_none(field, after):
    for body in ('{"message": "Rate limit exceeded"}', '{"error": {"code": "spend_limit"}}'):
        e = explain(429, body, {field: after})
        assert (e.about, e.wait) in (("rate", 1.0), ("budget", None)) and (e.resets_at or 0) < time.time() + 60


@pytest.mark.parametrize("body", ["<" * 60_000, "< a" * 20_000, json.dumps({"error": {"message": "x", "metadata": {"raw": "<" * 60_000}}}),
                                  '{"error":{"metadata":{"raw":' * 600 + '"' + "x" * 200_000 + '"' + "}}}" * 600, json.dumps({"error": {"code": "image " * 100_000}})])
async def test_no_complaint_keeps_us_busy(body):
    """While we read it nobody hears a stop. The first one took a second and a half, and a megabyte of it six minutes."""
    t = time.monotonic()
    e = explain(400, body)
    assert time.monotonic() - t < 0.3 * SLOW and len(str(e)) < 2000


async def test_a_short_wait_is_waited_for_and_a_long_one_is_not():
    busy = {"error": {"message": "Rate limit reached for gpt-6.2-sol", "type": "tokens", "param": None, "code": "rate_limit_exceeded"}}
    async with StandIn([Trouble(429, busy, {"retry-after-ms": "80"}), "look\n", Trouble(429, busy, {"retry-after": "56"}), Trouble(429, busy, {"x-should-retry": "false"})]) as s:
        b = brain(s)
        await b.start()
        t0 = time.monotonic()
        assert await collect(b) == "look\n" and 0.08 <= time.monotonic() - t0 < 0.5
        t0 = time.monotonic()
        e = await failing(b)
        assert (e.code, e.about) == ("overloaded", "rate") and time.monotonic() - t0 < 0.3 and 50 < e.resets_at - time.time() < 60
        assert (await failing(b)).about == "rate" and len(s.asked) == 4
        await b.close()


@BOTH
@pytest.mark.parametrize("end,code,about", [("incomplete", "unknown", "size"), ("content_filter", "refused", "policy"), ("failed", "overloaded", "server"),
                                            ("error", "overloaded", "server"), ("drop", "network", "line"), ("silent_end", "network", "line")])
async def test_trouble_in_the_middle_of_an_answer(speaks, end, code, about):
    """What came before was carried out already: nothing may be asked a second time, and half a line must not count."""
    async with StandIn([Answer('click 1 2 "a"\nclick 910 6', end=end)]) as s:
        b, got = brain(s, speaks), []
        await b.start()
        with pytest.raises(ServiceError) as e:
            async for p in b.ask("go", [PIC]):
                got.append(p)
        assert (e.value.code, e.value.about) == (code, about) and len(s.asked) == 1
        assert "".join(got).startswith('click 1 2 "a"\n')
        await b.close()


@BOTH
@pytest.mark.parametrize("end", ["failed", "error", "drop", "silent_end"])
async def test_trouble_before_the_first_word_is_tried_again(speaks, end):
    async with StandIn([Answer("", end=end), "look\n"]) as s:
        b = brain(s, speaks)
        await b.start()
        assert await collect(b) == "look\n" and len(s.asked) == 2
        await b.close()


@BOTH
async def test_a_refusal(speaks):
    async with StandIn([Answer(refusal="I can't help with that.")]) as s:
        b = brain(s, speaks)
        await b.start()
        e = await failing(b)
        assert e.code == "refused" and "can't help" in str(e)
        await b.close()


async def test_nobody_there():
    async with StandIn() as s:
        gone = s.address
    b = OpenAIBrain("s", "m", service=service_for(gone), warm_up=False)
    await b.start()
    e = await failing(b)
    assert (e.code, e.about) == ("network", "not_running")
    await b.close()
    b = OpenAIBrain("s", "m", "k", service=replace(OPENAI, base="https://no-such-host.invalid/v1"), warm_up=False)
    await b.start()
    e = await failing(b)
    assert (e.code, e.about) == ("network", "line")
    await b.close()


async def test_no_sign_of_life():
    async def deaf(_r, w):
        await asyncio.sleep(30)

    server = await asyncio.start_server(deaf, "127.0.0.1", 0)
    b = OpenAIBrain("s", "m", "k", service=replace(OPENAI, base=f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1", patience=0.2), warm_up=False)
    await b.start()
    e = await failing(b)
    assert (e.code, e.about) == ("network", "line")
    await b.close()
    server.close()


@BOTH
async def test_a_line_that_goes_dead_in_the_middle_of_an_answer(speaks, monkeypatch):
    """The laptop leaves the room, or the wireless network goes away: no byte comes any more, and no end either."""
    monkeypatch.setattr(O, "SILENCE", 0.2)
    async with StandIn([Answer("look\nclick 5", end="hang")]) as s:
        b = brain(s, speaks, service={"patience": 0.2})
        await b.start()
        heard = []
        with pytest.raises(ServiceError) as e:
            async with asyncio.timeout(5):
                async for p in b.ask("go", [PIC]):
                    heard.append(p)
        assert (e.value.code, e.value.about) == ("network", "line") and "".join(heard) == "look\nclick 5" and len(s.asked) == 1
        await asyncio.sleep(0.1)
        assert s.asked[0].gone
        await b.close()


async def test_a_password_in_an_address_is_neither_shown_nor_logged():
    for address in ("http://me:se@cret@127.0.0.1:1/v1", "http://me:se@cret@nobody-has-this-name.invalid.local/v1"):
        with pytest.raises(ServiceError) as e:
            await check(service_for(address))
        assert e.value.says and "cret" not in str(e.value) + str(e.value.says) + str(e.value.fix)


async def test_a_computer_at_home_that_is_switched_off():
    e = O._line_error(aiohttp.ConnectionTimeoutError("Connection timeout to host http://192.168.1.20:11434"), service_for("192.168.1.20:11434"))
    assert (e.code, e.about) == ("network", "not_running")


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux leaves a caller waiting when too many are at the door")
async def test_the_settings_say_so_too_and_do_not_speak_of_the_internet(monkeypatch):
    monkeypatch.setattr(O, "CONNECT", 0.2)
    with socket.create_server(("127.0.0.1", 0), backlog=0) as door, socket.create_connection(door.getsockname()):
        with pytest.raises(ServiceError) as e:
            await check(service_for("%s:%d" % door.getsockname()))
        assert e.value.about == "not_running"


async def test_a_name_that_a_mac_holds_back_while_it_asks_the_person(monkeypatch):
    monkeypatch.setattr(O, "LIST", 0.2)
    loop = asyncio.get_running_loop()
    look_up = loop.getaddrinfo

    async def late(*a, **more):
        await asyncio.sleep(0.5)
        return await look_up(*a, **more)
    monkeypatch.setattr(loop, "getaddrinfo", late)
    async with StandIn(models=[{"id": "a"}], key="") as s:
        assert await check(service_for(s.address.replace("127.0.0.1", "localhost"))) == ["a"]


def no_way_to(address, why, kind=aiohttp.ClientConnectorError):
    """What it becomes for us when aiohttp cannot connect."""
    return O._line_error(kind(SimpleNamespace(host=address, port=8000, ssl=True), why), service_for(address)).worded(service_for(address))


async def test_a_mac_that_keeps_us_out_of_the_local_network(monkeypatch):
    """The errors are those of macOS 15.8 and 26.7: refused by the system, switched off, nobody at this port, two addresses for one name."""
    refused, off, closed = OSError(65, "No route to host"), OSError(64, "Host is down"), OSError(61, "Connection refused")
    two = OSError("Multiple exceptions: [Errno 51] Network is unreachable, [Errno 65] No route to host")
    monkeypatch.setattr(host, "LAN_REFUSED", mac.LAN_REFUSED)
    for address, why in (("192.168.1.20:11434", refused), ("http://10.0.0.7:8000/v1", refused), ("mini.local:8000", two)):
        e = no_way_to(address, why)
        assert (e.code, e.about, e.final) == ("network", "lan", True) and e.says == TEXTS["lan_refused"] and e.fix == TEXTS["lan_refused_sub"]
        assert e.wait, "the first try after an update is refused although the person has allowed it"
    assert [no_way_to("192.168.1.20:11434", why).about for why in (off, closed)] == ["not_running"] * 2
    assert no_way_to("https://api.example.com/v1", refused).about == "line", "the way into the internet needs no permission"
    monkeypatch.setattr(host, "LAN_REFUSED", linux.LAN_REFUSED)
    assert no_way_to("192.168.1.20:11434", refused).about == "not_running"


async def test_a_name_that_nobody_has():
    why = socket.gaierror(8, "nodename nor servname provided, or not known")
    e = no_way_to("mini.local:8000", why, aiohttp.ClientConnectorDNSError)
    assert e.about == "name" and "mini.local" in e.says[0] and "mini.local" in e.says[1] and e.fix == TEXTS["lan_name_sub"]
    assert no_way_to("https://api.example.com/v1", why, aiohttp.ClientConnectorDNSError).about == "line"


async def test_the_first_try_after_an_update_is_refused_and_the_next_is_not(monkeypatch):
    monkeypatch.setattr(host, "LAN_REFUSED", mac.LAN_REFUSED)
    async with StandIn([Answer("done\n")], key="") as s:
        b = OpenAIBrain("s", "m", service=service_for(s.address), warm_up=False)
        await b.start()
        ask, tries = b._post, []

        async def refused_once(body):
            tries.append(body)
            if len(tries) == 1:
                raise aiohttp.ClientConnectorError(SimpleNamespace(host="x", port=1, ssl=True), OSError(65, "No route to host"))
            return await ask(body)
        monkeypatch.setattr(b, "_post", refused_once)
        assert "".join([p async for p in b.ask("go", [PIC])]) == "done\n" and len(tries) == 2
        await b.close()


async def test_whom_we_trust(tmp_path, monkeypatch):
    """A virus scanner or a company that looks into every connection signs with a certificate of its own. Unknown to the system: say so,
    it is not the key. Known to the system: go on."""
    pytest.importorskip("truststore")
    if sys.platform != "linux":
        pytest.skip("elsewhere the system is asked, and we do not change what it trusts")
    context = certificate(tmp_path)
    for known in (False, True):
        monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "cert.pem") if known else "/nowhere")
        monkeypatch.setenv("SSL_CERT_DIR", "/nowhere")
        net.trusted.cache_clear()
        s = await StandIn(["look\n"]).start(ssl_context=context)
        service = replace(OPENAI, base=s.address.replace("127.0.0.1", "localhost"))
        b = OpenAIBrain("s", "m", "sk-test", service=service, warm_up=False)
        await b.start()
        if known:
            assert await collect(b) == "look\n" and await check(service, "sk-test")
        else:
            e = await failing(b)
            assert (e.code, e.about) == ("network", "certificate")
            with pytest.raises(ServiceError) as c:
                await check(service, "sk-test")
            assert c.value.about == "certificate" and not s.asked and not s.looked
        await b.close()
        await s.stop()
    net.trusted.cache_clear()


def certificate(folder: Path) -> ssl.SSLContext:
    x509 = pytest.importorskip("cryptography.x509")
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key, me = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(me).issuer_name(me).public_key(key.public_key()).serial_number(1)
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False)
            .add_extension(x509.BasicConstraints(True, None), True).sign(key, hashes.SHA256()))
    (folder / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder / "key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(folder / "cert.pem", folder / "key.pem")
    return context


async def test_a_connection_that_has_died_quietly_is_replaced():
    """The service closes a connection that lies idle. We notice only when we use it again."""
    async with StandIn(["look\n", "look\n"]) as s:
        b = brain(s)
        await b.start()
        await collect(b)
        proto = next(iter(b._session.connector._conns.values()))[0][0]
        send = proto.transport.write

        def dead(data):                                 # the other side answers the next request with a reset
            proto.transport.write = send
            proto.transport.abort()
        proto.transport.write = dead
        assert await collect(b) == "look\n"
        await b.close()


async def test_after_a_long_pause_a_new_connection_is_made():
    async with StandIn(["look\n", "look\n", "look\n"]) as s:
        b = brain(s)
        await b.start()
        await collect(b)
        await collect(b)
        assert s.lines == 1
        b._used_at -= O.IDLE + 1                        # the laptop has slept: its own clock would not show it
        await collect(b)
        assert s.lines == 2
        await b.close()


# ---------------------------------------------------------------- what a model does not know

BAD = lambda param, text, code="unsupported_parameter": Trouble(400, {"error": {"message": text, "type": "invalid_request_error", "param": param, "code": code}})     # noqa: E731


async def test_an_older_model_gets_what_it_understands_and_the_next_session_knows():
    def answers(body):
        if "original" in json.dumps(body):
            return BAD("input[1].content[1].detail", "Invalid value: 'original'. Supported values are: 'low', 'high', and 'auto'.", "invalid_value")
        if "prompt_cache_breakpoint" in json.dumps(body):
            return BAD("input[0].content[0].prompt_cache_breakpoint", "Unknown parameter: 'input[0].content[0].prompt_cache_breakpoint'.", "unknown_parameter")
        if body.get("reasoning", {}).get("effort") == "none":
            return BAD("reasoning.effort", "Unsupported value: 'none' is not supported with the 'x' model. Supported values are: 'low', 'medium'.", "unsupported_value")
        if "max_output_tokens" in body:                  # as with a ChatGPT plan
            return BAD("max_output_tokens", "Unsupported parameter: max_output_tokens")
        return "look\n"

    async with StandIn(answers) as s:
        b = brain(s, effort="none")
        await b.start()
        assert await collect(b) == "look\n" and len(s.asked) == 5
        r = s.asked[-1].body
        assert r["reasoning"] == {"effort": "low"} and r["store"] is False and len(r["input"][1]["content"]) == 2
        again = brain(s, effort="none")
        await again.start()
        assert await collect(again) == "look\n" and len(s.asked) == 6
        await b.close()
        await again.close()


async def test_an_organisation_that_has_not_been_verified_still_gets_answers():
    """In 2025 OpenAI streamed its reasoning models only to those who had shown a passport. Then the answer comes in one piece."""
    def answers(body):
        return BAD("stream", "Your organization must be verified to stream this model. Please go to: https://platform.openai.com/settings/organization/general "
                   "and click on Verify Organization.", "unsupported_value") if body.get("stream") else 'click 1 2 "a"\nlook\n'

    async with StandIn(answers) as s:
        b = brain(s)
        await b.start()
        assert await collect(b) == 'click 1 2 "a"\nlook\n' == await collect(b)
        assert len(s.asked) == 3 and "stream_options" not in s.asked[-1].body and b.usage.wrote and b.usage.pictures == 2
        await b.close()
    e = explain(403, json.dumps({"error": {"message": "Your organization must be verified to use the model `x`.", "type": "invalid_request_error"}}))
    assert (e.code, e.about) == ("unknown", "verify")


async def test_a_project_without_the_fast_lane_gets_the_normal_one():
    no = "Invalid service_tier argument: The requested service tier is not allowed for this project."
    async with StandIn(lambda body: BAD("service_tier", no, None) if "service_tier" in body else "look\n") as s:
        b = brain(s, tier="fast")
        await b.start()
        assert await collect(b) == "look\n" and len(s.asked) == 2
        await b.close()


async def test_thinking_that_cannot_be_ordered_at_all():
    async with StandIn(lambda body: BAD("reasoning_effort", "Unrecognized request argument supplied: reasoning_effort") if "reasoning_effort" in body else "look\n") as s:
        b = brain(s, "chat", effort="none")
        await b.start()
        assert await collect(b) == "look\n" and "reasoning_effort" not in s.asked[-1].body and len(s.asked) == 3
        await b.close()


async def test_a_service_that_checks_every_field():
    def answers(body):
        wrong = [k for k in body if k not in ("model", "messages", "stream", "max_tokens")]
        return Trouble(422, {"detail": [{"type": "extra_forbidden", "loc": ["body", wrong[0]], "msg": "Extra inputs are not permitted"}]}) if wrong else "look\n"

    async with StandIn(answers, key="") as s:
        b = OpenAIBrain("s", "m", service=service_for(s.address), warm_up=False)
        await b.start()
        assert await collect(b) == "look\n"
        await b.close()


async def test_a_picture_they_object_to_is_not_sent_twice():
    no = Trouble(400, {"error": {"message": "The image was rejected by the safety system.", "type": "invalid_request_error", "code": "image_content_policy_violation", "param": "input"}})
    async with StandIn(lambda _: no) as s:
        b = brain(s)
        await b.start()
        e = await failing(b)
        assert (e.code, e.about) == ("refused", "policy") and len(s.asked) == 1
        await b.close()


async def test_the_privacy_wish_is_never_given_up():
    async with StandIn(lambda _: BAD("provider", "provider: unknown field"), key="") as s:
        b = OpenAIBrain("s", "m", "k", service=replace(KNOWN["openrouter.ai"], base=s.address), warm_up=False)
        await b.start()
        await failing(b)
        assert len(s.asked) == 1 and s.asked[0].body["provider"]["data_collection"] == "deny"
        await b.close()


async def test_fewer_pictures_when_the_service_says_so():
    def answers(body):
        n = json.dumps(body).count('"image_url": {')
        return Trouble(400, {"error": {"message": f"Too many images: {n}. This model supports up to 2 images per request."}}) if n > 2 else "look\n"

    async with StandIn(answers) as s:
        b = brain(s, "chat")
        await b.start()
        for _ in range(5):
            assert await collect(b) == "look\n"
        assert b.usage.pictures <= 2 and len(s.asked) == 6, "asked once too often, and never again"
        await b.close()


# ---------------------------------------------------------------- pictures and money


async def test_old_pictures_go_several_at_once():
    async with StandIn(lambda _: "look\n") as s:
        b = brain(s)
        await b.start()
        counts, changed = [], 0
        for i in range(20):
            await collect(b, f"turn {i}")
            items = s.asked[-1].body["input"]
            counts.append(sum(c["type"] == "input_image" for m in items if m["role"] == "user" for c in m["content"]))
            if i and items[:len(s.asked[-2].body["input"])] != s.asked[-2].body["input"]:
                changed += 1
            assert items[-1]["content"][1]["type"] == "input_image" and all("turn" in m["content"][0]["text"] for m in items if m["role"] == "user")
        assert counts == [1, 2, 3, 4] + [2, 3, 4] * 5 + [2]
        assert changed == 6, "every change of the beginning costs the cache"
        assert GONE in json.dumps(s.asked[-1].body)
        await b.close()


async def test_a_model_at_home_only_sees_the_newest_picture():
    async with StandIn(lambda _: "look\n", key="") as s:
        b = OpenAIBrain("s", "m", service=service_for(s.address), warm_up=False)
        await b.start()
        for i in range(3):
            await collect(b, f"turn {i}", (PIC, PIC) if i == 2 else (PIC,))
        messages = s.asked[2].body["messages"]
        assert [m["content"] if isinstance(m["content"], str) else len(m["content"]) for m in messages] == \
            ["s", f"turn 0\n{GONE}", "look\n", f"turn 1\n{GONE}", "look\n", 3], "the enlarged part and the screen come together"
        await b.close()


async def test_the_choices_in_the_settings_have_a_price():
    for p in O.PROFILES.values():
        assert price(p.model, 1000, 0, 0, 100, p.tier)
    assert set(O.PROFILES) == {"standard", "careful", "light"}, "the names in the settings of the program"
    assert O.PROFILES["careful"].second_ask > O.PROFILES["standard"].second_ask


async def test_the_price():
    # 2,500 tokens of instructions from the cache, a picture and 300 tokens of text new, 130 tokens written
    assert price("gpt-6.2-sol", 4236, 2500, 1736, 130) == pytest.approx((2500 * .1 + 1736 * 2.5 + 130 * 10) / 1e6)
    assert price("gpt-6.2-sol", 1000, 0, 0, 0, "fast") == pytest.approx(.004) and price("somebody/model", 1, 0, 0, 0) is None
    async with StandIn(lambda _: Answer("look\n", cost=.0021)) as s:
        b, told = brain(s, "chat", on_usage=lambda u: told.append(u.dollars)), []
        await b.start()
        await collect(b)
        await collect(b)
        assert told == [pytest.approx(.0021), pytest.approx(.0042)] and b.usage.last == pytest.approx(.0021)
        await b.close()


async def test_the_price_that_a_service_names():
    named = O.named_price
    assert named({"cost_in_usd_ticks": 37756000}) == pytest.approx(.0037756), "xAI"
    assert named({"cost": .95, "is_byok": False, "cost_details": {"upstream_inference_cost": 19}}) == .95 and named({"cost": 0}) == 0
    assert named({"cost": .01, "is_byok": True, "cost_details": {"upstream_inference_cost": .2}}) == pytest.approx(.21)
    assert named({"cost": {"input_tokens_cost": .1, "total_cost": .3}}) == .3 and named({"prompt_tokens": 5}) is None, "Perplexity"
    for odd in ("x", [1], {"upstream_inference_cost": "x"}, None):
        assert named({"cost": .01, "is_byok": True, "cost_details": odd}) == .01
    assert named({"cost_in_usd_ticks": 10**400}) > 1e200, "more than fits into a number of dollars"
    for odd in json.loads("[NaN, Infinity, -Infinity, -1]"):
        assert named({"cost": odd}) is None and named({"cost_in_usd_ticks": odd if odd != float("inf") else -1}) is None
        assert named({"cost": .01, "is_byok": True, "cost_details": {"upstream_inference_cost": odd}}) == .01


@pytest.mark.parametrize("address,model,dollars", [
    ("eu.api.openai.com", "gpt-6.1-terra", 1.1 * 6), ("api.groq.com", "qwen/qwen3.8-27b", 4.8), ("api.mistral.ai", "mistral-large-latest", 2.8), ("api.example.com", "m", 12)])
async def test_a_budget_is_kept_when_the_service_names_no_price(address, model, dollars):
    b = OpenAIBrain("s", model, "k", service=service_for(address), purse=(purse := Purse(budget=1)), warm_up=False)
    b._count({"prompt_tokens": 10**6, "completion_tokens": 10**6}, "")
    assert purse.month == pytest.approx(dollars) and purse.empty and purse.guessed is (model == "m")
    b = OpenAIBrain("s", "m", "k", service=service_for("api.example.com"), purse=(purse := Purse()), warm_up=False)
    b._count({"prompt_tokens": 10**6, "completion_tokens": 10**6}, "")
    assert not purse.month and purse.guessed, "without a budget nothing is made up"


async def test_what_is_broken_off_costs_what_the_others_have_cost():
    """OpenRouter and xAI name the price at the end of an answer, and one that is broken off has no end."""
    b = OpenAIBrain("s" * 3000, "m", "k", service=service_for("openrouter.ai"), purse=(purse := Purse(budget=1)), warm_up=False)
    b._count({"prompt_tokens": 1000, "completion_tokens": 0, "cost": .0001}, "")         # a twentieth of what an unknown one counts as
    b._guess(O._Turn(O._Message("user", "x", ["p"])))
    assert .0001 < purse.month - .0001 < .0004 and purse.guessed


async def test_a_number_of_tokens_with_every_piece_is_counted_once():
    async with StandIn([Answer("look\n" * 20, usage_each=True)]) as s:
        b = brain(s, "chat")
        await b.start()
        await collect(b)
        assert b.usage.read == b.usage.tokens - b.usage.wrote < 3000
        await b.close()


async def test_a_service_that_does_not_count():
    async with StandIn([Answer("look\n", usage=False)]) as s:
        b = brain(s, "chat")
        await b.start()
        await collect(b)
        assert b.usage.dollars is None
        await collect(b)
        assert 1400 < b.usage.tokens < 3500, "its size is estimated, so that a fresh session can take over in time"
        await b.close()


# ---------------------------------------------------------------- the warm-up, keys, addresses


async def test_the_warm_up_fills_the_cache_and_the_first_question_finds_it():
    async with StandIn() as s:
        b = OpenAIBrain("You are Khubin. " * 400, "gpt-6.2-sol", "sk-test", service=replace(OPENAI, base=s.address))
        await b.start()
        while not s.warmed:
            await asyncio.sleep(0.01)
        w = s.warmed[0]
        assert "stream" not in w and w["store"] is False and w["reasoning"] == {"effort": "low"}
        await asyncio.sleep(0.05)
        await collect(b)
        assert s.asked[0].body["input"][0] == w["input"][0] and b.usage.cached > 1000 and s.lines == 1
        await b.close()


async def test_waking_up():
    """The bar opens after a pause: what has gone cold is made warm again, before the question is there."""
    async with StandIn() as s:
        b = brain(s, warm_up=True, tier="fast")
        await b.start()
        await b.wake()                                  # the bar opens while the warm-up is still under way: it must not be paid twice
        await until(lambda: b.usage.read)
        assert len(s.warmed) == 1 and s.warmed[0]["service_tier"] == "fast", "a different speed would not find it in the cache"
        await b.wake()
        assert len(s.warmed) == 1 and s.lines == 1, "nothing to do"
        b._fresh_at -= 1501
        await b.wake()
        assert len(s.warmed) == 2 and s.lines == 1
        b._used_at -= 600                               # ten minutes later the line is gone, but not what is in the cache
        await b.wake()
        assert len(s.warmed) == 2 and s.lines == 2 and s.knocks == 1
        await collect(b)
        assert s.lines == 2, "the question goes over the line that is open"
        await b.close()
        await b.wake()                                  # after the end nothing happens


async def test_waking_up_loads_a_model_at_home_again():
    async with StandIn(key="") as s:
        b = OpenAIBrain("sys", "m", service=replace(HOME, name="Ollama", base=s.address))
        await b.start()
        await until(lambda: b._open)
        assert len(s.asked) == 1 and s.asked[0].body["max_tokens"] == 1
        await b.wake()
        assert len(s.asked) == 1
        b._fresh_at -= 300                              # Ollama puts a model away after five minutes
        await b.wake()
        assert len(s.asked) == 2
        await b.close()


async def test_nobody_hears_when_waking_up_fails():
    async with StandIn() as s:
        b = brain(s)
        await b.start()
    await b.wake()
    assert not b._fresh_at and (await failing(b)).code == "network"
    await b.close()


@BOTH
async def test_after_a_stop_the_next_question_need_not_wait_for_a_line(speaks, monkeypatch):
    monkeypatch.setattr(O, "at_home", lambda host: False)               # the stand-in would count as home
    async with StandIn([Answer("look\n" * 50, each=0.01), "look\n"]) as s:
        b = brain(s, speaks, service={"door": "/" if speaks == "responses" else "/robots.txt"})
        await b.start()
        async for _ in b.ask("q", [PIC]):
            await b.interrupt()
        await until(lambda: s.knocks and s.asked[0].gone and b._open)
        assert s.lines == 2
        await collect(b)
        assert s.lines == 2
        await b.close()


async def until(ready, seconds=3.0):
    async with asyncio.timeout(seconds):
        while not ready():
            await asyncio.sleep(0.005)


async def test_a_wrong_key_is_no_reason_to_wait():
    async with StandIn() as s:
        b = brain(s, key="sk-wrong", warm_up=True)
        await b.start()
        assert (await failing(b)).about == "key"
        await b.close()
    b = OpenAIBrain("s", "gpt-6.2-sol", "")
    with pytest.raises(BrainError) as e:
        await b.start()
    assert e.value.code == "no_key" and not b.healthy


async def test_a_key_copied_with_dirt_around_it_works():
    async with StandIn() as s:
        assert "gpt-6.2-sol" in await check(replace(OPENAI, base=s.address), "  ​sk-test\r\n")
        b = brain(s, key="﻿sk-test ")
        await b.start()
        assert await collect(b)
        await b.close()


@pytest.mark.parametrize("key", ["sk-proj-abcdefghijklmnop", "Zq81HJk29sPq81HJk29sPq81HJk29sPa"])
async def test_a_key_never_shows_up_in_a_message(key):
    """Messages go into the log. OpenAI repeats the ends of a wrong key, others all of it."""
    async with StandIn(lambda _: Trouble(401, {"error": {"message": f"Incorrect API key provided: {key}. Or was it sk-proj-****mnop?", "code": "invalid_api_key"}}), key=key) as s:
        b = brain(s, key=key + "\n")
        await b.start()
        e = await failing(b)
        assert e.about == "key" and key not in str(e) and "mnop" not in str(e) and str(e).count("<key>") == 2
        await b.close()


async def test_a_key_that_is_fetched_anew_for_every_question():
    keys = iter(["sk-test", "sk-test", "sk-old"])

    async def fetch():
        return next(keys)

    async with StandIn(["look\n", "look\n"]) as s:
        b = brain(s, key=fetch)
        await b.start()
        await collect(b)
        await collect(b)
        assert (await failing(b)).code == "bad_key"
        await b.close()


@pytest.mark.parametrize("status", [200, 500])
async def test_a_camera_at_a_mistyped_address(status):
    """Whatever it is asked, it answers with a film that never ends."""
    sent = 0

    async def film(r, w):
        nonlocal sent
        await r.readuntil(b"\r\n\r\n")
        w.write(b"HTTP/1.1 %d x\r\nContent-Type: multipart/x-mixed-replace; boundary=x\r\n\r\n" % status)
        with suppress(ConnectionError):
            for _ in range(150):
                w.write(b"x" * 1_000_000)
                sent += 1
                await w.drain()
        w.close()
    server = await asyncio.start_server(film, "127.0.0.1", 0)
    with pytest.raises(ServiceError) as e:
        await check(service_for("127.0.0.1:%d" % server.sockets[0].getsockname()[1]))
    assert e.value.about == "address" and e.value.says and sent < 50, f"{sent} MB were read"
    server.close()


async def test_a_list_with_names_that_are_none():
    """Half an emoji in one of them, and the settings never heard how it had gone: no message with that can be sent to a page."""
    odd = ["good\ud83d", "good\u202egnp.exe", "good\n", "g" * 501, "", 7, None, ["good"], {"a": 1}]
    async with StandIn(models=[{"id": x} for x in [*odd, "good"]]) as s:
        assert await check(service_for(s.address), "sk-test") == ["good"]


async def test_check():
    models = [{"id": "a/sees", "architecture": {"input_modalities": ["text", "image"]}}, {"id": "b/blind", "architecture": {"input_modalities": ["text"]}},
              {"id": "c", "capabilities": {"vision": False}}, {"id": "d", "capabilities": {"vision": True}}, {"id": "e"}, {"id": "f", "input_modalities": ["text"]},
              {"id": "g", "input_modalities": ["text", "image"]}, {"id": "h", "architecture": "transformer"}]
    async with StandIn(models=models) as s:
        service = replace(KNOWN["openrouter.ai"], base=s.address)
        assert await check(service, "sk-test") == ["a/sees", "d", "e", "g", "h"] and s.looked == ["/v1/key", "/v1/models"]
        with pytest.raises(ServiceError) as e:
            await check(service, "sk-wrong")
        assert e.value.about == "key" and not s.asked


@pytest.mark.parametrize("typed,base", [
    ("https://openrouter.ai/api/v1/", "https://openrouter.ai/api/v1"),
    ("openrouter.ai", "https://openrouter.ai/api/v1"),
    (" https://api.openai.com/v1/chat/completions ", "https://api.openai.com/v1"),
    ("localhost:11434", "http://localhost:11434/v1"),
    ("http://192.168.1.20:1234/v1", "http://192.168.1.20:1234/v1"),
    ("api.example.com", "https://api.example.com/v1"),
    ("https://eu.api.openai.com/v1", "https://eu.api.openai.com/v1"),
    ("https://generativelanguage.googleapis.com/v1beta/openai/", "https://generativelanguage.googleapis.com/v1beta/openai"),
])
async def test_addresses(typed, base):
    assert service_for(typed).base == base


@pytest.mark.parametrize("typed", ["http://api.example.com/v1", "", "ftp://x.com", "https://", "http://[bad"])
async def test_addresses_that_are_refused(typed):
    with pytest.raises(ServiceError) as e:
        service_for(typed)
    assert e.value.about == "address"


async def test_openai_in_europe_is_openai():
    assert service_for("eu.api.openai.com").speaks == "responses"


async def test_home_is_treated_as_home():
    s = service_for("localhost:11434")
    assert s.name == "Ollama" and not s.needs_key and s.patience > 60 and s.second_ask > 60 and s.most == HOME.most


# ---------------------------------------------------------------- together with the rest of the program


async def test_with_the_real_mind_and_the_real_reader_of_lines():
    answers = ['click 512 304 "ช่องค้นหา"\ntype "openai skydive"\nkey enter\nlook\n', 'done "เปิดให้แล้วครับ"\n']
    async with StandIn(answers) as s:
        m = Mind(lambda: brain(s, warm_up=True))
        await m.start()
        actions = []
        for _ in range(2):
            reader = LineReader()
            async for piece in m.ask(lambda: "short", lambda: "full", [PIC]):
                actions += [parse_line(x) for x in reader.feed(piece)]
            assert not m.cut_short
        assert [a.verb for a in actions] == ["click", "type", "key", "look", "done"] and actions[0].label == "ช่องค้นหา"
        assert [a.body["input"][-1]["content"][0]["text"] for a in s.asked] == ["full", "short"]
        assert m.usage.pictures == 2 and m.switches == 0
        await m.close()


async def test_mind_asks_the_spare_when_the_first_is_silent():
    async with StandIn([Answer(first=30), "look\n", "look\n"]) as s:
        m = Mind(lambda: brain(s), second_ask=0.1)
        await m.start()
        got = "".join([p async for p in m.ask(lambda: "short", lambda: "full", [PIC])])
        assert got == "look\n" and m.switches == 1
        await asyncio.sleep(0.1)
        assert s.asked[0].gone, "the silent one must not go on at the person's expense"
        assert "".join([p async for p in m.ask(lambda: "short", lambda: "full", [PIC])]) == "look\n"
        assert s.asked[2].body["input"][-1]["content"][0]["text"] == "short"
        await m.close()


async def test_mind_asks_a_model_at_home_only_once():
    """Slow is not broken: a second question at the same time would make it slower still."""
    async with StandIn([Answer("look\n", first=0.4)], key="") as s:
        home = replace(HOME, name="Ollama", base=s.address, second_ask=3.0)     # 300 in real life
        m = Mind(lambda: OpenAIBrain("s", "m", service=home, warm_up=False), second_ask=home.second_ask, give_up=max(45, home.second_ask))
        await m.start()
        assert "".join([p async for p in m.ask(lambda: "short", lambda: "full", [PIC])]) == "look\n" and len(s.asked) == 1 and not m.switches
        await m.close()


async def test_mind_reports_a_wrong_key_at_once():
    async with StandIn() as s:
        m = Mind(lambda: brain(s, key="sk-wrong"))
        await m.start()
        t0 = time.monotonic()
        with pytest.raises(BrainError) as e:
            [p async for p in m.ask(lambda: "short", lambda: "full", [PIC])]
        assert e.value.code == "bad_key" and time.monotonic() - t0 < 1 and len(s.asked) == 1
        await m.close()


async def test_a_long_conversation_leaves_nothing_behind():
    import random
    rng = random.Random(7)
    kinds = [lambda: "look\n", lambda: Answer("click 1 2 \"x\"\n" * 30, each=0.002), lambda: Answer(first=0.05), lambda: Answer("", end="drop"),
             lambda: Answer("look\n", end="drop"), lambda: Trouble(503, {"error": {"message": "x", "code": "server_is_overloaded"}}, {"retry-after-ms": "5"})]
    async with StandIn(lambda _: rng.choice(kinds)()) as s:
        b = brain(s, warm_up=True)
        await b.start()
        for i in range(150):
            r = asyncio.create_task(collect(b, f"q{i}"))
            await asyncio.wait([r], timeout=rng.choice([0, 0.005, 0.02, 1]))
            how = rng.random()
            if not r.done() and how < 0.4:
                await b.interrupt()
            elif not r.done() and how < 0.7:
                r.cancel()
            await asyncio.wait([r], timeout=5)
            assert r.done()
            if not r.cancelled():
                assert r.exception() is None or isinstance(r.exception(), ServiceError)
            roles = [m.role for m in b._said]
            assert roles == ["user", "assistant"] * (len(roles) // 2) and all(m.text for m in b._said) and b.usage.pictures <= 4
        await b.close()
        await asyncio.sleep(0.05)
        me = asyncio.current_task()
        assert not [t for t in asyncio.all_tasks() if t is not me and t.get_name().startswith("brain")]
