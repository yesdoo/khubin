"""A stand-in for OpenAI, for tests: the sign-in pages, the token endpoint, the model list and the Responses API of the ChatGPT plan.

It is as strict as the public documentation says and as people have found the real one to be (December 2026), so that a request
which passes here has a fair chance there. What it knows from where:

    parameters of the sign-in, scopes, addresses      developers.openai.com/siwc/token-sharing-open-source/sign-in
    refresh, revocation, life of the tokens           .../profiles-and-sessions, .../token-reference
    fields that are refused, store and stream         .../preview-limitations
    codes of errors                                   .../errors-and-recovery
    a body over 1 MiB gets a 503                      github.com/anomalyco/opencode/issues/54664
    a renewal before earliest_refresh_at is refused   github.com/openai/sign-in-with-chatgpt-devkit/issues/5
    a WebSocket remembers what was said on it         developers.openai.com/api/docs/guides/websocket-mode
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

import aiohttp
from aiohttp import web
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

RESOURCE = "https://api.openai.com/v1"
ALL = {"openid", "profile", "email", "offline_access", "resource.invoke", "chatgpt.tokens.use.direct"}
UNSUPPORTED = {"background", "conversation", "max_output_tokens", "max_tool_calls", "metadata", "moderation", "multi_agent", "prompt",
               "prompt_cache_retention", "safety_identifier", "temperature", "top_logprobs", "top_p", "truncation", "user",
               "prompt_cache_options", "generate"}
MODELS = [
    {"slug": "gpt-6.3-astra", "display_name": "GPT-6.3-Astra", "visibility": "list", "efforts": ["low", "medium"], "tiers": ["priority"]},
    {"slug": "gpt-6.2-sol", "display_name": "GPT-6.2-Sol", "visibility": "list", "efforts": ["low", "medium"], "tiers": ["priority"]},
    {"slug": "gpt-6.1-terra", "display_name": "GPT-6.1 Terra", "visibility": "list", "efforts": ["low", "medium"], "tiers": ["priority"]},
    {"slug": "gpt-6-luna", "display_name": "GPT-6-Luna", "visibility": "list", "efforts": ["low"], "tiers": []},
    {"slug": "words-only", "display_name": "Words only", "visibility": "list", "efforts": [], "tiers": [], "sees": ["text"]},
    {"slug": "codex-auto-review", "display_name": "Hidden", "visibility": "hide", "efforts": [], "tiers": []},
]


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class Key:
    def __init__(self, kid: str = "k1"):
        self.kid, self.private = kid, rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def public(self) -> dict:
        n = self.private.public_key().public_numbers()
        return {"kty": "RSA", "kid": self.kid, "use": "sig", "alg": "RS256", "n": b64(n.n.to_bytes(256)), "e": b64(n.e.to_bytes(3))}

    def sign(self, claims: dict, **head) -> str:
        what = b64(json.dumps({"alg": "RS256", "kid": self.kid, **head}).encode()) + "." + b64(json.dumps(claims).encode())
        return what + "." + b64(self.private.sign(what.encode(), padding.PKCS1v15(), hashes.SHA256()))


@dataclass
class Person:
    """Whoever sits in front of the browser, and what they decide there."""
    sub: str = "user-1"
    email: str = "person@example.com"
    name: str = "A Person"
    says: str = "yes"                                   # yes | no | no_plan


@dataclass
class StandIn:
    person: Person = field(default_factory=Person)
    key: Key = field(default_factory=Key)
    life: float = 3600                                  # of an access token
    soonest: float = 3240                               # after which it may be renewed
    answers: list = field(default_factory=list)         # one per request: text, or a dict of events/errors, see _answer
    first: float = 0.0                                  # seconds before the first word
    pace: float = 0.0                                   # seconds between two pieces
    sockets: object = True                              # True, or the status with which a WebSocket is refused, or a list of them for the next ones
    efforts: set = field(default_factory=lambda: {"none", "low", "medium", "high"})
    tiers: set = field(default_factory=lambda: {"priority", "default"})
    forge: dict = field(default_factory=dict)           # claims of the next ID token that are wrong, or {"key": another Key}
    token_trouble: list = field(default_factory=list)   # (status, body) for the next requests to the token endpoint
    slow: float = 0.0                                   # seconds between renewing a sign-in and telling so
    revoke_status: int = 200
    # what has happened
    asked: list = field(default_factory=list)           # the queries of the sign-in page
    granted: list = field(default_factory=list)         # the forms at the token endpoint
    revoked: list = field(default_factory=list)
    requests: list = field(default_factory=list)        # (http | ws, request, headers, size)
    broken_off: int = 0                                 # answers whose reader has gone away before the end
    lines: int = 0                                      # WebSockets opened so far
    live: set = field(default_factory=set)
    _clients: dict = field(default_factory=dict)        # client id -> sub
    _codes: dict = field(default_factory=dict)
    _refresh: dict = field(default_factory=dict)        # refresh token -> {client, sub, from, until}
    _access: dict = field(default_factory=dict)         # access token -> until

    async def start(self) -> str:
        app = web.Application(client_max_size=64 << 20)
        app.router.add_get("/api/accounts/authorize", self.authorize)
        app.router.add_post("/api/accounts/oauth/token", self.token)
        app.router.add_post("/api/accounts/oauth/revoke", self.revoke)
        app.router.add_get("/.well-known/jwks.json", self.keys)
        app.router.add_get("/v1/models", self.models)
        app.router.add_post("/v1/responses", self.http)
        app.router.add_get("/v1/responses", self.socket)
        self.runner = web.AppRunner(app, access_log=None, shutdown_timeout=0.2, handler_cancellation=True)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", 0).start()
        self.url = f"http://127.0.0.1:{self.runner.addresses[0][1]}"
        return self.url

    async def stop(self) -> None:
        for ws in list(self.live):
            await ws.close()
        await self.runner.cleanup()

    # ---- the sign-in page

    async def authorize(self, r: web.Request) -> web.Response:
        q = dict(r.query)
        self.asked.append(q)
        back = urlsplit(q.get("redirect_uri", ""))
        new = q.get("client_id") == "dynamic_agent_client"
        wrong = [what for what, ok in {
            "client_id": new or q.get("client_id") in self._clients,
            "agent_name_hint": bool(q.get("agent_name_hint")) == new,
            "ext_agent_host_id": re.fullmatch(r"urn:uuid:[0-9a-f-]{36}", q.get("ext_agent_host_id", "")),
            "response_type": q.get("response_type") == "code",
            "redirect_uri": back.scheme == "http" and back.hostname == "127.0.0.1" and back.port and back.path == "/auth/callback",
            "scope": set(q.get("scope", "").split()) == ALL,
            "resource": q.get("resource") == RESOURCE,
            "state": len(q.get("state", "")) >= 32,
            "nonce": len(q.get("nonce", "")) >= 32,
            "code_challenge": q.get("code_challenge_method") == "S256" and len(q.get("code_challenge", "")) == 43,
        }.items() if not ok]
        if wrong:
            return web.Response(status=400, text=f"wrong: {wrong}")
        come = {"state": q["state"], "iss": self.url}
        if self.person.says == "no":
            raise web.HTTPFound(f"{q['redirect_uri']}?{urlencode({**come, 'error': 'access_denied'})}")
        client = f"oaiapp_{secrets.token_urlsafe(16)}" if new else q["client_id"]
        self._clients.setdefault(client, self.person.sub)
        scope = ALL - ({"chatgpt.tokens.use.direct"} if self.person.says == "no_plan" else set())
        code = secrets.token_urlsafe(24)
        self._codes[code] = {"client": client, "q": q, "scope": scope, "person": self.person}
        raise web.HTTPFound(f"{q['redirect_uri']}?{urlencode({**come, 'code': code, 'scope': ' '.join(sorted(scope)), **({'client_id': client} if new else {})})}")

    async def token(self, r: web.Request) -> web.Response:
        form = dict(await r.post())
        self.granted.append(form)
        await asyncio.sleep(0.02)
        if self.token_trouble:
            status, body = self.token_trouble.pop(0)
            return web.json_response(body, status=status) if isinstance(body, dict) else web.Response(status=status, text=body)

        def no(word: str, **more) -> web.Response:
            return web.json_response({"error": word, **more}, status=400)

        if form.get("resource") != RESOURCE or form.get("client_id") not in self._clients:
            return no("invalid_client")
        if form.get("grant_type") == "authorization_code":
            c = self._codes.pop(form.get("code"), None)
            if not c or c["client"] != form["client_id"] or c["q"]["redirect_uri"] != form.get("redirect_uri") \
                    or b64(hashlib.sha256(form.get("code_verifier", "").encode()).digest()) != c["q"]["code_challenge"]:
                return no("invalid_grant")
            p, now = c["person"], int(time.time())
            forge = dict(self.forge)
            key = forge.pop("key", self.key)
            head = forge.pop("head", {})
            id_token = key.sign({"iss": self.url, "sub": p.sub, "aud": [c["client"]], "nonce": c["q"]["nonce"], "email": p.email,
                                 "name": p.name, "iat": now, "exp": now + 3600} | forge, **head)
            return self._give(c["client"], p.sub, c["scope"], id_token=id_token)
        if form.get("grant_type") == "refresh_token":
            t = self._refresh.pop(form.get("refresh_token"), None)
            if not t or t["client"] != form["client_id"] or not t["from"] <= time.time() <= t["until"]:
                return no("invalid_grant", error_reason="refresh_token_invalidated")
            new = self._give(t["client"], t["sub"], t["scope"])
            await asyncio.sleep(self.slow)
            return new
        return no("unsupported_grant_type")

    def _give(self, client: str, sub: str, scope: set, **more) -> web.Response:
        now, access, refresh = time.time(), secrets.token_urlsafe(40), secrets.token_urlsafe(40)
        self._access[access] = now + self.life
        self._refresh[refresh] = {"client": client, "sub": sub, "scope": scope, "from": now + self.soonest, "until": now + 30 * 86400}
        return web.json_response({"access_token": access, "refresh_token": refresh, "token_type": "Bearer", "expires_in": self.life,
                                  "earliest_refresh_at": now + self.soonest, "scope": " ".join(sorted(scope)), **more})

    async def revoke(self, r: web.Request) -> web.Response:
        form = dict(await r.post())
        self.revoked.append(form)
        self._refresh.pop(form.get("token"), None)
        return web.Response(status=self.revoke_status)

    async def keys(self, r: web.Request) -> web.Response:
        return web.json_response({"keys": [self.key.public()]})

    def expire(self) -> None:
        """Every access token of today is no longer good."""
        self._access.clear()

    # ---- the API

    def _bad_token(self, r: web.Request) -> bool:
        return self._access.get(r.headers.get("Authorization", "").removeprefix("Bearer "), 0) < time.time()

    async def models(self, r: web.Request) -> web.Response:
        if self._bad_token(r):
            return web.json_response({"error": {"code": "invalid_token", "message": "expired"}}, status=401)
        return web.json_response({"models": [{
            "slug": m["slug"], "display_name": m["display_name"], "visibility": m["visibility"], "supported_in_api": True,
            "input_modalities": m.get("sees", ["text", "image"]), "supported_reasoning_levels": [{"effort": e} for e in m["efforts"]],
            "service_tiers": [{"id": t, "name": "Fast"} for t in m["tiers"]]} for m in MODELS]})

    def _refused(self, q: dict, line: dict | None) -> tuple[int, dict] | None:
        def no(status: int, code: str, message: str = "", param: str = "") -> tuple[int, dict]:
            return status, {"error": {"type": "invalid_request_error", "code": code, "message": message or code, "param": param or None}}

        if q.get("store") is not False:
            return 400, {"detail": "Store must be set to false"}
        if bad := UNSUPPORTED & set(q):
            return no(400, "subscription_sharing_unsupported_capability", param=sorted(bad)[0])
        if not isinstance(q.get("input"), list) or not q["input"]:
            return 422, {"detail": [{"type": "list_type", "loc": ["body", "input"], "msg": "Input should be a valid list", "input": "words of the person"}]}
        if any(i.get("role") == "system" for i in q["input"]):
            return 400, {"detail": "System messages are not allowed"}
        if q.get("reasoning", {}).get("effort", "medium") not in self.efforts:
            return no(400, "unsupported_value", "Unsupported value", "reasoning.effort")
        if q.get("service_tier", "default") not in self.tiers:
            return 400, {"detail": f"Unsupported service_tier: {q['service_tier']}"}
        if q.get("model") not in {m["slug"] for m in MODELS}:
            return no(400, "model_not_found")
        if "previous_response_id" in q and (line is None or q["previous_response_id"] not in line):
            return no(400, "previous_response_not_found" if line is not None else "subscription_sharing_unsupported_capability", param="previous_response_id")
        return None

    def _answer(self) -> dict:
        """What comes now. A text is written piece by piece. A dict may say: {"text", "fail": {..}, "status", "body", "cut", "mute"},
        "events": given ones instead of an answer; "late": seconds before the first event; "dead": the line answers not even a ping."""
        a = self.answers.pop(0) if self.answers else "done\n"
        return {"text": a} if isinstance(a, str) else a

    async def _events(self, q: dict, a: dict, whole: list):
        await asyncio.sleep(a.get("late", 0))
        if "events" in a:
            for e in a["events"]:
                yield e
            return
        rid = f"resp_{secrets.token_hex(12)}"
        r = {"id": rid, "object": "response", "status": "in_progress", "model": q["model"], "output": []}
        yield {"type": "response.created", "response": r}
        await asyncio.sleep(self.first)
        written = []
        for text in a["text"] if isinstance(a.get("text"), list) else [a.get("text", "")]:
            yield {"type": "response.output_item.added", "output_index": 0, "item": {"type": "message", "role": "assistant", "content": []}}
            for piece in re.findall(r"\s*\S+\s?|\s+", text):
                yield {"type": "response.output_text.delta", "delta": piece, "obfuscation": "xxxx"}
                await asyncio.sleep(self.pace)
            written.append(text)
        if a.get("cut"):
            return
        if "fail" in a:
            yield {"type": "response.failed", "response": {**r, "status": "failed", "error": a["fail"]}}
            return
        out = [{"type": "message", "role": "assistant", "content": [{"type": "refusal", "refusal": a["refusal"]}] if "refusal" in a else [
            {"type": "output_text", "text": t}]} for t in written]
        yield {"type": "response.completed", "response": {**r, "status": "completed", "output": out, "usage": {
            "input_tokens": 100 * len(whole), "input_tokens_details": {"cached_tokens": 100 * (len(whole) - 1)}, "output_tokens": 7}}}

    async def http(self, r: web.Request) -> web.StreamResponse:
        raw = await r.read()
        self.requests.append(("http", {}, r.headers, len(raw)))
        if len(raw) > 1 << 20:
            return web.Response(status=503, text="upstream connect error or disconnect/reset before headers. reset reason: remote connection failure")
        if self._bad_token(r):
            return web.json_response({"error": {"code": "invalid_token", "message": "expired"}}, status=401)
        q = json.loads(raw)
        self.requests[-1] = ("http", q, r.headers, len(raw))
        if q.get("stream") is not True:
            return web.json_response({"detail": "Stream must be set to true"}, status=400)
        if refused := self._refused(q, None):
            return web.json_response(refused[1], status=refused[0])
        a = self._answer()
        if "status" in a:
            return web.Response(status=a["status"], text=a["body"] if isinstance(a["body"], str) else json.dumps(a["body"]))
        s = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await s.prepare(r)
        over = False
        try:
            async for e in self._events(q, a, q["input"]):
                await s.write(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode())
            over = True
            if not a.get("cut"):
                await s.write(b"data: [DONE]\n\n")
        finally:
            self.broken_off += not over
        return s

    async def socket(self, r: web.Request) -> web.StreamResponse:
        no = self.sockets.pop(0) if isinstance(self.sockets, list) and self.sockets else self.sockets
        if isinstance(no, int) and no is not True:
            return web.Response(status=no)
        if self._bad_token(r):
            return web.Response(status=401)
        ws = web.WebSocketResponse(max_msg_size=0)
        await ws.prepare(r)
        self.live.add(ws)
        self.lines += 1
        known: dict[str, list] = {}                     # what was said on this line, by the id of each answer
        writing: asyncio.Task | None = None

        async def write(q: dict, a: dict) -> None:
            whole = [*known.get(q.get("previous_response_id"), []), *q["input"]]
            if a.get("mute"):
                return
            async for e in self._events(q, a, whole):
                await ws.send_str(json.dumps(e))
                if e["type"] == "response.completed":
                    known[e["response"]["id"]] = [*whole, *e["response"].get("output", [])]
            if a.get("cut"):
                ws._req.transport.abort()

        try:
            async for m in ws:
                if m.type is not aiohttp.WSMsgType.TEXT:
                    break
                q = json.loads(m.data)
                self.requests.append(("ws", q, r.headers, len(m.data)))
                if writing and not writing.done():
                    await writing
                if q.pop("type") != "response.create" or "stream" in q:
                    refused = 400, {"error": {"code": "invalid_request_error", "message": "stream"}}
                elif self._bad_token(r):
                    refused = 401, {"error": {"code": "invalid_token", "message": "expired"}}
                else:
                    refused = self._refused(q, known)
                a = {} if refused else self._answer()
                if "dead" in a:
                    await asyncio.sleep(3600)           # nobody reads it any more: no pong either
                if "status" in a:
                    refused = a["status"], a["body"]
                if refused:
                    known.pop(q.get("previous_response_id"), None)
                    await ws.send_str(json.dumps({"type": "error", "status": refused[0], **refused[1]}))
                else:
                    writing = asyncio.create_task(write(q, a))
        finally:
            if writing and not writing.done():
                self.broken_off += 1
                writing.cancel()
            self.live.discard(ws)
        return ws
