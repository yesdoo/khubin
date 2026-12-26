"""ChatGPT behind Khubin: the person signs in with their own ChatGPT account, and their plan pays.

OpenAI calls it "Sign in with ChatGPT", and the part used here "ChatGPT plan usage" for open-source apps that run on the person's
own computer: https://developers.openai.com/siwc/token-sharing-open-source (as of 26 December 2026). There is no key, no secret
and no registration of ours. The first sign-in of a person makes a registration that belongs to their account; we keep its id, so
that they do not find a second Khubin in their ChatGPT settings after the next sign-in.

    Account         signing in and out, keeping the sign-in alive, the models of this account
    ChatGPTBrain    one conversation
    PlanBrain       the same as the program uses it, with the account of the person

Written from OpenAI's public documentation. Their DevKit does the same in TypeScript, but its licence forbids commercial use, so
nothing may be taken from it.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import inspect
import json
import logging
import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import aclosing, asynccontextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, AsyncIterator, Callable, ClassVar, Mapping, Sequence
from urllib.parse import parse_qs, urlencode

import aiohttp
from aiohttp import web

try:
    from compression import zstd                        # Python 3.14
except ImportError:
    try:
        from backports import zstd                      # type: ignore[no-redef]
    except ImportError:
        zstd = None                                     # type: ignore[assignment]

from ... import __version__, host
from ...host.kept_file import KeptFile, folder
from ..brain import FINAL, Both, Brain, BrainError, Check, Usage
from . import keys
from .keys import on_a_desk  # noqa: F401  (the bench asks the file of a brain for it)
from .net import trusted, way_out
from .way import ASKING, GONE, Step, Taken, Tell, Way, refused

log = logging.getLogger("khubin.chatgpt")                # never a token, an address or a word of the person

RESOURCE = "https://api.openai.com/v1"
PLAN = "chatgpt.tokens.use.direct"                      # the permission that makes the person's plan pay
SCOPES = f"openid profile email offline_access resource.invoke {PLAN}"
NEWCOMER = "dynamic_agent_client"                       # stands for "this account has no Khubin yet", only ever in a first sign-in
USAGE_PAGE = "https://chatgpt.com/settings/usage"       # the only place that shows what is left of the plan, and where they limit us
PATIENCE = 20                                           # seconds that a question waits for the sign-in to be renewed
# What a refresh token that can never be used again is answered with.
WORN_OUT = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired", "refresh_token_invalidated",
            "refresh_token_reused"}


# ---------------------------------------------------------------- what goes wrong


# What the person reads, in Thai and in English: what is wrong, and what to do about it. What is not here has its words in core/texts.py.
WORDS: dict[str, tuple[Both, Both | None]] = {
    "signed_out": (("ต้องเชื่อมต่อ ChatGPT อีกครั้ง", "ChatGPT has to be connected again"), ("กดเชื่อมต่อในการตั้งค่า", "Press Connect in Settings")),
    "not_allowed": (("บัญชี ChatGPT นี้ใช้กับคู่บินไม่ได้", "This ChatGPT account cannot be used with Khubin"),
                    ("ต้องเป็นแพ็กเกจแบบเสียเงิน (Plus หรือ Pro) ถ้าเป็นบัญชีบริษัท ผู้ดูแลต้องอนุญาตคู่บินก่อน",
                     "It needs a paid plan (Plus or Pro). With a company account, the administrator has to allow Khubin first")),
    "no_plan": (("เข้าสู่ระบบแล้ว แต่ยังไม่ได้อนุญาตให้ใช้แพ็กเกจ ChatGPT", "Signed in, but Khubin may not use your ChatGPT plan yet"),
                ("เชื่อมต่ออีกครั้ง แล้วกดอนุญาต", "Connect again and allow it")),
    "declined": (("ยกเลิกแล้ว ยังไม่ได้เชื่อมต่อ", "Cancelled. Not connected"), None),
    "cancelled": (("ยกเลิกแล้ว ยังไม่ได้เชื่อมต่อ", "Cancelled. Not connected"), None),
    "timed_out": (("ไม่มีใครตอบในเบราว์เซอร์ ยังไม่ได้เชื่อมต่อ", "Nobody has finished it in the browser. Not connected"), None),
    "other_account": (("คนละบัญชีกับที่เชื่อมไว้", "This is another account than the connected one"), ("เลือก “ใช้บัญชีอื่น” ถ้าต้องการเปลี่ยน", "Choose “Another account” to change it")),
    "limit": (("ใช้ถึงขีดจำกัดของ ChatGPT แล้ว", "ChatGPT usage limit reached"),
              ("ดูว่าจะใช้ได้อีกเมื่อไร หรือปรับเพดานของคู่บินที่ chatgpt.com/settings/usage", "See when it resets, or change the limit for Khubin, at chatgpt.com/settings/usage")),
    "refused": (("OpenAI หยุดคำขอนี้", "OpenAI has stopped this request"), None),
    "overloaded": (("ตอนนี้ ChatGPT ไม่ว่าง รอสักครู่แล้วลองใหม่", "ChatGPT is busy. Try again in a moment"), None),
}


class Trouble(BrainError):
    """code, besides those of BrainError:

    signed_out     the sign-in has ended
    not_allowed    this account, its plan, its company or its country may not be used here
    and from signing in:
    declined       they pressed Cancel in the browser
    no_plan        they signed in but did not allow us to use their plan
    other_account  they signed in with another account than the one that is registered
    timed_out      nobody has finished it
    cancelled      a newer sign-in has taken over

    reason, about, status: OpenAI's own word for it, the field of our request that it is about, and the number of the answer.
    """

    def __init__(self, code: str, message: str = "", *, reason: str = "", about: str = "", status: int = 0):
        says, fix = WORDS.get(code, (None, None))
        super().__init__(code, " ".join(x for x in (reason, message) if x), says=says, fix=fix, final=code in FINAL or code in ("signed_out", "not_allowed"))
        self.reason, self.about, self.status = reason, about, status


REASONS = {
    "subscription_sharing_usage_limit_exceeded": "limit",       # of the plan, or of what the person allows Khubin per week
    "subscription_sharing_workplace_individual_usage_limit_exceeded": "limit",
    "subscription_sharing_user_not_eligible": "not_allowed",
    "subscription_sharing_client_not_enabled": "not_allowed",
    "subscription_sharing_route_not_supported": "not_allowed",
    "chatpass_v2_scope_not_authorized": "not_allowed",
    "chatpass_v2_invalid_authorization_context": "not_allowed",
    "subscription_sharing_invalid_user": "signed_out",
    "token_expired": "signed_out",                              # also for a young one, after a change of the plan
    "subscription_sharing_usage_unavailable": "overloaded",
    "subscription_sharing_user_unavailable": "overloaded",
    "server_is_overloaded": "overloaded",
    "server_error": "overloaded",
    "slow_down": "overloaded",
    "rate_limit_exceeded": "overloaded",
    "insufficient_quota": "limit",
    "context_length_exceeded": "too_long",
    "misalignment_policy_violation": "refused",                 # OpenAI has stopped the conversation: do not try again by ourselves
    "content_filter": "refused",
    "image_content_policy_violation": "refused",
    "bio_policy": "refused",
    "cyber_policy": "refused",
}


def explain(status: int, body: object) -> Trouble:
    """What OpenAI has answered instead of doing what we asked for, as one of our codes."""
    page = False
    if isinstance(body, (bytes, str)):
        try:
            body = json.loads(body)
        except ValueError:
            body, page = {}, True                                # a page of whoever stands in between, and not OpenAI's own words
    for _ in range(4):      # {"error": {..}}, {"error": "word"}, {"detail": "words"}, {"detail": [{..}]}, {"response": {"error": {..}}}
        inner = next((body[k] for k in ("response", "error", "detail") if isinstance(body.get(k), (dict, list)) and body[k]),
                     None) if isinstance(body, dict) else None
        if inner is None:
            break
        body = inner[0] if isinstance(inner, list) else inner
    b = body if isinstance(body, dict) else {}
    word = b.get("error") if isinstance(b.get("error"), str) else b.get("code") if isinstance(b.get("code"), str) else ""
    reason = word.replace("subscription_sharing_v2_", "subscription_sharing_")
    said_ = next((b[k] for k in ("message", "detail", "msg", "error_description") if isinstance(b.get(k), str)), "")
    about = b.get("param") or ".".join(str(x) for x in b.get("loc") or ())
    code = REASONS.get(reason)
    if not code and page and status < 500 and status not in (401, 413, 429):
        code, reason = "network", "a_page"      # a VPN that is not let in, a hotel, a filter: that says nothing about the account
    if not code:
        code = {400: "unknown", 401: "signed_out", 403: "not_allowed", 413: "too_long", 422: "unknown", 429: "overloaded"}.get(
            status, "overloaded" if status >= 500 else "unknown")
    return Trouble(code, f"{said_[:200]} ({status})" if status else said_[:200], reason=reason, about=str(about), status=status)


def _offline(e: Exception) -> Trouble:
    return Trouble("network", f"{type(e).__name__}: {e}"[:200])


# ---------------------------------------------------------------- the account


@dataclass(frozen=True)
class Places:
    """Where OpenAI is. The tests put their stand-in here."""
    auth: str = "https://auth.openai.com"               # also the name it signs with
    api: str = "https://api.openai.com/v1"              # never chatgpt.com/backend-api: that is for OpenAI's own programs


@dataclass(frozen=True)
class Model:
    id: str
    name: str
    efforts: tuple[str, ...] = ()
    fast: bool = False                  # it can be had at a higher speed, which uses more of the plan


class Account:
    """The person's ChatGPT account.

    kept:   what `save` was given last, or None. It holds their sign-in: keep it like a password, on this computer only.
    save:   called with everything that has to be kept, whenever something changes; may be async. kept_file.py has one.
    app:    our name, the same in every installation. The person sees it in the browser and in their ChatGPT settings.
    browse: opens an address in the person's browser.
    file:   where `save` puts it (KeptFile), so that several processes can share the sign-in: OpenAI wants renewals one after the other
            ("so two processes do not race a rotating token"), and whoever comes second has to use what the first one got.
    """

    def __init__(self, kept: dict | None, save: Callable[[dict], object], *, app: str = "Khubin", browse: Callable[[str], object],
                 places: Places = Places(), file: KeptFile | None = None):
        self._file, self._written = file, True          # _written: the file holds what we hold
        self.kept = dict(kept or {})    # host client | subject email name id_token | access refresh ends renew | consent
        if not _whole(self.kept):
            for k in ("access", "refresh", "ends", "renew"):    # half a sign-in is none
                self.kept.pop(k, None)
            for k in ("host", "client", "email", "id_token"):
                if not isinstance(self.kept.get(k, ""), str):
                    del self.kept[k]
        self.without: set[tuple[str, str]] = set()      # (model, "none" or "fast") that this account was refused, so that nobody asks again
        self.places, self.app = places, app
        self.plain_until = 0.0          # until then no WebSocket is tried, because it did not get through from here
        self._save, self._browse, self._agent = save, browse, f"{app}/{__version__}"
        self._http: aiohttp.ClientSession | None = None
        self._attempt: tuple[asyncio.Future, str] | None = None
        self._renewing: asyncio.Task | None = None
        self._watching: asyncio.Task | None = None
        self._models: tuple[float, list[Model]] = 0.0, []

    @property
    def signed_in(self) -> bool:
        return bool(self.kept.get("access"))

    @property
    def http(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(
                headers={"User-Agent": self._agent}, proxy=way_out(self.places.api),
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=10),
                connector=aiohttp.TCPConnector(ssl=trusted(), keepalive_timeout=90))
        return self._http

    async def close(self) -> None:
        if self._renewing and not self._renewing.done():
            await asyncio.wait([self._renewing], timeout=5)     # the old token is used up: do not leave without the new one
        for task in (self._watching, self._renewing):
            if task:
                task.cancel()
        if self._http:
            await self._http.close()

    async def _keep(self, record: dict) -> None:
        self.kept = record
        try:
            if inspect.isawaitable(r := self._save(dict(record))):
                await r
            self._written = True
        except Exception as e:                                  # it still works until Khubin is closed
            self._written = False
            log.warning("the ChatGPT sign-in could not be saved: %s", type(e).__name__)

    def _look(self) -> bool:
        """Has another process of ours renewed the sign-in, ended it, or made a new one? Then that is ours too."""
        if not self._file or not self._written:                 # what could not be written is newer than the file
            return False
        there = self._file.load()
        if there is None or there.get("refresh") == self.kept.get("refresh") or there.get("access") and not _whole(there):
            return False
        self.kept, self._models = there, (0.0, [])
        return True

    @asynccontextmanager
    async def _alone(self) -> AsyncIterator[None]:
        """Only one process at a time. The system lets go of it by itself when a process dies."""
        held = None
        end = time.monotonic() + 130                            # a renewal may take 120 seconds
        while self._file and (held := self._file.take()) is None:
            if time.monotonic() > end:
                raise Trouble("network", reason="renewal_is_slow")
            await asyncio.sleep(0.1)
        try:
            yield
        finally:
            if held:
                held.close()

    # ---- signing in

    async def sign_in(self, show: Callable[[str], object] | None = None, *, other: bool = False, seconds: float = 600) -> None:
        """Open the browser, and wait until the person has allowed us to use their plan.

        show:   gets the address as well, for a computer on which no browser opens. They can open it on any device. The browser
                there ends on an address that it cannot reach, beginning with 127.0.0.1: hand that to `paste`.
        other:  another account than the one we have. That one stays until the new one is there.
        """
        self._give_up_waiting()                                 # they have closed the page and begin again
        known = {} if other else self.kept
        client = known.get("client", "")
        host = self.kept.get("host") or f"urn:uuid:{uuid.uuid4()}"      # names this installation, not the person
        state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        loop = asyncio.get_running_loop()
        came = loop.create_future()                             # what the browser comes back with
        ended = loop.create_future()                            # only when all has gone well does the page in the browser say so
        mine = self._attempt = came, state
        where, way, hint = "", f"/{secrets.token_urlsafe(16)}", ""

        async def away(request: web.Request) -> web.Response:
            nonlocal hint
            more, hint = hint, ""                               # only for the first to come; after that the account is chosen by hand
            return web.Response(status=302, headers={"Location": address + more, "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

        async def back(request: web.Request) -> web.Response:
            if request.host != where or not self._arrived(dict(request.query)):
                raise web.HTTPBadRequest(text="This is not the answer that is waited for here.")       # anybody can knock: wait on
            page = web.Response(text=_page(self.app, await asyncio.shield(ended)), content_type="text/html", headers={
                "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"})
            page.force_close()
            return page

        door = web.Application()
        door.router.add_get("/auth/callback", back, allow_head=False)
        door.router.add_get(way, away, allow_head=False)
        runner = web.AppRunner(door, access_log=None, handle_signals=False, shutdown_timeout=2)
        try:
            try:
                await runner.setup()
                await web.TCPSite(runner, "127.0.0.1", 0).start()       # any free port: 1455 is often taken by Codex
            except OSError as e:
                raise Trouble("unknown", f"this computer lets nobody listen on 127.0.0.1: {e.strerror or type(e).__name__}") from None
            where = f"127.0.0.1:{runner.addresses[0][1]}"
            redirect = f"http://{where}/auth/callback"
            query = {
                "client_id": client or NEWCOMER, "response_type": "code", "redirect_uri": redirect, "scope": SCOPES,
                "resource": RESOURCE, "state": state, "nonce": nonce, "code_challenge_method": "S256",
                "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()), "ext_agent_host_id": host}
            if not client:
                query["agent_name_hint"] = self.app
            elif known.get("consent"):
                query["prompt"] = "consent"                     # last time they did not allow the plan: ask once more
            if known.get("email"):
                query["login_hint"] = known["email"]
            address = f"{self.places.auth}/api/accounts/authorize?{urlencode(query)}"
            if show:
                show(address)
            opened = address
            if known.get("id_token"):                           # with it they need not even choose the account; but it holds their name,
                hint = f"&{urlencode({'id_token_hint': known['id_token']})}"        # and everybody can see what programs are started with
                opened = f"http://{where}{way}"
            threading.Thread(target=_quietly, args=(self._browse, opened), daemon=True).start()     # may return late, or never
            try:
                async with asyncio.timeout(seconds):
                    got = await came
            except TimeoutError:
                raise Trouble("timed_out") from None
            except asyncio.CancelledError:
                if came.cancelled() and self._attempt is not mine:
                    raise Trouble("cancelled") from None
                raise
            await self._finish(mine, got, known, client, host, nonce, {"code_verifier": verifier, "redirect_uri": redirect})
            ended.set_result(True)
        finally:
            if not ended.done():
                ended.set_result(False)
            if self._attempt is mine:
                self._attempt = None
            await runner.cleanup()

    def paste(self, address: str) -> bool:
        """The address on which a browser on another device has ended. False: it does not belong to this sign-in."""
        return self._arrived({k: v[0] for k, v in parse_qs(address.strip().partition("?")[2]).items()})

    def _give_up_waiting(self) -> None:
        if self._attempt:
            waiting, self._attempt = self._attempt[0], None
            waiting.cancel()

    def _arrived(self, came: dict) -> bool:
        waiting, state = self._attempt or (None, "")
        if not waiting or not hmac.compare_digest(came.get("state", "").encode(), state.encode()):
            return False
        if not waiting.done():
            waiting.set_result(came)
        return True

    async def _finish(self, mine: tuple, got: dict, known: dict, client: str, host: str, nonce: str, proof: dict) -> None:
        """The person has decided. Exchange what the browser brought for the sign-in itself."""
        if got.get("iss", self.places.auth) != self.places.auth:
            raise Trouble("unknown", "somebody else has answered")
        if word := got.get("error"):
            raise Trouble("declined" if word == "access_denied" else "unknown", word[:100])
        issued = got.get("client_id") or client
        if not got.get("code") or issued in ("", NEWCOMER) or client and issued != client:
            raise Trouble("unknown", "ChatGPT has not completed the registration")
        if not self.kept.get("client"):         # before the exchange, which may fail: the next try must not register once more
            await self._keep({"host": host, "client": issued})
        try:
            tokens = await self._grant({"grant_type": "authorization_code", "client_id": issued, "code": got["code"], **proof})
        except Trouble as e:
            if e.reason == "invalid_client":    # ChatGPT does not know this registration any more: the next try makes a new one
                e = Trouble("signed_out", reason=e.reason)
                if self.kept.get("client") == issued:
                    await self._keep({"host": host})
            elif e.code == "unknown" and e.status == 400:       # a bare 400 for a code that is seconds old: so accounts without a paid plan
                e = Trouble("not_allowed", status=400)          # are turned down, after all has looked well (github.com/anomalyco/opencode/issues/70594)
            raise e from None
        new, before = {"host": host, "client": issued, **_times(tokens)}, self.kept
        try:
            who = await self._who(tokens, issued, nonce)
            person = {"subject": who["sub"], "email": who.get("email") or "", "name": who.get("name") or "", "id_token": tokens["id_token"]}
            if known.get("subject", who["sub"]) != who["sub"]:
                raise Trouble("other_account")
            if self._attempt is not mine:                       # they have pressed "sign out" or begun anew while we were busy
                raise Trouble("cancelled")
            if PLAN not in str(tokens.get("scope", "")).split():
                if not before.get("access") or before["client"] == issued:      # another account that we have goes on
                    await self._keep({"host": host, "client": issued, **person, "consent": True})
                    await self._revoke(before)
                raise Trouble("no_plan")
        except BrainError:
            await self._revoke(new)                             # nobody needs this one
            raise
        await self._keep(new | person)
        self._models = 0.0, []
        self.stay()
        if before["client"] != issued:                          # the other account's would be good for another 30 days
            await self._revoke(before)

    async def _grant(self, form: dict, seconds: float = 30) -> dict:
        try:
            async with self.http.post(f"{self.places.auth}/api/accounts/oauth/token", data={**form, "resource": RESOURCE},
                                      headers={"Accept": "application/json"}, allow_redirects=False,
                                      timeout=aiohttp.ClientTimeout(total=seconds, sock_connect=10)) as r:
                raw = await r.read()
        except (aiohttp.ClientError, TimeoutError) as e:
            raise _offline(e) from None                         # without the original: it knows the form, and that holds the secrets
        try:
            tokens = json.loads(raw)
        except ValueError:
            tokens = {}
        if r.status != 200 or not isinstance(tokens, dict) or not isinstance(tokens.get("access_token"), str):
            raise explain(r.status, raw)
        try:                                                    # their clock, because the one of this computer may be wrong
            tokens["now"] = parsedate_to_datetime(r.headers["Date"]).timestamp()
        except (KeyError, ValueError):
            tokens["now"] = time.time()
        return tokens

    async def _who(self, tokens: dict, client: str, nonce: str) -> dict:
        """Who has signed in: signed by OpenAI, meant for this registration, and for this very attempt."""
        try:
            keys = (await self._get(f"{self.places.auth}/.well-known/jwks.json"))["keys"]
            who = _signed(str(tokens.get("id_token")), keys)
            to = who["aud"] if isinstance(who["aud"], list) else [who["aud"]]
            right = who["iss"] == self.places.auth and client in to and who.get("azp", client if len(to) == 1 else "") == client \
                and who["nonce"] == nonce and who["exp"] > tokens["now"] - 5 and isinstance(who["sub"], str) and who["sub"]
        except (KeyError, TypeError, ValueError, AttributeError):
            right = False
        if not right:
            raise Trouble("unknown", "it could not be verified who has signed in")
        return who

    async def _get(self, url: str, token: str = "", again: bool = True) -> dict:
        try:
            async with self.http.get(url, headers={"Authorization": f"Bearer {token}"} if token else {}, allow_redirects=False,
                                     timeout=aiohttp.ClientTimeout(total=20)) as r:
                raw = await r.read()
            if r.status != 200:
                raise explain(r.status, raw)
            return json.loads(raw)
        except (aiohttp.ClientError, TimeoutError) as e:
            trouble = _offline(e)
        except ValueError:
            trouble = Trouble("overloaded", "an answer that cannot be read")
        except Trouble as e:
            trouble = e
        if again and trouble.code in ("network", "overloaded"):
            await asyncio.sleep(0.5)
            return await self._get(url, token, again=False)
        raise trouble

    # ---- staying signed in

    async def token(self, refused: str = "") -> str:
        """What a request has to carry. refused: the one that OpenAI has just turned down."""
        if not self.kept.get("access") or self.kept["access"] == refused:
            self._look()
        if not self.kept.get("access"):
            raise Trouble("signed_out")
        self.stay()
        now = time.time()
        if self.kept["access"] == refused and now < self.kept["renew"]:
            # To renew it so early would be refused too, and then the sign-in is gone for good. This may be a passing trouble of theirs.
            raise Trouble("signed_out", "OpenAI does not accept the sign-in at the moment")
        if self.kept["access"] == refused or now >= self.kept["ends"] - 30:
            await self._renew()
        return self.kept["access"]

    def young(self, token: str) -> bool:
        """Is it the newest, and too early to renew it?"""
        return self.kept.get("access") == token and time.time() < self.kept["renew"]

    def stay(self) -> None:
        if self._watching is None or self._watching.done():
            self._watching = asyncio.create_task(self._stay(), name="chatgpt-stay")

    async def _stay(self) -> None:
        """Renew the sign-in on time, so that no request has to wait for it, and also while nobody asks for anything: sign-ins that
        had rested for a few hours were refused (github.com/openai/sign-in-with-chatgpt-devkit/issues/5)."""
        while self.kept.get("refresh"):
            if time.time() >= self.kept["renew"]:               # not earlier either: OpenAI refuses that
                with suppress(BrainError):
                    await self._renew()
            await asyncio.sleep(30)                             # in small steps, because the computer may have slept meanwhile

    async def _renew(self) -> None:
        if self._renewing is None or self._renewing.done():
            self._renewing = asyncio.create_task(self._replace(self.kept), name="chatgpt-renew")
            self._renewing.add_done_callback(_seen)
        # Whoever waits may go away or lose patience, but this has to be finished: half way the old token is used up and the new one is
        # not kept yet.
        try:
            async with asyncio.timeout(PATIENCE):
                await asyncio.shield(self._renewing)
        except TimeoutError:
            raise Trouble("network", reason="renewal_is_slow") from None

    async def _replace(self, old: dict) -> None:
        async with self._alone():
            if self.kept is not old or self._look():            # it was done while we waited for our turn
                if not self.kept.get("access"):
                    raise Trouble("signed_out")
                return
            try:
                if not old.get("refresh"):
                    raise Trouble("signed_out", reason="invalid_grant")
                tokens = await self._grant({"grant_type": "refresh_token", "client_id": old["client"], "refresh_token": old["refresh"]}, 120)
            except Trouble as e:
                if e.reason not in WORN_OUT | {"invalid_client"}:
                    raise                                       # no connection, or OpenAI is busy: the sign-in may still be good
                gone = {"access", "refresh", "ends", "renew"} | ({"client", "subject", "id_token"} if e.reason == "invalid_client" else set())
                if self.kept is old and not self._look():
                    await self._keep({k: v for k, v in old.items() if k not in gone})
                if self.kept.get("access"):
                    return                                      # they have signed in anew meanwhile
                raise Trouble("signed_out", e.reason) from None
            if self.kept is old and not self._look():           # they have not signed out or in again meanwhile, here or in another process
                newer = {"id_token": tokens["id_token"]} if isinstance(tokens.get("id_token"), str) else {}     # only ever a hint
                await self._keep(old | _times(tokens, old["refresh"]) | newer)

    async def sign_out(self) -> bool:
        """Forget the sign-in here and end it at OpenAI. False: OpenAI could not be reached, so the person should disconnect Khubin in
        the settings of ChatGPT. The registration stays, otherwise the next sign-in would add another Khubin there."""
        self._give_up_waiting()
        if self._renewing and not self._renewing.done():
            await asyncio.wait([self._renewing], timeout=10)
        self._look()                                            # to end the newest token, not one that is used up already
        old = self.kept
        await self._keep({k: old[k] for k in ("host", "client", "subject") if k in old})
        self._models = 0.0, []
        return await self._revoke(old)

    async def _revoke(self, old: dict) -> bool:
        if not old.get("refresh"):
            return True
        for wait in (0.5, 0):
            with suppress(aiohttp.ClientError, TimeoutError):
                async with self.http.post(f"{self.places.auth}/api/accounts/oauth/revoke", allow_redirects=False, data={
                        "token": old["refresh"], "token_type_hint": "refresh_token", "client_id": old["client"]},
                        timeout=aiohttp.ClientTimeout(total=10)) as r:
                    if r.status < 500:
                        return r.status == 200
            await asyncio.sleep(wait)
        return False

    # ---- models

    async def models(self) -> list[Model]:
        """The models of this account that can see pictures, in OpenAI's order."""
        at, known = self._models
        if known and time.time() - at < 3600:
            return known
        token = await self.token()
        url = f"{self.places.api}/models"
        try:
            body = await self._get(url, token)
        except BrainError as e:
            if e.code != "signed_out":
                raise
            body = await self._get(url, await self.token(refused=token))
        found = [Model(m["slug"], m.get("display_name") or m["slug"],
                       tuple(e.get("effort", "") for e in m.get("supported_reasoning_levels") or ()),
                       any(t.get("id") == "priority" for t in m.get("service_tiers") or ()))
                 for m in body.get("models") or () if m.get("slug") and m.get("visibility") == "list"
                 and m.get("supported_in_api", True) and "image" in (m.get("input_modalities") or ("image",))]
        self._models = time.time(), found
        return found


def _whole(kept: dict) -> bool:
    return all(isinstance(kept.get(k), str) for k in ("client", "access", "refresh")) \
        and all(isinstance(kept.get(k), (int, float)) for k in ("ends", "renew"))


def _times(tokens: dict, refresh: str = "") -> dict:
    now, life = time.time(), float(tokens.get("expires_in") or 3600)
    soonest = tokens.get("earliest_refresh_at")
    try:
        soonest = float(soonest) if isinstance(soonest, (int, float)) else datetime.fromisoformat(soonest).timestamp()
        soonest -= tokens["now"]
    except (TypeError, ValueError):
        soonest = life - 360
    return {"access": tokens["access_token"], "refresh": tokens.get("refresh_token") or refresh, "ends": now + life,
            "renew": now + min(max(soonest + 5, life - 360), life - 30)}


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _signed(token: str, keys: list[dict]) -> dict:
    """What a token says, if one of these RSA keys has signed it (RS256). Raises ValueError, KeyError or TypeError otherwise."""
    head, body, signature = token.split(".")
    h = json.loads(_unb64(head))
    key = next((k for k in keys if k.get("kid") == h.get("kid") and k.get("kty") == "RSA"), None)
    if h.get("alg") != "RS256" or key is None:
        raise ValueError("not signed with a key we know")
    n, e = int.from_bytes(_unb64(key["n"])), int.from_bytes(_unb64(key["e"]))
    size, digest = (n.bit_length() + 7) // 8, hashlib.sha256(f"{head}.{body}".encode()).digest()
    if size < 256:
        raise ValueError("the key is too short")
    kind = bytes.fromhex("3031300d060960864801650304020105000420")      # "a SHA-256 follows", in ASN.1
    whole = b"\x00\x01" + b"\xff" * (size - 3 - len(kind) - len(digest)) + b"\x00" + kind + digest
    given = _unb64(signature)
    if len(given) != size or not hmac.compare_digest(pow(int.from_bytes(given), e, n).to_bytes(size), whole):
        raise ValueError("the signature is wrong")
    return json.loads(_unb64(body))


def _page(app: str, ok: bool) -> str:
    th, en = (f"เชื่อมต่อ ChatGPT แล้ว กลับไปที่ {app} ได้เลย", f"ChatGPT is connected. You can go back to {app}.") if ok else \
             (f"ยังไม่ได้เชื่อมต่อ ดูสาเหตุที่ {app}", f"Not connected. {app} tells you why.")
    return f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{app}</title>
<style>body{{font:18px/1.6 system-ui,sans-serif;max-width:30em;margin:18vh auto;padding:0 1em;color:#12151c}}p{{color:#5a6170}}</style>
<h1 style="font-size:1.4em">{th}</h1><p>{en}</p>"""


def _quietly(browse: Callable[[str], object], address: str) -> None:
    with suppress(Exception):                                   # `show` has given them the address, whatever happens here
        browse(address)


def _seen(job: asyncio.Future) -> None:
    """Take note of how it ended, so that asyncio does not complain that nobody has."""
    job.cancelled() or job.exception()


# ---------------------------------------------------------------- requests


def said(role: str, text: str, pictures: Sequence[bytes] = ()) -> dict:
    """One message: role developer (our standing instructions), user or assistant; pictures are JPEG."""
    text = text.encode(errors="replace").decode()               # titles of windows can hold half a character
    if role == "assistant":
        return {"type": "message", "role": role, "content": text}
    return {"type": "message", "role": role, "content": [{"type": "input_text", "text": text}, *(
        {"type": "input_image", "image_url": "data:image/jpeg;base64," + base64.b64encode(p).decode(), "detail": "original"}
        for p in pictures)]}


def _dump(o: dict) -> str:
    return json.dumps(o, ensure_ascii=False, separators=(",", ":"))


def _headers(token: str, conversation: str) -> dict:
    # Without session-id the next question of a conversation finds nothing of it in OpenAI's cache, and the plan pays for all of it.
    return {"Authorization": f"Bearer {token}", "session-id": conversation}


BIG = 1_000_000     # bytes; at 1 MiB the gateway in front of the plan has answered with a 503, however often one tried


async def _over_http(account: Account, token: str, request: dict, conversation: str) -> AsyncIterator[dict]:
    """The events of one answer. Whoever stops reading ends the answer at OpenAI too, because the connection is closed."""
    body, headers = _dump({**request, "stream": True}).encode(), _headers(token, conversation)
    if len(body) > BIG and zstd:
        body = zstd.compress(body)
        headers["Content-Encoding"] = "zstd"
    try:
        async with account.http.post(f"{account.places.api}/responses", data=body, allow_redirects=False, headers={
                **headers, "Content-Type": "application/json", "Accept": "text/event-stream"},
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=120)) as r:
            if r.status != 200:
                raise explain(r.status, await r.read())
            rest = b""
            async for chunk in r.content.iter_any():
                *lines, rest = (rest + chunk).split(b"\n")
                for line in lines:
                    if line.startswith(b"data:") and (data := line[5:].strip()) != b"[DONE]":
                        yield json.loads(data)
    except (aiohttp.ClientError, TimeoutError) as e:
        raise _offline(e) from None


class _Line:
    """An open WebSocket. OpenAI remembers on it what was said, so a question carries only what is new: one picture and not all of
    them. It also answers sooner than a new connection."""

    PING, SILENCE = 20, 50              # seconds, while nobody asks
    KNOCK, DEAD, STUCK = 3, 5, 60       # while somebody waits: silent until we ping, no answer to that, answers to pings but not a word

    def __init__(self, ws: aiohttp.ClientWebSocketResponse, token: str):
        self._ws, self.token, self._opened, self._heard = ws, token, time.monotonic(), time.time()
        self._events: asyncio.Queue[dict | None] = asyncio.Queue()
        self._tasks = [asyncio.create_task(self._listen()), asyncio.create_task(self._beat())]

    @property
    def alive(self) -> bool:
        # By the clock on the wall: a computer that has slept has lost its connections, and nobody tells it.
        return not self._ws.closed and not self._tasks[0].done() and time.time() - self._heard < self.SILENCE \
            and time.monotonic() - self._opened < 55 * 60       # OpenAI closes after 60 minutes

    async def _listen(self) -> None:
        """Also while nobody asks: this answers their pings and notices when the line is cut."""
        try:
            while (m := await self._ws.receive()).type not in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING,
                                                               aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                self._heard = time.time()
                if m.type in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                    self._events.put_nowait(json.loads(m.data))
                elif m.type is aiohttp.WSMsgType.PING:
                    await self._ws.pong(m.data)
        except (aiohttp.ClientError, ConnectionError, RuntimeError, ValueError):
            pass
        finally:
            self._events.put_nowait(None)

    async def _beat(self) -> None:
        with suppress(aiohttp.ClientError, ConnectionError, RuntimeError):
            while True:
                await asyncio.sleep(self.PING)
                await self._ws.ping()

    async def ask(self, request: dict) -> AsyncIterator[dict]:
        """The events of one answer. While none comes we ping. A line that does not answer even that is dead, and the question goes out
        on another one. OpenAI that is only slow must not be asked twice: the plan would pay twice."""
        sending = None
        try:
            await self._ws.ping()                               # it goes ahead of the question, which may take a while to go out
            pinged, since = time.time(), time.monotonic()
            # Not awaited: on a dead line a picture never gets out, and that would be the end of us.
            sending = asyncio.create_task(self._ws.send_str(_dump({"type": "response.create", **request})))
            sending.add_done_callback(_seen)
            while True:
                try:
                    async with asyncio.timeout(1):
                        event = await self._events.get()
                except TimeoutError:
                    now = time.time()
                    if self._heard >= pinged and now - self._heard > self.KNOCK:
                        await self._ws.ping()
                        pinged = now
                    elif self._heard < pinged and now - pinged > self.DEAD or sending.done() and sending.exception():
                        raise Trouble("network", "no sign of life", reason="line_lost") from None
                    elif time.monotonic() - since > self.STUCK:
                        raise Trouble("overloaded", reason="no_answer") from None
                    continue
                if event is None:
                    raise Trouble("network", reason="line_lost")
                since = time.monotonic()
                yield event
        except (aiohttp.ClientError, ConnectionError) as e:
            raise Trouble("network", type(e).__name__, reason="line_lost") from None
        finally:
            if sending:
                sending.cancel()

    async def close(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.wait(self._tasks)
        with suppress(Exception):
            await self._ws.close()


@dataclass
class Answer:
    text: str = ""
    id: str = ""
    read: int = 0                       # tokens of the whole conversation ...
    cached: int = 0                     # ... of which OpenAI had these ready: they cost a twentieth
    written: int = 0


LONGEST = 60_000    # characters; no limit can be sent along on this route, and an answer that goes round in circles uses up the plan


async def _pieces(events: AsyncIterator[dict], answer: Answer) -> AsyncIterator[str]:
    """The text in these events as it comes. Raises when it is not a complete answer: whoever reads must not carry out its last line,
    which may be half of one."""
    no = ""                                                     # OpenAI's words when it does not want to do this
    async for e in events:
        kind = e.get("type")
        if kind == "response.output_text.delta":
            answer.text += e["delta"]
            yield e["delta"]
            if len(answer.text) > LONGEST:
                raise Trouble("unknown", "the answer does not end")
        elif kind in ("response.refusal.delta", "response.refusal.done"):
            no = e.get("refusal") or no + (e.get("delta") or "") or "no"
        elif kind == "response.output_item.added" and e["item"].get("type") == "message" and answer.text[-1:] not in ("", "\n"):
            answer.text += "\n"                                 # now and then an answer has two messages: that is no word break
            yield "\n"
        elif kind in ("response.completed", "response.incomplete"):
            r, u = e["response"], e["response"].get("usage") or {}
            answer.id, answer.read, answer.written = r.get("id", ""), u.get("input_tokens") or 0, u.get("output_tokens") or 0
            answer.cached = (u.get("input_tokens_details") or {}).get("cached_tokens") or 0
            why = (r.get("incomplete_details") or {}).get("reason") or ""
            # The end of the answer repeats it, but on this route that may be empty (github.com/anycua/kalino, chatgpt.rs:893).
            no = no or "".join(c.get("refusal") or "" for o in r.get("output") or () for c in o.get("content") or () if isinstance(c, dict))
            if why == "content_filter" or no:
                raise Trouble("refused", no[:200], reason=why)
            if kind == "response.incomplete":
                raise Trouble("unknown", "the answer was cut short", reason=why)
            return
        elif kind in ("response.failed", "error"):
            raise explain(e.get("status") or 0, e)
    raise Trouble("network", "the answer broke off")


# ---------------------------------------------------------------- one conversation


# The first of these that the account has, how much it thinks, and whether it runs at the higher speed. OpenAI made Terra for "visual
# reasoning, precise computer use"; Sol costs the plan twice as much. In Midscene's test of 200 places on pictures of screens (November and
# December 2026, effort low) Sol 6.2 hit 98 %, Terra 97 %, Luna 90.5 %: Luna is only for accounts that have nothing better.
# Without thinking and at the higher speed Terra gave its first action after 1.0 to 1.5 s and solved about 50 of 54 tasks on a calculator with small
# keys (github.com/TianyuCodings/NanoSkydive, with an API key). It uses the plan 2.5 times as fast. An account that is refused either goes on
# with "low" and at normal speed.
PROFILES = {
    "standard": (("gpt-6.1-terra", "gpt-6.2-sol", "gpt-6-luna"), "none", True),
    "careful": (("gpt-6.2-sol", "gpt-6.1-sol", "gpt-6.1-terra"), "medium", False),
    "light": (("gpt-6.1-terra", "gpt-6-luna", "gpt-5.6-luna"), "none", False),
}
CHECK = 60          # seconds that the question may take which tries a new sign-in
WARM_UP = "This is a connection check, not a request. Reply with exactly: done"
LET_GO = 0.5        # seconds; an answer that was broken off may end by itself, which keeps the line
DOUBT = 0.5         # seconds before a young sign-in that was refused is shown once more
HANDSHAKE = 8       # seconds; some that stand in between take the wish for a WebSocket and never answer it
KEPT_PICTURES = 3   # how many are sent once more when a new line has to be told the whole conversation
LOST = {"line_lost", "previous_response_not_found", "websocket_connection_limit_reached"}


@dataclass
class _Turn:
    small: bool = False                 # our own small talk, not a question of the person
    pieces: asyncio.Queue = field(default_factory=asyncio.Queue)        # str, or None at the end
    work: asyncio.Task | None = None
    error: BrainError | None = None
    left: bool = False                  # nobody reads this answer any more


class ChatGPTBrain:
    def __init__(self, account: Account, system: str, profile: str = "standard", *, model: str = "", effort: str = "",
                 fast: bool | None = None, warm_up: bool = True):
        self.account, self.warm_up = account, warm_up
        self._models, thinks, hurries = PROFILES[profile]
        self.model, self.effort, self.fast = model or self._models[0], effort or thinks, hurries if fast is None else fast
        self.usage, self.last = Usage(), Answer()
        self.last_used = time.monotonic()
        self.id = str(uuid.uuid4())
        self._system = said("developer", system)    # not as "instructions": from 6.2 on those are paid for in full every time
        self._items: list[dict] = []                # the conversation, for a line that does not know it
        self._line: _Line | None = None
        self._told = ""                             # the answer up to which the line knows the conversation
        self._turn: _Turn | None = None
        self._newest = 0                            # counts questions and stops: a question that still waits goes only if nothing came after it
        self._doubted = ""                          # a young sign-in that was refused without a reason, and gets one more chance
        self._cache_key = True                      # OpenAI goes by session-id; this says the same, for the day when it does not
        self._warming: asyncio.Task | None = None
        self._ending: asyncio.Task | None = None
        self._chores: set[asyncio.Task] = set()
        self._state = "new"

    @property
    def healthy(self) -> bool:
        return self._state == "started" and self.account.signed_in

    async def start(self) -> None:
        """Raises BrainError when this account cannot be used."""
        try:
            there = {m.id: m for m in await self.account.models()}
        except BrainError as e:
            if e.code != "overloaded":
                raise
            there = {}
        if there and self.model not in there:
            self.model = next((m for m in (*self._models, *there) if m in there))
        if self.effort == "none" and (self.model, "none") in self.account.without:
            self.effort = "low"
        if (self.model, "fast") in self.account.without or there and not there[self.model].fast:
            self.fast = False
        self._state = "started"
        if self.warm_up:
            self._warming = asyncio.create_task(self._warm(), name="chatgpt-warm")

    async def wake(self) -> None:
        """The person is about to ask something: have the line open again after a rest."""
        if self._state == "started" and not self._turn and (self._line is None or not self._line.alive) and (self._warming is None or self._warming.done()):
            self._warming = asyncio.create_task(self._warm(), name="chatgpt-warm")
            await asyncio.wait([self._warming])

    async def _warm(self) -> None:
        """One tiny exchange: the first answer on a line takes as long as over HTTP, the next ones come sooner."""
        with suppress(BrainError):                  # the real request will meet the same problem and report it
            async for _ in self._ask(said("user", WARM_UP), small=True):
                pass

    # ---- asking

    async def ask(self, text: str, pictures: Sequence[bytes] = ()) -> AsyncIterator[str]:
        """Send one message with JPEG pictures and yield the answer as it is written. Ends early, without error, when interrupted, and when
        a newer question comes."""
        mine = self._newest = self._newest + 1
        if self._warming and not self._warming.done():
            await asyncio.wait([self._warming], timeout=4)      # not broken off: that would cost the line that has just become quick
        while mine == self._newest and (self._turn or self._ending and not self._ending.done()):    # one answer at a time
            if self._turn:
                self._leave(self._turn)
            await asyncio.wait([self._ending])
        if mine != self._newest:
            return
        self.usage.pictures += len(pictures)
        async with aclosing(self._ask(said("user", text, pictures))) as answer:
            async for piece in answer:
                yield piece

    async def _ask(self, item: dict, small: bool = False) -> AsyncIterator[str]:
        if self._state != "started":
            raise Trouble("unknown", f"the session is {self._state}")
        self.last_used = time.monotonic()
        turn = self._turn = _Turn(small)
        turn.work = asyncio.create_task(self._work(turn, item), name="chatgpt-ask")
        try:
            while (piece := await turn.pieces.get()) is not None and not turn.left:
                yield piece
            if turn.error and not turn.left:
                raise turn.error
        finally:
            self._leave(turn)

    async def interrupt(self) -> None:
        """Stop the running answer, or the question that still waits. What was already yielded stays part of the conversation."""
        self._newest += 1
        if self._turn and not self._turn.small:
            self._leave(self._turn)

    def _leave(self, turn: _Turn) -> None:
        if turn.left or turn.work.done():
            return
        turn.left = True
        turn.pieces.put_nowait(None)                            # wake whoever reads it
        self._ending = asyncio.create_task(self._end(turn), name="chatgpt-end")

    async def _end(self, turn: _Turn) -> None:
        await asyncio.wait([turn.work], timeout=LET_GO)
        if not turn.work.done():
            turn.work.cancel()
            await asyncio.wait([turn.work])
            if self._state == "started":
                with suppress(BrainError):                      # ready before the next question comes
                    await self._open(await self.account.token())

    async def _work(self, turn: _Turn, item: dict) -> None:
        """Get the answer, whatever that takes, and hand it over piece by piece."""
        answer = Answer()
        try:
            await self._exchange(turn, item, answer)
            self._told, self._doubted = answer.id if self._line else "", ""
            self.usage.tokens, self.last = answer.read + answer.written, answer
        except asyncio.CancelledError:
            self._hang_up()                                     # that ends the answer at OpenAI too
        except Exception as e:                                  # whoever reads must always get an end
            turn.error = e if isinstance(e, BrainError) else Trouble("unknown", repr(e)[:200])
            self._hang_up()                                     # OpenAI forgets a conversation in which something went wrong
        finally:
            if not turn.small and (answer.text or not turn.error):
                self._items = _light([*self._items, item, *([said("assistant", answer.text)] if answer.text else [])], KEPT_PICTURES)
            if self._turn is turn:
                self._turn = None
            turn.pieces.put_nowait(None)

    async def _exchange(self, turn: _Turn, item: dict, answer: Answer) -> None:
        lost = 0
        for tries in range(7):                      # everything that _mend can put right, once
            token = await self.account.token()
            try:
                async with aclosing(self._events(item, token)) as events:
                    async for piece in _pieces(events, answer):
                        turn.pieces.put_nowait(piece)
                return
            except Trouble as e:
                if answer.text or tries == 6 or not await self._mend(e, token):
                    raise
                lost += e.reason == "line_lost"
                if lost == 2:                       # it can be opened, but somebody in between lets nothing pass
                    self._go_plain("lost again and again")

    async def _mend(self, e: Trouble, token: str) -> bool:
        """Is it worth asking once more? Only for what we can put right ourselves."""
        words = f"{e.about} {e.reason} {e}"
        if e.reason in LOST:
            self._hang_up()
        elif e.code == "signed_out":
            used = self._line.token if self._line else token    # a line goes on with the token it was opened with
            self._hang_up()
            if not e.reason and used != self._doubted and self.account.young(used):
                # At the door of a WebSocket a 401 brings no word along. Before we send anybody to sign in again OpenAI has to say it twice.
                self._doubted = used
                await asyncio.sleep(DOUBT)
            else:
                await self.account.token(refused=used)          # raises when they really have to sign in again
        elif self.effort == "none" and ("effort" in words or e.about.startswith("reasoning")):
            self.account.without.add((self.model, "none"))
            self.effort = "low"
        elif self.fast and "service_tier" in words:
            self.account.without.add((self.model, "fast"))
            self.fast = False
        elif self._cache_key and "prompt_cache_key" in words:
            self._cache_key = False
        else:
            return False
        self._told = ""
        return True

    async def _events(self, item: dict, token: str) -> AsyncIterator[dict]:
        if self._line is None or not self._line.alive:
            await self._open(token)
        whole = [self._system, *_light([*self._items, item], KEPT_PICTURES)]
        if self._line:
            request = self._request([item], previous_response_id=self._told) if self._told else self._request(whole)
            source = self._line.ask(request)
        else:
            while _pictures(whole) > _pictures([item]) and len(_dump({"input": whole}).encode()) > BIG:     # bytes: a Thai letter has three
                whole = _light(whole, _pictures(whole) - 1)
            source = _over_http(self.account, token, self._request(whole), self.id)
        async with aclosing(source):
            async for event in source:
                yield event

    def _request(self, items: list[dict], **more: object) -> dict:
        r = {"model": self.model, "input": items, "store": False, "reasoning": {"effort": self.effort}, **more}
        return r | ({"service_tier": "priority"} if self.fast else {}) | ({"prompt_cache_key": self.id} if self._cache_key else {})

    # ---- the line

    async def _open(self, token: str) -> None:
        self._hang_up()
        if time.monotonic() < self.account.plain_until:
            return
        places, http = self.account.places, self.account.http
        try:
            async with asyncio.timeout(HANDSHAKE):
                ws = await http.ws_connect(
                    f"ws{places.api.removeprefix('http')}/responses", headers=_headers(token, self.id), autoping=False, max_msg_size=0,
                    compress=15, timeout=aiohttp.ClientWSTimeout(ws_close=2))           # base64 of a picture becomes a third smaller
            self._line = _Line(ws, token)
        except aiohttp.WSServerHandshakeError as e:
            if e.status == 401:
                raise explain(401, {}) from None
            self._go_plain(e.status)                            # HTTP says in words why not, or it works there
        except aiohttp.ClientConnectorError as e:
            raise _offline(e) from None
        except (aiohttp.ClientError, TimeoutError, OSError) as e:       # some company networks cut it
            self._go_plain(type(e).__name__)

    def _go_plain(self, why: object) -> None:
        self.account.plain_until = time.monotonic() + 600
        log.info("no WebSocket here (%s): over HTTP for the next ten minutes", why)

    def _hang_up(self) -> None:
        line, self._line, self._told = self._line, None, ""
        if line:
            self._chores.add(t := asyncio.create_task(line.close()))
            t.add_done_callback(self._chores.discard)

    async def close(self) -> None:
        self._state = "closed"
        for task in (self._warming, self._ending, self._turn and self._turn.work):
            if task:
                task.cancel()
        self._hang_up()
        if self._chores:
            await asyncio.wait(self._chores, timeout=3)


def _pictures(items: list[dict]) -> int:
    return sum(c["type"] == "input_image" for i in items if isinstance(i["content"], list) for c in i["content"])


def _light(items: list[dict], most: int) -> list[dict]:
    """The same conversation with only its newest pictures. The older ones show what is long gone."""
    drop = _pictures(items) - most
    out = []
    for i in items:
        if drop > 0 and isinstance(i["content"], list) and any(c["type"] == "input_image" for c in i["content"]):
            parts = []
            for c in i["content"]:
                if c["type"] == "input_image" and drop > 0:
                    c, drop = {"type": "input_text", "text": "(an older picture, left out)"}, drop - 1
                parts.append(c)
            i = {**i, "content": parts}
        out.append(i)
    return out


# ---------------------------------------------------------------- as the program uses it


class PlanBrain(ChatGPTBrain):
    """One conversation on the plan of the person."""
    models: ClassVar[Mapping[str, str]] = {name: f"{ids[0]} {effort}{' priority' if fast else ''} (ChatGPT)" for name, (ids, effort, fast) in PROFILES.items()}
    second_ask = 6.0                                            # for Mind: a second question uses the plan twice
    slow_after = 4.0

    def __init__(self, system: str, model: str = "standard", *, on_usage: Callable[[Usage], None] | None = None):
        super().__init__(WAY.account, system, model)
        # OpenAI tells programs nothing about what is left of a plan, so there is nothing to call on_usage for.

    async def start(self) -> None:
        if not self.account.signed_in:
            await self.account.token()                          # perhaps another process of ours has signed in; else it raises
        await super().start()

    @classmethod
    def check(cls) -> list[Check]:
        async def look() -> list[Check]:
            account = WAY.new_account()                         # in a loop of its own, but with the same file
            try:
                there = await account.models()
                return [Check(True, f"เชื่อมต่อ ChatGPT แล้ว ({len(there)} โมเดล)", f"ChatGPT is connected ({len(there)} models)")]
            except BrainError as e:
                t = refused(e)
                return [Check(False, *t.says, t.fix)]
            finally:
                await account.close()

        with ThreadPoolExecutor(1) as aside:                    # whoever asks may be running an event loop already
            return aside.submit(lambda: asyncio.run(look())).result()

    @classmethod
    async def watch(cls, report: Callable[[BrainError], None], say: Callable[[Both], None]) -> None:
        """A sign-in that rests is lost after some hours, so it is renewed for as long as Khubin runs. When it is lost all the same, the next
        question says so: nobody wants to read that in the middle of the night."""
        if WAY.account.signed_in:
            WAY.account.stay()


class ChatGPT(Way):
    id, name, maker, takes = "chatgpt", ("บัญชี ChatGPT ของคุณ", "Your ChatGPT account"), "OpenAI", "sign_in"
    page = USAGE_PAGE
    costs = ("ใช้แพ็กเกจ ChatGPT ที่มีอยู่ ไม่มีค่าใช้จ่ายเพิ่ม ต้องเป็นแพ็กเกจแบบเสียเงิน (Plus หรือ Pro)", "Uses the ChatGPT plan you already have, at no extra cost. It needs a paid plan (Plus or Pro)")
    privacy = ("ภาพหน้าจอและคำสั่งของคุณส่งตรงถึง OpenAI ในบัญชีของคุณ การเข้าสู่ระบบเก็บไว้ในเครื่องนี้เท่านั้น ปิดการนำไปฝึก AI ได้ใน ChatGPT > การตั้งค่า > การควบคุมข้อมูล",
               "Pictures of your screen and your words go straight to OpenAI under your account. The sign-in is kept on this computer only. In ChatGPT > Settings > Data controls "
               "you can switch off that they are used for training")

    def __init__(self) -> None:
        super().__init__()
        self.places = Places()
        self._account: tuple[object, Path, Account] | None = None

    def new_account(self) -> Account:
        kept = KeptFile(keys.file() or folder() / "chatgpt.json")
        return Account(kept.load(), kept.save, browse=host.open_page, places=self.places, file=kept)

    @property
    def account(self) -> Account:
        """The one of this program: all conversations share its connections and the renewal of its sign-in."""
        loop, path = asyncio.get_running_loop(), keys.file() or folder() / "chatgpt.json"
        if self._account is None or self._account[0] is not loop or self._account[1] != path:
            self._account = loop, path, self.new_account()
        return self._account[2]

    def brain(self, about: Mapping[str, Any]) -> type[Brain]:
        return PlanBrain

    def connected(self, about: Mapping[str, Any]) -> bool:
        return bool((KeptFile(keys.file() or folder() / "chatgpt.json").load() or {}).get("access"))

    async def connect(self, given: Mapping[str, str], tell: Tell) -> Taken:
        """given: other="yes" for another account than the connected one, or to start over."""
        account = self.account
        opened = ("เปิดเบราว์เซอร์ให้แล้ว อนุญาตคู่บินในหน้านั้น แล้วกลับมาที่นี่", "Your browser is open. Allow Khubin there, then come back")
        try:
            await account.sign_in(show=lambda address: tell(Step(opened, address=address)), other=bool(given.get("other")))
            tell(Step(ASKING))
            b = ChatGPTBrain(account, "Answer with one word.", "light", warm_up=False)
            try:
                await b.start()
                async with asyncio.timeout(CHECK):
                    async for _ in b.ask(WARM_UP):
                        pass
            finally:
                await b.close()
        except TimeoutError:
            return refused(Trouble("overloaded"), kept=True)
        except BrainError as e:
            if e.code == "not_allowed" and account.signed_in:
                await account.sign_out()
            return refused(e, kept=e.code in ("limit", "overloaded", "network") and account.signed_in)
        return Taken(True, ("กำลังใช้แพ็กเกจ ChatGPT ของคุณ", "You're using your ChatGPT plan"),
                     ("กำหนดเพดานต่อสัปดาห์ให้คู่บินได้ใน ChatGPT > การตั้งค่า > การใช้งาน", "You can set a weekly limit for Khubin in ChatGPT > Settings > Usage"))

    def paste(self, address: str) -> bool:
        """The address on which a browser on another device has ended. False: it does not belong to this sign-in."""
        return self.account.paste(address)

    async def disconnect(self, about: Mapping[str, Any]) -> Taken:
        if await self.account.sign_out():
            return Taken(False, GONE)
        return Taken(False, ("ออกจากระบบในเครื่องนี้แล้ว แต่ติดต่อ OpenAI ไม่ได้", "Signed out on this computer, but OpenAI could not be reached"),
                     ("ให้ยกเลิกการเชื่อมต่อคู่บินใน ChatGPT > การตั้งค่า > ความปลอดภัยและการเข้าสู่ระบบ ด้วย",
                      "Please also disconnect Khubin in ChatGPT > Settings > Security and login"))

    async def close(self) -> None:
        if self._account and self._account[0] is asyncio.get_running_loop():
            account, self._account = self._account[2], None
            await account.close()


WAY = ChatGPT()
