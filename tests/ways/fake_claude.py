"""A stand-in for api.anthropic.com on this computer: the same addresses and the same stream of events, and the same refusals for a
question that breaks a documented rule. It also keeps a prompt cache by the published rules, so that a test can see what a question
would have cost.

The rules were taken from the documentation as it stood on 26 December 2026 (API version 2026-10-21). What the documentation leaves
open is marked with "open:".
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any

from aiohttp import web

GOOD_KEY = "sk-ant-api03-" + "good-" * 10 + "AA"            # as long as a real one
LOOK_BACK, LEAST = 20, 512              # positions a mark looks back, and tokens below which nothing is kept
PICTURE = 1560                          # tokens of a 1456x819 picture


def model(id_: str, line: str, created: str, **more: Any) -> dict:
    yes, no = {"supported": True}, {"supported": False}
    return {"type": "model", "id": id_, "display_name": id_, "line": line, "created_at": created, "lifecycle": "active",
            "capabilities": {"image_input": yes, "effort": {"supported": True, "low": yes, "medium": yes},
                             "thinking": {"supported": True, "types": {"adaptive": yes, "disabled": yes if line == "haiku" else no}}}} | more


@dataclass
class Answer:
    """What to do with a question."""
    text: str = "done\n"
    pieces: int = 4                     # letters per event
    thought: str = ""                   # comes before the text, with a signature; its words are never sent
    first: float = 0.0                  # seconds before the first word
    pause: float = 0.0                  # seconds between two events with text
    last: float = 0.01                  # seconds between the last word and the end, which brings the sum
    stop: str = "end_turn"
    details: dict | None = None
    status: int = 200                   # anything else: no stream, but this error
    error: Any = None                   # its body (a dict for the API, a str for some page in between); with 200: an error event ...
    after: int | None = None            # ... after so many events with text
    drop: int | None = None             # cut the line after so many events with text (0: before the first)
    hang: bool = False                  # take the question and never say a word
    headers: dict[str, str] = field(default_factory=dict)
    chop: int = 0                       # send the stream in chunks of so many bytes


@dataclass
class Asked:
    body: dict
    headers: dict[str, str]
    at: float
    port: int                           # of the other side: tells whether an open connection was used again
    usage: dict = field(default_factory=dict)
    hung_up_at: float | None = None
    words_sent: int = 0

    @property
    def read(self) -> int:
        return self.usage["cache_read_input_tokens"]

    @property
    def written(self) -> int:
        return self.usage["cache_creation_input_tokens"]

    @property
    def last_text(self) -> str:
        return next(b["text"] for b in self.body["messages"][-1]["content"] if b["type"] == "text")


def bad(message: str, kind: str = "invalid_request_error", status: int = 400, code: str | None = None, **headers: str) -> Answer:
    e = {"type": "error", "error": {"type": kind, "message": message} | ({"details": {"error_code": code}} if code else {}), "request_id": "req_test"}
    return Answer(status=status, error=e, headers={k.replace("_", "-"): v for k, v in headers.items()})


class FakeClaude:
    def __init__(self) -> None:
        self.script: list[Answer] = []                  # for the next questions, in this order; afterwards every answer is "done"
        self.asked: list[Asked] = []
        self.gets: list[str] = []
        self.opened: set[int] = set()                   # connections that were opened by questions that cost nothing
        self.models = [model("claude-opus-5-6", "opus", "2026-12-21T00:00:00Z"), model("claude-opus-5-5", "opus", "2026-09-21T00:00:00Z"),
                       model("claude-sonnet-5-6", "sonnet", "2026-12-21T00:00:00Z"), model("claude-haiku-5-5", "haiku", "2026-10-07T00:00:00Z")]
        self.minutes = 0.0                              # how far the clock of the cache has been put forward
        self.idle: float | None = None                  # close connections that have been idle for so long
        self.dead: set[int] = set()                     # connections in which questions vanish, as after a change of the network
        self.no_gzip = False                            # refuse packed questions ...
        self.refused_packs = 0                          # ... and count them
        self._cache: dict[str, tuple[float, float]] = {}        # start of a conversation -> (kept until, for how long)
        self._runner: web.AppRunner | None = None
        self.url = ""

    async def __aenter__(self) -> FakeClaude:
        app = web.Application(client_max_size=128 << 20)
        app.router.add_post("/v1/messages", self._messages)
        app.router.add_post("/v1/messages/count_tokens", self._count)
        app.router.add_get("/v1/models", self._list)
        app.router.add_get("/v1/models/{id}", self._one)
        self._runner = web.AppRunner(app, keepalive_timeout=75 if self.idle is None else self.idle, handler_cancellation=False, shutdown_timeout=0.1)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.url = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._runner.cleanup()

    # ---- the cheap questions

    def _stranger(self, r: web.Request) -> web.Response | None:
        if r.headers.get("anthropic-version") != "2026-10-21":
            return self._refuse(bad("anthropic-version: header is required"))
        if r.headers.get("authorization") != f"Bearer {GOOD_KEY}":
            return self._refuse(bad("API key is invalid.", "authentication_error", 401))
        return None

    def _note(self, r: web.Request) -> None:
        self.gets.append(r.path)
        self.opened.add(r.transport.get_extra_info("peername")[1])

    async def _list(self, r: web.Request) -> web.Response:
        self._note(r)
        return self._stranger(r) or web.json_response({"data": self.models, "has_more": False})

    async def _one(self, r: web.Request) -> web.Response:
        self._note(r)
        if refused := self._stranger(r):
            return refused
        m = next((m for m in self.models if m["id"] == r.match_info["id"]), None)
        return web.json_response(m) if m else self._refuse(bad(f"model: {r.match_info['id']}", "not_found_error", 404))

    async def _count(self, r: web.Request) -> web.Response:
        b = await r.json()
        return self._stranger(r) or web.json_response({"input_tokens": sum(PICTURE if x["type"] == "image" else _tokens(x["text"]) for x in _blocks(b))})

    @staticmethod
    def _refuse(a: Answer) -> web.Response:
        if isinstance(a.error, str):
            return web.Response(status=a.status, text=a.error, content_type="text/html", headers=a.headers)
        return web.json_response(a.error, status=a.status, headers={"request-id": "req_test"} | a.headers)

    # ---- the question

    async def _messages(self, r: web.Request) -> web.StreamResponse:
        if refused := self._stranger(r):
            return refused
        if r.transport.get_extra_info("peername")[1] in self.dead:
            while r.transport and not r.transport.is_closing():
                await asyncio.sleep(0.002)
            return web.Response()
        if self.no_gzip and "content-encoding" in r.headers:
            self.refused_packs += 1
            return self._refuse(bad("Unsupported Content-Encoding", code="request_body_encoding_unsupported"))
        body = await r.json()
        q = Asked(body, {k.lower(): v for k, v in r.headers.items()}, time.monotonic(), r.transport.get_extra_info("peername")[1])
        self.asked.append(q)
        if wrong := self._broken_rule(body):
            return self._refuse(bad(wrong))
        if body["model"] not in {m["id"] for m in self.models}:
            return self._refuse(bad(f"model: {body['model']}", "not_found_error", 404))
        a = self.script.pop(0) if self.script else Answer()
        if a.status != 200:
            return self._refuse(a)
        if a.hang:
            while not self._gone(r, q):
                await asyncio.sleep(0.002)
            return web.Response()
        q.usage = self._use_cache(body)
        head = {"id": f"msg_{len(self.asked)}", "type": "message", "role": "assistant", "model": body["model"], "content": [], "stop_reason": None}
        limits = {"anthropic-ratelimit-requests-limit": "4000", "anthropic-ratelimit-input-tokens-limit": "2000000",
                  "anthropic-ratelimit-output-tokens-limit": "400000", "request-id": "req_test"}
        if not body.get("stream"):
            text = [] if body["max_tokens"] == 0 else [{"type": "text", "text": "Yes"}]
            return web.json_response(head | {"content": text, "stop_reason": "max_tokens", "usage": q.usage | {"output_tokens": len(text)}}, headers=limits | a.headers)
        return await self._stream(r, q, a, head, limits | a.headers)

    async def _stream(self, r: web.Request, q: Asked, a: Answer, head: dict, headers: dict) -> web.StreamResponse:
        out = web.StreamResponse(headers={"content-type": "text/event-stream; charset=utf-8", "cache-control": "no-cache"} | headers)
        await out.prepare(r)
        n = 0

        async def send(kind: str, **p: Any) -> None:
            data = f"event: {kind}\ndata: {json.dumps({'type': kind} | p, ensure_ascii=False)}\n\n".encode()
            for i in range(0, len(data), a.chop or len(data)):
                if self._gone(r, q):
                    raise ConnectionResetError
                await out.write(data[i:i + (a.chop or len(data))])
                if a.chop:
                    await asyncio.sleep(0)

        async def nap(seconds: float) -> None:
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                if self._gone(r, q):
                    raise ConnectionResetError
                await asyncio.sleep(min(0.002, seconds))

        async def cut() -> None:
            await asyncio.sleep(0.05)                       # Windows throws away what has arrived but was not read yet
            await asyncio.sleep(0.03)                   # with the line Windows throws away what the other side has not read yet
            r.transport.abort()
            raise ConnectionResetError

        try:
            await send("message_start", message=head | {"usage": q.usage | {"output_tokens": 1}})
            if a.thought:
                await send("content_block_start", index=n, content_block={"type": "thinking", "thinking": "", "signature": ""})
                await send("content_block_delta", index=n, delta={"type": "thinking_delta", "thinking": ""})
                if a.drop == -1:
                    await cut()
                await send("content_block_delta", index=n, delta={"type": "signature_delta", "signature": _signature(q.body, len(q.body["messages"]))})
                await send("content_block_stop", index=n)
                n += 1
            await nap(a.first)
            await send("ping")
            words = [a.text[i:i + a.pieces] for i in range(0, len(a.text), a.pieces)]
            for k, w in enumerate([*words, None]):
                if a.drop == k:
                    await cut()
                if a.error and a.after == k:
                    await send("error", error=a.error["error"])
                    return out
                if w is None:
                    break
                if k == 0:
                    await send("content_block_start", index=n, content_block={"type": "text", "text": ""})
                await send("content_block_delta", index=n, delta={"type": "text_delta", "text": w})
                q.words_sent += 1
                await nap(a.pause)
            await nap(a.last)
            if words:
                await send("content_block_stop", index=n)
            await send("something_new", surprise=True)          # new kinds of events may come at any time
            await send("message_delta", delta={"stop_reason": a.stop, "stop_sequence": None} | ({"stop_details": a.details} if a.details else {}),
                       usage={"output_tokens": _tokens(a.text) + _tokens(a.thought) + 3})
            if a.drop == len(words) + 1:
                await cut()                                       # the very last event is missing
            await send("message_stop")
        except (ConnectionResetError, asyncio.CancelledError):
            q.hung_up_at = q.hung_up_at or time.monotonic()
        return out

    @staticmethod
    def _gone(r: web.Request, q: Asked) -> bool:
        gone = r.transport is None or r.transport.is_closing()
        if gone:
            q.hung_up_at = q.hung_up_at or time.monotonic()
        return gone

    # ---- the documented rules

    @staticmethod
    def _broken_rule(b: dict) -> str:
        for k in ("temperature", "top_p", "top_k"):
            if k in b:
                return f"{k}: Extra inputs are not permitted"
        if not isinstance(b.get("max_tokens"), int) or not b.get("messages"):
            return "max_tokens: Field required"
        if b["max_tokens"] == 0 and (b.get("stream") or b.get("thinking", {}).get("type") == "enabled"):
            return "max_tokens: 0 is not supported with stream"
        if b.get("output_config", {}).get("effort", "low") not in ("low", "medium", "high", "xhigh", "max"):
            return "output_config.effort: Input should be low, medium, high, xhigh or max"
        if b.get("thinking", {}).get("type") == "disabled" and "haiku" not in b["model"]:
            return '"thinking.type.disabled" is not supported for this model.'
        if b["messages"][0]["role"] != "user":
            return "messages: first message must use the \"user\" role"
        if b["messages"][-1]["role"] != "user":
            return "This model does not support assistant message prefill. The conversation must end with a user message."
        marks = []
        for i, block in enumerate(_blocks(b)):
            if block["type"] == "text" and not block["text"].strip():
                return "messages: text content blocks must contain non-whitespace text"
            if block["type"] == "image":
                raw = base64.b64decode(block["source"]["data"], validate=True)
                kind = "image/webp" if raw[8:12] == b"WEBP" else "image/png" if raw[:4] == b"\x89PNG" else "image/jpeg" if raw[:2] == b"\xff\xd8" else ""
                if kind != block["source"]["media_type"]:
                    return f"messages: image was specified using the {block['source']['media_type']} media type, but it appears to be {kind or 'no picture'}"
            if block["type"] == "thinking" and "cache_control" in block:
                return "messages: thinking.cache_control: Extra inputs are not permitted"
            if "cache_control" in block:
                marks.append(block["cache_control"].get("ttl", "5m"))
        if "thread" in b:
            return "thread: Extra inputs are not permitted"         # the stand-in knows no threads
        if "cache_control" in b:
            marks.append(b["cache_control"].get("ttl", "5m"))
        if len(marks) > 4:
            return "A maximum of 4 blocks with cache_control may be provided."
        if "1h" in marks and "5m" in marks and marks.index("5m") < len(marks) - 1 - marks[::-1].index("1h"):
            return "a ttl='1h' cache_control block must not come after a ttl='5m' cache_control block"
        for k, m in enumerate(b["messages"]):
            for j, block in enumerate(m["content"] if isinstance(m["content"], list) else []):
                if block["type"] == "thinking" and block["signature"] != _signature(b, k):
                    return f"messages.{k}.content.{j}: Invalid `signature` in `thinking` block. The block is bound to a different conversation."
        return ""

    # ---- the cache

    def _use_cache(self, b: dict) -> dict:
        """Tokens read, written and neither, by the published rules: an entry is written only at a mark, a mark finds what earlier
        questions wrote at most 20 positions back, reading an entry prolongs its life."""
        now, places, seen, h = time.monotonic() + self.minutes * 60, [], 0, hashlib.sha256(b["model"].encode())
        pictures = any(x["type"] == "image" for x in _blocks(b))
        n_system = len(b["system"]) if isinstance(b.get("system"), list) else bool(b.get("system"))
        for i, block in enumerate(_blocks(b)):
            if i == n_system:
                h.update(f"messages {pictures} {b.get('output_config')} {b.get('thinking')}".encode())    # these lose the messages, not the system prompt
            h.update(json.dumps({k: v for k, v in block.items() if k != "cache_control"}, sort_keys=True).encode())
            seen += PICTURE if block["type"] == "image" else _tokens(block.get("text", "")) if block["type"] == "text" else 60
            places.append((h.hexdigest(), seen, block.get("cache_control")))
        if "cache_control" in b:
            places[-1] = (*places[-1][:2], places[-1][2] or b["cache_control"])
        marks = [i for i, p in enumerate(places) if p[2]]
        a = -1
        for m in marks:
            found = next((i for i in range(m, max(-1, m - LOOK_BACK), -1) if self._cache.get(places[i][0], (0, 0))[0] > now), -1)
            a = max(a, found)
        for i in range(a + 1):
            if (e := self._cache.get(places[i][0])) and e[0] > now:
                self._cache[places[i][0]] = (now + e[1], e[1])
        at = lambda i: places[i][1] if i >= 0 else 0
        last = marks[-1] if marks and at(marks[-1]) >= LEAST else a
        hour = max([i for i in marks if places[i][2].get("ttl") == "1h" and i > a and at(i) >= LEAST], default=a)
        for i in marks:
            if at(i) >= LEAST:
                life = 3600 if places[i][2].get("ttl") == "1h" else 300
                self._cache[places[i][0]] = (now + max(life, self._cache.get(places[i][0], (0, 0))[1]), life)
        written = at(last) - at(a)
        return {"input_tokens": seen - at(max(last, a)), "cache_read_input_tokens": at(a), "cache_creation_input_tokens": written,
                "cache_creation": {"ephemeral_1h_input_tokens": at(hour) - at(a), "ephemeral_5m_input_tokens": written - at(hour) + at(a)}}


def _tokens(text: str) -> int:
    return round(len(text) / 2.5)


def _blocks(b: dict) -> list[dict]:
    """Everything that Claude reads, in its order."""
    s = b.get("system") or []
    out = [{"type": "text", "text": s}] if isinstance(s, str) else list(s)
    for m in b["messages"]:
        out += [{"type": "text", "text": m["content"]}] if isinstance(m["content"], str) else m["content"]
    return out


def _signature(b: dict, k: int) -> str:
    """What ties a thought to its past: the system prompt, every message before it, and the thought before it."""
    earlier, thought = [], ""
    for m in b["messages"][:k]:
        blocks = [{"type": "text", "text": m["content"]}] if isinstance(m["content"], str) else m["content"]
        for x in blocks:
            if x["type"] == "thinking":
                thought = x["signature"]
        earlier.append([m["role"], [{a: v for a, v in x.items() if a != "cache_control"} for x in blocks if x["type"] != "thinking"]])
    s = [{a: v for a, v in x.items() if a != "cache_control"} for x in b["system"]] if isinstance(b.get("system"), list) else b.get("system")
    return hashlib.sha256(json.dumps([s, earlier, thought], sort_keys=True).encode()).hexdigest()
