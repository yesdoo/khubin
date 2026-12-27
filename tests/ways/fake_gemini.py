"""A stand-in for Google's server, for tests without a key: it speaks as the documentation of 26 December 2026 says the real one does,
and refuses what the real one refuses. It never talks to anybody but this computer.

    async with Fake() as g:
        g.next("click 500 500 \\"Save\\"\\nlook\\n")             # the answer to the next question, in small pieces
        g.next(error(503, "UNAVAILABLE", "The model is overloaded."))
        brain = GeminiBrain(system, KEY, (1456, 819), base=g.base)
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
from dataclasses import dataclass, field

from aiohttp import web

KEY = "AQ.test-key-for-the-stand-in"         # begins like a real one: Khubin sends no key of another maker
LEVELS = {"gemini-helium": "MINIMAL LOW MEDIUM HIGH XHIGH", "gemini-4-hydrogen": "LOW MEDIUM HIGH XHIGH", "gemini-4-neon": "LOW MEDIUM HIGH XHIGH",
          "gemini-3.8-flash": "LOW MEDIUM HIGH", "gemini-3.5-flash-lite": "MINIMAL LOW MEDIUM HIGH", "gemini-3.1-flash-lite": "MINIMAL LOW MEDIUM HIGH"}
FIELDS = {"systemInstruction", "contents", "generationConfig", "store", "safetySettings", "tools", "toolConfig", "cacheControl", "serviceTier", "labels"}


@dataclass
class Answer:
    """How to answer one question. chunks: texts, or whole events; every one is sent by itself, `pause` seconds after the last."""
    chunks: list = field(default_factory=list)
    pause: float = 0.0
    first: float = 0.0                                  # seconds before the first
    finish: str | None = "STOP"                         # None: the line breaks off
    status: int = 200
    body: object = None                                 # for an error
    usage: dict = field(default_factory=dict)
    bare: object = None                                 # an error in the middle of the stream: JSON over several lines, without "data:"
    end: bytes = b"\r\n\r\n"
    cut: int = 0                                        # send in pieces of so many bytes, whatever they tear apart


def error(status: int, name: str, message: str, details: list | None = None, in_list: bool = False) -> Answer:
    body = {"error": {"code": status, "message": message, "status": name} | ({"details": details} if details else {})}
    return Answer(status=status, body=[body] if in_list else body)


def quota(daily: bool, value: int, delay: str | None, free: bool = True, model: str = "gemini-helium", in_list: bool = False) -> Answer:
    what = f"Generate{'RequestsPerDay' if daily else 'RequestsPerMinute'}PerProjectPerModel" + ("-FreeTier" if free else "")
    details = [{"@type": "type.googleapis.com/google.rpc.Help", "links": [{"description": "Learn more", "url": "https://ai.google.dev/gemini-api/docs/rate-limits"}]},
               {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{
                   "quotaMetric": f"generativelanguage.googleapis.com/generate_content_{'free' if free else 'paid'}_tier_requests", "quotaId": what,
                   "quotaDimensions": {"location": "global", "model": model}, "quotaValue": str(value)}]}]
    if delay:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay})
    return error(429, "RESOURCE_EXHAUSTED", "You exceeded your current quota, please check your plan and billing details.", details, in_list)


BAD_KEY = error(400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key.", [         # a key of the old kind (AIza...)
    {"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "API_KEY_INVALID", "domain": "googleapis.com", "metadata": {"service": "generativelanguage.googleapis.com"}}])
# A key of the new kind (AQ., all since 28 May 2026) that is wrong, or made less than a minute ago: word for word as quoted in topic 217919 of Google's forum.
BAD_NEW_KEY = error(401, "UNAUTHENTICATED", "API key not valid. Please pass a valid API key.", [
    {"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "ACCESS_TOKEN_TYPE_UNSUPPORTED", "metadata": {
        "service": "generativelanguage.googleapis.com", "method": "google.ai.generativelanguage.v1beta.ModelService.ListModels"}}])
# Google has no room; no limit is named because none was reached (topic 177317, a key that pays).
NO_ROOM = error(429, "RESOURCE_EXHAUSTED", "Resource has been exhausted (e.g. check quota).")
BUSY = error(503, "UNAVAILABLE", "gemini-helium is currently experiencing high demand, spikes in demand are usually temporary. Please try again later.")


def camel(x: object) -> object:
    """Google's JSON knows every field by two names, mimeType and mime_type; its own library uses both in one message."""
    if isinstance(x, dict):
        return {re.sub(r"_([a-z])", lambda m: m[1].upper(), k): camel(v) for k, v in x.items()}
    return [camel(v) for v in x] if isinstance(x, list) else x


class Fake:
    def __init__(self, key: str = KEY):
        self.key = key
        self.answers: list[Answer] = []
        self.asked: list[dict] = []                     # the questions as they came: {"model", "body", "headers"}
        self.looked: list[str] = []                     # models that were looked up
        self.wrong: list[str] = []                      # what the real server would have refused
        self.hung_up = 0                                # answers whose reader has gone away
        self.lines = 0                                  # connections opened
        self.gone: set[str] = set()                     # models that do not exist any more
        self.models = list(LEVELS)
        self.look_up: Answer | None = None              # an error for everything but questions
        self.slam = 0                                   # so many questions are answered by closing the line

    def next(self, *answers: Answer | str) -> None:
        for a in answers:
            self.answers.append(a if isinstance(a, Answer) else Answer([a[i:i + 7] for i in range(0, len(a), 7)]))

    async def __aenter__(self) -> Fake:
        app = web.Application(client_max_size=30 * 1024 * 1024)
        app.router.add_get("/v1/models", self._list)
        app.router.add_get("/v1/models/{model}", self._get)
        app.router.add_post("/v1/models/{call}", self._post)
        self._runner = web.AppRunner(app, handler_cancellation=True, keepalive_timeout=30)
        await self._runner.setup()
        make = self._runner.server.__call__

        def counting():
            self.lines += 1
            return make()

        self._server = await asyncio.get_running_loop().create_server(counting, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}/v1"
        return self

    async def __aexit__(self, *_) -> None:
        self._server.close()
        await self._runner.cleanup()

    # ---- the free questions

    def _refuse(self, req: web.Request) -> web.Response | None:
        if "key" in req.query:
            self.wrong.append("the key stood in the address")
        if self.look_up and req.method == "GET":
            return web.json_response(self.look_up.body, status=self.look_up.status)
        if req.headers.get("x-goog-api-key") != self.key:
            return web.json_response(BAD_KEY.body, status=400)
        return None

    async def _list(self, req: web.Request) -> web.Response:
        if r := self._refuse(req):
            return r
        at = int(req.query.get("pageToken") or 0)       # two pages, to be sure that both are read
        some = self.models[at:at + 4]
        more = {"nextPageToken": str(at + 4)} if at + 4 < len(self.models) else {}
        return await self._in_pieces(req, {"models": [{"name": f"models/{m}", "description": "What it is good for. " * 40,
                                                       "supportedGenerationMethods": ["generateContent", "countTokens"]} for m in some]} | more)

    async def _in_pieces(self, req: web.Request, body: dict, status: int = 200) -> web.StreamResponse:
        """As Google sends it: whoever reads only once gets the first few kB."""
        out, data = web.StreamResponse(status=status, headers={"Content-Type": "application/json; charset=UTF-8"}), json.dumps(body, indent=2).encode()
        await out.prepare(req)
        for i in range(0, len(data), 700):
            await out.write(data[i:i + 700])
            await asyncio.sleep(0.001)
        await out.write_eof()
        return out

    async def _get(self, req: web.Request) -> web.Response:
        if r := self._refuse(req):
            return r
        m = req.match_info["model"]
        self.looked.append(m)
        if m in self.gone or m not in LEVELS:
            return web.json_response(error(404, "NOT_FOUND", f"models/{m} is not found for API version v1").body, status=404)
        return web.json_response({"name": f"models/{m}", "inputTokenLimit": 1048576, "outputTokenLimit": 65536, "thinking": True})

    # ---- a question

    def _check(self, model: str, b: dict) -> str:
        """What the documentation says is an error 400."""
        if strange := set(b) - FIELDS:
            return f"Unknown name {sorted(strange)}"
        g = b.get("generationConfig") or {}
        level = (g.get("thinkingConfig") or {}).get("thinkingLevel", "").upper()
        if level and level not in LEVELS[model].split():
            return f"Thinking level {level} is not supported for this model."
        for gone in ("temperature", "topP", "topK", "candidateCount", "thinkingBudget"):
            if gone in g or gone in (g.get("thinkingConfig") or {}):
                self.wrong.append(f"{gone} is no longer in use")
        contents = b.get("contents") or []
        if not contents or contents[-1].get("role") != "user":
            return "The last message has to come from the user."
        for i, c in enumerate(contents):
            if c.get("role") != ("user" if i % 2 == 0 else "model"):
                return "Roles have to alternate."
            if not c.get("parts"):
                return "contents.parts must not be empty."
            for p in c["parts"]:
                if "text" in p and not p["text"]:
                    return "Empty text."
                if d := p.get("inlineData"):
                    if d.get("mimeType") != "image/jpeg" or base64.b64decode(d.get("data", "").translate({45: 43, 95: 47}), validate=True)[:2] != b"\xff\xd8":
                        return "Unable to process input image."
                if (r := p.get("mediaResolution")) and "inlineData" not in p:
                    return f"mediaResolution {r} without media"
        if b.get("store") is not False:
            self.wrong.append("the pictures of the screen would be kept in the project's logs")
        return ""

    async def _post(self, req: web.Request) -> web.StreamResponse:
        if r := self._refuse(req):
            return r
        if self.slam:
            self.slam -= 1
            req.transport.abort()
            return web.Response()
        model, _, method = req.match_info["call"].partition(":")
        body = camel(await req.json())
        self.asked.append({"model": model, "method": method, "body": body, "headers": dict(req.headers)})
        if model in self.gone or model not in LEVELS:
            return web.json_response(error(404, "NOT_FOUND", f"models/{model} is not found for API version v1").body, status=404)
        if wrong := self._check(model, body):
            self.wrong.append(wrong)
            return web.json_response(error(400, "INVALID_ARGUMENT", wrong).body, status=400)
        a = self.answers.pop(0) if self.answers else Answer(["done\n"])
        if a.status != 200:
            return await self._in_pieces(req, a.body, a.status)
        if method == "generateContent":
            return web.json_response({"candidates": [{"content": {"parts": [{"text": "".join(map(str, a.chunks))}], "role": "model"}, "finishReason": a.finish}]})
        if req.query.get("alt") != "sse":
            self.wrong.append("without alt=sse the answer is one long list")
        out = web.StreamResponse(headers={"Content-Type": "text/event-stream", "x-gemini-service-tier": "standard"})
        await out.prepare(req)
        pictures = sum("inlineData" in p for c in body["contents"] for p in c["parts"])
        use = {"promptTokenCount": 2100 + 1120 * pictures, "totalTokenCount": 2100 + 1120 * pictures} | a.usage

        async def send(data: bytes) -> None:
            for i in range(0, len(data), a.cut or len(data)):
                await out.write(data[i:i + (a.cut or len(data))])
                if a.cut:
                    await asyncio.sleep(0)

        try:
            if a.first:
                await asyncio.sleep(a.first)
            for i, c in enumerate(a.chunks):
                if i and a.pause:
                    await asyncio.sleep(a.pause)
                e = c if isinstance(c, dict) else {"candidates": [{"content": {"parts": [{"text": c}], "role": "model"}, "index": 0}], "usageMetadata": use,
                                                   "modelVersion": model, "responseId": "mAitaLmkHPPlz7IPvtfUqQ4"}
                await send(b"data: " + json.dumps(e, ensure_ascii=False).encode() + a.end)
            if a.bare:
                await send(json.dumps(a.bare, indent=2).encode() + b"\n")
            elif a.finish is None:
                req.transport.close()
                return out
            else:
                e = {"candidates": [{"content": {"parts": [{"text": "", "thoughtSignature": "c2lnbmF0dXJl"}], "role": "model"}, "finishReason": a.finish, "index": 0}],
                     "usageMetadata": use | {"candidatesTokenCount": use.get("candidatesTokenCount", 40)}, "modelVersion": model}
                await send(b"data: " + json.dumps(e).encode() + a.end)
            await out.write_eof()
        except (ConnectionResetError, asyncio.CancelledError):
            self.hung_up += 1
            raise
        return out
