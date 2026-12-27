"""A stand-in for OpenAI and for the services that speak its protocol, so that nobody needs a key to test.

It answers POST /v1/responses and POST /v1/chat/completions in the form that the documentation shows (26 December 2026),
GET /v1/models and GET /v1/key, writes down what it was asked, and notices when the other side hangs up. Every kind of trouble
can be ordered: complaints with a status, trouble in the middle of an answer, a connection that breaks or says nothing.

    python standin.py 8123      # then: base address http://127.0.0.1:8123/v1, any key
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from aiohttp import web

LISTED = ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"]


@dataclass
class Answer:
    text: str = 'done "ok"\n'
    late: float = 0.0                   # seconds until it says anything at all, even that it has heard
    first: float = 0.0                  # seconds until the first piece
    each: float = 0.0                   # seconds between pieces
    size: int = 4                       # characters in a piece
    torn: int = 0                       # bytes: tear the stream apart into lumps of this size, whatever stands there
    crlf: bool = False
    end: str = "completed"              # completed | incomplete | content_filter | failed | error | drop | hang | silent_end
    error: dict = field(default_factory=lambda: {"code": "server_error", "message": "The server had an error."})
    refusal: str = ""
    phase: str = "final_answer"
    second: str = ""                    # text of a second message in the same answer
    thinking: str = ""                  # chat: sent as delta.reasoning before the text
    as_list: bool = False               # chat: content as a list of chunks, as Mistral does
    usage: bool = True
    usage_each: bool = False            # chat: the number of tokens with every piece
    cost: float | None = None           # chat: OpenRouter tells the price
    whole: bool = False                 # everything at once as JSON: a server that cannot stream
    tier: str = ""                      # the speed at which it was really answered; empty: as asked for. "default" for a question with "fast": they were busy


@dataclass
class Trouble:
    status: int
    body: Any
    headers: dict = field(default_factory=dict)


@dataclass
class Asked:
    path: str
    body: dict
    headers: dict
    at: float
    bytes: int
    wrote: int = 0                      # pieces sent
    gone: float | None = None           # when the other side hung up
    finished: bool = False


def _tier(body: dict, a: Answer | None = None) -> str:
    """OpenAI reports "priority" for what was asked for as "fast"."""
    asked = body.get("service_tier") or "default"
    return (a.tier if a else "") or ("priority" if asked == "fast" else asked)


def _tokens(x: Any) -> int:
    if isinstance(x, dict):
        if x.get("type") in ("input_image", "image_url"):
            return 1436
        return sum(_tokens(v) for v in x.values())
    if isinstance(x, list):
        return sum(map(_tokens, x))
    return len(x) // 4 if isinstance(x, str) else 0


class StandIn:
    def __init__(self, answers: list | Callable[[dict], Any] | None = None, *, key: str = "sk-test", models: list | None = None):
        self.answers = answers if answers is not None else []
        self.key, self.models = key, models if models is not None else [{"id": m, "object": "model", "created": 0, "owned_by": "openai"} for m in LISTED]
        self.asked: list[Asked] = []
        self.looked: list[str] = []
        self.warmed: list[dict] = []
        self.cached: set[str] = set()
        self.lines = 0                  # connections that were opened
        self.knocks = 0                 # requests for the front page
        self.address = ""
        self._runner: web.AppRunner | None = None

    async def start(self, port: int = 0, ssl_context: Any = None) -> "StandIn":
        app = web.Application(client_max_size=64 * 1024 * 1024)
        app.router.add_post("/v1/responses", self._post)
        app.router.add_post("/v1/chat/completions", self._post)
        app.router.add_get("/v1/responses", self._socket)
        app.router.add_get("/v1/models", self._get)
        app.router.add_get("/v1/key", self._get)
        app.router.add_get("/", self._front)
        app.router.add_get("/robots.txt", self._front)
        self._runner = web.AppRunner(app, shutdown_timeout=0.2)
        await self._runner.setup()
        make = self._runner.server.__call__

        def count():
            self.lines += 1
            return make()

        loop = asyncio.get_running_loop()
        self._server = await loop.create_server(count, "127.0.0.1", port, ssl=ssl_context)
        self.address = f"{'https' if ssl_context else 'http'}://127.0.0.1:{self._server.sockets[0].getsockname()[1]}/v1"
        return self

    async def stop(self) -> None:
        self._server.close()
        await self._runner.cleanup()

    async def __aenter__(self) -> "StandIn":
        return await self.start()

    async def __aexit__(self, *_: object) -> None:
        await self.stop()

    # ---- answers without a model

    async def _front(self, request: web.Request) -> web.Response:
        self.knocks += 1
        assert "Authorization" not in request.headers, "the front page needs no key"
        return web.Response(status=421)

    def _refused(self, request: web.Request) -> web.Response | None:
        if not self.key or request.headers.get("Authorization") == f"Bearer {self.key}":
            return None
        return web.json_response({"error": {"message": "Incorrect API key provided: sk-wro*****. You can find your API key at https://platform.openai.com/account/api-keys.",
                                            "type": "invalid_request_error", "param": None, "code": "invalid_api_key"}}, status=401)

    async def _get(self, request: web.Request) -> web.Response:
        self.looked.append(request.path)
        return self._refused(request) or web.json_response({"object": "list", "data": self.models} if request.path.endswith("models") else {"data": {"limit_remaining": 5}})

    # ---- the model

    async def _post(self, request: web.Request) -> web.StreamResponse:
        raw = await request.read()
        body = json.loads(raw)
        new = request.path.endswith("responses")
        if new and (body.get("prompt_cache_options") or {}).get("prewarm"):
            if no := self._refused(request):
                return no
            self.warmed.append(body)
            return web.json_response({"id": "resp_w", "object": "response", "status": "completed", "output": [], "service_tier": _tier(body), "usage": self._count(body, 0, new)})
        asked = Asked(request.path, body, dict(request.headers), time.monotonic(), len(raw))
        self.asked.append(asked)
        if no := self._refused(request):
            return no
        a = self.answers(body) if callable(self.answers) else self.answers.pop(0) if self.answers else Answer()
        if isinstance(a, Trouble):
            headers = {**a.headers}
            if isinstance(a.body, str):
                return web.Response(text=a.body, status=a.status, headers=headers, content_type="text/html")
            return web.json_response(a.body, status=a.status, headers=headers)
        if isinstance(a, str):
            a = Answer(a)
        try:
            await self._nap(request, a.late, asked)
        except ConnectionResetError:
            return web.Response(status=499)
        if new and not body.get("stream"):
            item = {"id": "msg_0", "type": "message", "status": "completed", "role": "assistant", "content": [{"type": "output_text", "text": a.text, "annotations": []}]}
            return web.json_response({"id": "resp_1", "object": "response", "status": a.end, "output": [{"id": "rs_0", "type": "reasoning", "summary": []}, item],
                                      "error": None, "incomplete_details": None, "service_tier": _tier(body, a), "usage": self._count(body, len(a.text) // 4, True)})
        if a.whole:
            return web.json_response({"id": "c", "object": "chat.completion", "choices": [{"index": 0, "message": {"role": "assistant", "content": a.text}, "finish_reason": "stop"}],
                                      "usage": self._count(body, len(a.text) // 4, new)})
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream; charset=utf-8", "x-request-id": "req_test"})
        await resp.prepare(request)
        try:
            await (self._new(request, resp, body, a, asked) if new else self._old(request, resp, body, a, asked))
            asked.finished = asked.gone is None
        except (ConnectionResetError, asyncio.CancelledError):
            asked.gone = asked.gone or time.monotonic()
        return resp

    async def _socket(self, request: web.Request) -> web.StreamResponse:
        """The WebSocket of the Responses API, as far as measure.py needs it: it remembers the last answer of this connection only."""
        if no := self._refused(request):
            return no
        ws, said, last = web.WebSocketResponse(max_msg_size=0), [], None
        await ws.prepare(request)
        async for m in ws:
            e = json.loads(m.data)
            if e["type"] != "response.create":
                await ws.send_json({"type": "error", "status": 400, "error": {"type": "invalid_request_error", "code": "unknown_event", "message": e["type"]}})
                continue
            if (before := e.get("previous_response_id")) != last and before:
                await ws.send_json({"type": "error", "status": 400, "error": {"type": "invalid_request_error", "code": "previous_response_not_found",
                                                                              "message": f"Previous response with id '{before}' not found.", "param": "previous_response_id"}})
                continue
            said = (said if before else []) + e["input"]
            body = {**e, "input": said}
            self.asked.append(Asked("socket", body, {}, time.monotonic(), len(m.data)))
            a = self.answers(body) if callable(self.answers) else self.answers.pop(0) if self.answers else Answer()
            a = Answer(a) if isinstance(a, str) else a
            last = f"resp_{len(self.asked)}"
            await ws.send_json({"type": "response.created", "response": {"id": last, "status": "in_progress"}})
            await asyncio.sleep(a.first)
            for k in range(0, len(a.text), a.size):
                await ws.send_json({"type": "response.output_text.delta", "delta": a.text[k:k + a.size]})
            said = said + [{"role": "assistant", "content": a.text}]
            await ws.send_json({"type": "response.completed", "response": {"id": last, "status": "completed", "usage": self._count(body, len(a.text) // 4, True)}})
        return ws

    def _count(self, body: dict, wrote: int, new: bool) -> dict:
        """Like the real cache, roughly: what stood at the beginning of an earlier question comes from the cache."""
        items = body.get("input") if new else body.get("messages")
        keys, read, cached = [], 0, 0
        text = ""
        for i in items:
            text += json.dumps(i, sort_keys=True, ensure_ascii=False)
            read += _tokens(i)
            keys.append((text, read))
        for t, n in keys:
            if t in self.cached:
                cached = n
        self.cached |= {t for t, _ in keys}
        details = {"cached_tokens": cached, "cache_write_tokens": read - cached if new else 0}
        if new:
            return {"input_tokens": read, "input_tokens_details": details, "output_tokens": wrote, "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": read + wrote}
        return {"prompt_tokens": read, "prompt_tokens_details": details, "completion_tokens": wrote, "completion_tokens_details": {"reasoning_tokens": 0}, "total_tokens": read + wrote}

    async def _nap(self, request: web.Request, seconds: float, asked: Asked) -> None:
        until = time.monotonic() + seconds
        while True:
            if request.transport is None or request.transport.is_closing():
                asked.gone = asked.gone or time.monotonic()
                raise ConnectionResetError
            left = until - time.monotonic()
            if left <= 0:
                return
            await asyncio.sleep(min(left, 0.01))

    async def _send(self, resp: web.StreamResponse, a: Answer, text: str) -> None:
        data = (text.replace("\n", "\r\n") if a.crlf else text).encode()
        if not a.torn:
            await resp.write(data)
            return
        for i in range(0, len(data), a.torn):
            await resp.write(data[i:i + a.torn])
            await asyncio.sleep(0)

    async def _new(self, request: web.Request, resp: web.StreamResponse, body: dict, a: Answer, asked: Asked) -> None:
        number = 0

        async def event(kind: str, **more: Any) -> None:
            nonlocal number
            await self._send(resp, a, f"event: {kind}\ndata: {json.dumps({'type': kind, **more, 'sequence_number': number}, ensure_ascii=False)}\n\n")
            number += 1

        whole = {"id": "resp_1", "object": "response", "status": "in_progress", "error": None, "incomplete_details": None, "model": body["model"],
                 "output": [], "store": body.get("store"), "usage": None, "service_tier": _tier(body, a)}
        await event("response.created", response=whole)
        await event("response.in_progress", response=whole)
        await self._nap(request, a.first, asked)
        for i, text in enumerate([a.text] + ([a.second] if a.second else [])):
            item = {"id": f"msg_{i}", "type": "message", "status": "in_progress", "role": "assistant", "content": [], "phase": a.phase}
            await event("response.output_item.added", output_index=i, item=item)
            await event("response.content_part.added", item_id=item["id"], output_index=i, content_index=0, part={"type": "output_text", "text": "", "annotations": []})
            if a.refusal:
                await event("response.refusal.delta", item_id=item["id"], output_index=i, content_index=0, delta=a.refusal)
                text = ""
            for k in range(0, len(text), a.size):
                await self._nap(request, a.each if k else 0, asked)
                await event("response.output_text.delta", item_id=item["id"], output_index=i, content_index=0, delta=text[k:k + a.size], logprobs=[])
                asked.wrote += 1
            if a.end not in ("drop", "hang", "silent_end"):
                await event("response.output_text.done", item_id=item["id"], output_index=i, content_index=0, text=text)
                await event("response.output_item.done", output_index=i, item={**item, "status": "completed", "content": [{"type": "output_text", "text": text}]})
        usage = self._count(body, len(a.text) // 4, True) if a.usage else None
        if a.end == "completed":
            await event("response.completed", response={**whole, "status": "completed", "usage": usage})
        elif a.end in ("incomplete", "content_filter"):
            reason = "max_output_tokens" if a.end == "incomplete" else a.end
            await event("response.incomplete", response={**whole, "status": "incomplete", "incomplete_details": {"reason": reason}, "usage": usage})
        elif a.end == "failed":
            await event("response.failed", response={**whole, "status": "failed", "error": a.error})
        elif a.end == "error":
            await event("error", **a.error, param=None)
        else:
            await self._break(request, a, asked)

    async def _old(self, request: web.Request, resp: web.StreamResponse, body: dict, a: Answer, asked: Asked) -> None:
        async def chunk(delta: dict | None, why: str | None = None, **more: Any) -> None:
            choices = [] if delta is None else [{"index": 0, "delta": delta, "logprobs": None, "finish_reason": why}]
            data = {"id": "chatcmpl-1", "object": "chat.completion.chunk", "created": 1, "model": body["model"], "choices": choices, **more}
            await self._send(resp, a, f"data: {json.dumps(data, ensure_ascii=False)}\n\n")

        await self._send(resp, a, ": OPENROUTER PROCESSING\n\n")
        await self._nap(request, a.first, asked)
        await chunk({"role": "assistant", "content": ""})
        if a.thinking:
            await chunk({"reasoning": a.thinking})
            if a.as_list:
                await chunk({"content": [{"type": "thinking", "thinking": [{"type": "text", "text": a.thinking}]}]})
        if a.refusal:
            await chunk({"refusal": a.refusal})
        for k in range(0, len("" if a.refusal else a.text), a.size):
            await self._nap(request, a.each if k else 0, asked)
            piece = a.text[k:k + a.size]
            more = {"usage": self._count(body, k // 4, False)} if a.usage_each else {}
            await chunk({"content": [{"type": "text", "text": piece}] if a.as_list and not k else piece}, **more)
            asked.wrote += 1
        if a.end in ("completed", "incomplete", "content_filter"):
            await chunk({}, {"completed": "stop", "incomplete": "length"}.get(a.end, a.end))
            if a.usage and (body.get("stream_options") or {}).get("include_usage"):
                await chunk(None, usage=self._count(body, len(a.text) // 4, False) | ({"cost": a.cost} if a.cost is not None else {}))
            await self._send(resp, a, "data: [DONE]\n\n")
        elif a.end in ("failed", "error"):
            await chunk({"content": ""}, "error", error=a.error)
        else:
            await self._break(request, a, asked)

    async def _break(self, request: web.Request, a: Answer, asked: Asked) -> None:
        if a.end == "hang":
            await self._nap(request, 3600, asked)
        elif a.end == "drop":
            await asyncio.sleep(0.03)           # Windows throws away what has not been read when a connection is reset
            if request.transport:               # the other side may have gone first
                request.transport.abort()


async def main(port: int) -> None:
    s = await StandIn(lambda body: Answer('click 512 304 "Search box"\ntype "hello"\nkey enter\nlook\n', first=0.4, each=0.03), key="").start(port)
    print(f"listening at {s.address}", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 8123))
