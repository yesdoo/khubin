"""The AI behind Khubin, reached through the person's own Claude API key. No other program is needed. `Brain` in brain.py says what
everybody expects of it. The settings window needs two things more: ACCOUNT.take(what they have pasted) and ACCOUNT.forget().

What stays the same comes first in every question and is read from Claude's cache at a twentieth of the price: the standing
instructions, which stay there for an hour, and then the turns so far, which stay for five minutes. Nothing that was sent is ever
changed. That would lose the cache, and Opus 5.6 refuses a thought of its own that comes back to it with another past.

Short conversations are cheap ones. So a conversation is not `healthy` any more once it holds 15 pictures, or once Claude has
forgotten it and would have to be paid for reading all of it again; Mind then goes on with a fresh one.
"""
from __future__ import annotations

import asyncio
import base64
import gzip
import hashlib
import json
import logging
import os
import re
import ssl
import tempfile
import time
import weakref
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Callable, ClassVar, Coroutine, Mapping, Sequence

import aiohttp

from .. import host
from .brain import Both, BrainError, Check, Usage
from .brain_api_texts import WORDS
from .texts import TEXTS

log = logging.getLogger("khubin")

API = "https://api.anthropic.com"
VERSION = "2026-10-21"                  # of the Messages API. Anthropic promises not to change what this version means
AGENT = "Khubin desktop app"
SECRET = "anthropic"                    # the name of the key in host.secret_get
KEY_HERE = "KHUBIN_CLAUDE_KEY"          # a key in the environment, for a Khubin on a desk of the bench. Not ANTHROPIC_API_KEY: who has that for
                                        # another program has not asked us to spend it

MOST_OUTPUT = 16_000                    # tokens. Room for a long letter; what is not written costs nothing
MOST_PICTURES = 15                      # then a fresh conversation goes on: all of them travel to Claude again with every question
FORGOTTEN = 290                         # seconds after the last answer; at 300 Claude has forgotten the conversation
KEEP_OPEN = 240                         # seconds that an idle connection is kept. aiohttp would close it after 15
CONNECT, SILENT = 6, 40                 # seconds to get a line, and without a sign of life while an answer is written
DOUBT = 2.0                             # seconds without any sign of an answer, after which the next question gets new connections
PACK_FROM = 30_000                      # bytes. A longer question is packed on its way, which halves it: pictures have to be sent as letters
PAUSES = (0.4, 1.0, 2.0)                # seconds before the next try when Claude is busy or the line has broken
PATIENCE = 10.0                         # seconds after the question in which another try may still begin
FAREWELL = 1.0                          # seconds for the end of an answer whose reader has left with its last line
LONGEST_WAIT = 8.0                      # a pause that Claude asks for and that is longer than this is told to the person instead
HOUR = 3600
LETTERS_PER_TOKEN = 2.5                 # published for the tokenizer since Opus 4.7; only for answers whose end we never saw
PICTURE_TOKENS = 1560                   # 1456x819 in squares of 28 points
ENOUGH = 30                             # pictures a minute: one every two seconds, as fast as a request ever goes
PAID_REFUSALS = {"bio", "frontier_llm", "reasoning_extraction"}         # these are charged even when not a word was written


# ---------------------------------------------------------------- models and prices


@dataclass(frozen=True)
class ApiProfile:
    model: str
    effort: str
    line: str                           # whose newest model takes over when this one has been retired
    thinking: str = ""                  # "disabled" is only allowed on Haiku 5.5; Opus and Sonnet 5.6 always decide themselves


PROFILES = {
    "standard": ApiProfile("claude-opus-5-6", "low", "opus"),
    "careful": ApiProfile("claude-opus-5-6", "medium", "opus"),
    "balanced": ApiProfile("claude-sonnet-5-6", "low", "sonnet"),       # half the price; to be measured before it is offered
    "light": ApiProfile("claude-haiku-5-5", "low", "haiku"),
}


@dataclass(frozen=True)
class Price:
    """US dollars for a million tokens."""
    input: float
    output: float
    read: float                         # from the cache. Writing into it costs 1.25 times the input, or twice as much for an hour
    long_from: int = 0                  # a question longer than this ...
    long_factor: float = 1.0            # ... costs so many times as much, all of it


PRICES_OF = "2026-12-26"                # https://platform.claude.com/docs/en/about-claude/pricing
PRICES = {
    "claude-opus-5-6": Price(4, 20, .20),
    "claude-opus-5-5": Price(4, 20, .20),
    "claude-sonnet-5-6": Price(2, 10, .10),
    "claude-sonnet-5-5": Price(2, 10, .10),
    "claude-haiku-5-5": Price(.10, .50, .01, long_from=100_000, long_factor=5),
}


def tokens_read(used: Mapping[str, Any]) -> int:
    """How long the question was, wherever its parts came from."""
    return sum(used.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))


def cost(model: str, used: Mapping[str, Any]) -> float | None:
    """US dollars for one answer, from the numbers that Claude sends with it. None for a model whose price we do not know."""
    p = PRICES.get(model)
    if p is None:
        return None
    written = used.get("cache_creation_input_tokens") or 0
    hour = min(written, (used.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0)
    usd = ((used.get("input_tokens") or 0) * p.input + (written - hour) * p.input * 1.25 + hour * p.input * 2
           + (used.get("cache_read_input_tokens") or 0) * p.read + (used.get("output_tokens") or 0) * p.output) / 1e6
    return usd * (p.long_factor if p.long_from and tokens_read(used) > p.long_from else 1)


@dataclass
class ApiUsage(Usage):
    """What the bar is told. The fields of the subscription are used too: `limit` is "budget" when the person has set one."""
    usd: float = 0.0                    # this request so far, about
    last_usd: float = 0.0               # the last answer
    priced: bool = True                 # False once a model has answered whose price this program does not know: then the sums are a guess
    today: float = 0.0
    month: float = 0.0


class Purse:
    """What Claude has cost, in US dollars: an estimate from the tokens that Claude reports. The exact sum stands in the Console.
    Only sums are kept, nothing about what was asked."""

    def __init__(self, path: Path | None = None, budget: float = 0.0):
        self.path, self.budget = path, budget           # budget: dollars a month after which we stop; 0 for none
        self._v: dict[str, Any] = {}
        try:
            v = json.loads(path.read_text("utf-8")) if path else {}
            self._v = {"day": str(v["day"]), "today": float(v["today"]), "month": float(v["month"])} if v else {}
        except (OSError, ValueError, KeyError, TypeError):
            pass                                        # it begins at zero: better than a program that does not start

    def _turn_page(self) -> dict[str, Any]:
        now = date.today().isoformat()
        if self._v.get("day") != now:
            same_month = self._v.get("day", "")[:7] == now[:7]
            self._v = {"day": now, "today": 0.0, "month": self._v["month"] if same_month else 0.0}
        return self._v

    @property
    def today(self) -> float:
        return self._turn_page()["today"]

    @property
    def month(self) -> float:
        return self._turn_page()["month"]

    @property
    def empty(self) -> bool:
        return 0 < self.budget <= self.month

    def add(self, usd: float) -> None:
        v = self._turn_page()
        v["today"], v["month"] = v["today"] + usd, v["month"] + usd
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".spent-")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({k: round(x, 6) if isinstance(x, float) else x for k, x in v.items()}, f)
            os.replace(tmp, self.path)
        except OSError as e:
            log.error("what was spent could not be written down: %s", e)


# ---------------------------------------------------------------- what can go wrong


class ApiError(BrainError):
    """reason: what exactly went wrong, for a sentence that helps. again: after so many seconds another try makes sense.

    bad_key:  key | not_allowed | workspace | on_hold
    limit:    rate | credit | spend_cap | own_limit | budget
    network:  offline | blocked | certificate | silent | broken_off
    unknown:  model | retention | cut_off | ""
    """

    def __init__(self, code: str, reason: str = "", message: str = "", resets_at: int | None = None, again: float | None = None):
        super().__init__(code, message or reason or code, resets_at, says=WORDS.get(f"{code}.{reason}"), fix=WORDS.get(f"{code}.{reason}_sub"),
                         final=True if reason in ("blocked", "certificate", "model", "retention") else None)
        self.reason, self.again = reason, again


def words(e: BrainError) -> tuple[Both, Both | str]:
    """What is wrong, and what to do about it."""
    return e.says or TEXTS[e.code], e.fix or TEXTS.get(e.code + "_sub", "") if e.code != "limit" else e.fix or ""


def _wait_of(headers: Mapping[str, str]) -> float | None:
    """How long Claude asks us to wait."""
    for name, unit in (("retry-after-ms", 1000), ("retry-after", 1)):
        try:
            return max(0.0, float(headers.get(name, "")) / unit)
        except ValueError:
            pass
    return None


def _date_in(text: str) -> int | None:
    """"You will regain access on 2027-01-01 at 00:00 UTC." """
    m = re.search(r"(\d{4}-\d\d-\d\d) at (\d\d:\d\d) UTC", text)
    return round(datetime.fromisoformat(f"{m[1]}T{m[2]}+00:00").timestamp()) if m else None


def _next_month() -> int:
    now = datetime.now(timezone.utc)
    return round(datetime(now.year + now.month // 12, now.month % 12 + 1, 1, tzinfo=timezone.utc).timestamp())


def explain(status: int, headers: Mapping[str, str], body: bytes | Mapping[str, Any]) -> ApiError:
    """What an answer that is no answer means. status 0: it came in the middle of an answer, where only its type counts.

    Anthropic asks not to match on messages, because their wording may change. Where it gives a code, that decides; only for an empty
    account, a limit the person has set and a key for several workspaces there is nothing but the message.
    """
    try:
        d = body if isinstance(body, Mapping) else json.loads(body)
        e = d.get("error") or {}
        kind, text, detail = str(e.get("type") or ""), str(e.get("message") or ""), (e.get("details") or {}).get("error_code") or ""
    except (ValueError, AttributeError):                # a page of the network in between, not from the API
        kind, text, detail = "", re.sub(rb"<[^>]+>|\s+", b" ", bytes(body)[:600]).decode("utf-8", "replace").strip(), ""
    low, said = text.lower(), " ".join(str(x) for x in (status or "in the stream", kind, detail, text) if x)[:400]
    if number := headers.get("request-id"):
        said += f" ({number})"
    wait = _wait_of(headers)

    if detail in ("enforced_spend_limit_reached", "contract_spend_limit_reached"):
        return ApiError("limit", "spend_cap", said, _date_in(text) or _next_month())
    if status == 402 or kind == "billing_error" or "credit balance" in low:
        return ApiError("limit", "credit", said)
    if "usage limits" in low and status in (400, 429):
        return ApiError("limit", "own_limit", said, _date_in(text))
    if status == 429 or kind == "rate_limit_error":
        wait = 5.0 if wait is None else wait
        return ApiError("limit", "rate", said, round(time.time() + wait), again=None if headers.get("x-should-retry") == "false" else wait)
    if status == 403 and kind != "permission_error" or not kind and (status in (401, 407) or 300 <= status < 400):
        return ApiError("network", "blocked", said)     # somebody in between, or a country without Claude. The key may be good
    if status == 401 or kind == "authentication_error":
        return ApiError("bad_key", "key", said)
    if kind == "permission_error":
        return ApiError("bad_key", "not_allowed", said)
    if "anthropic-workspace-id" in low:
        return ApiError("bad_key", "workspace", said)
    if detail == "organization_on_hold" or "organization has been disabled" in low:
        return ApiError("bad_key", "on_hold", said)
    if status == 404 and "model" in low:
        return ApiError("unknown", "model", said)
    if "data retention" in low:
        return ApiError("unknown", "retention", said)
    if status == 413 or "prompt is too long" in low or "too large" in low:
        return ApiError("too_long", "", said)
    if status in (408, 409) or status >= 500 or kind in ("overloaded_error", "api_error", "timeout_error"):
        return ApiError("overloaded", "", said, again=None if headers.get("x-should-retry") == "false" else wait or 0.0)
    return ApiError("unknown", "", said, again=(wait or 0.0) if headers.get("x-should-retry") == "true" else None)


def _no_line(e: BaseException) -> ApiError:
    """An error of the connection itself."""
    text = f"{type(e).__name__}: {e}"[:300]
    if isinstance(e, aiohttp.ClientSSLError):           # a clock that is wrong, or a company or virus scanner that opens the traffic
        return ApiError("network", "certificate", text)
    if isinstance(e, aiohttp.ClientHttpProxyError):     # the way out of this network wants a password, or does not want Claude
        return ApiError("network", "blocked", text)
    if isinstance(e, asyncio.TimeoutError):             # also those of aiohttp
        return ApiError("network", "silent", text, again=0.0)
    if isinstance(e, aiohttp.ClientConnectorError):
        return ApiError("network", "offline", text, again=0.0)
    return ApiError("network", "broken_off", text, again=0.0)


# ---------------------------------------------------------------- the line to Claude


def _certificates() -> Any:
    """Trust whom the system trusts. On macOS Python knows no certificates of its own, and there and on Windows a company's or a virus
    scanner's own certificate is known only to the system. On Linux Python asks the system by itself."""
    try:
        import truststore
    except ImportError:
        return True
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def _way_out(host: str) -> str | None:
    """The proxy that the system prescribes. (aiohttp could look by itself, but it would also read ~/.netrc.) A script that decides
    about proxies is not carried out: where there is only that, HTTPS_PROXY has to name one."""
    from urllib.request import getproxies, proxy_bypass

    proxy = getproxies().get("https")
    if not proxy or proxy_bypass(host):
        return None
    proxy = proxy if "://" in proxy else "http://" + proxy
    if proxy.startswith(("http://", "https://")):
        return proxy
    log.warning("a proxy of a kind that we cannot use: %s", proxy.split("://")[0])
    return None


class Line:
    """The key and the open connections to Claude. All conversations of the app share it: opening one takes several trips around the
    world, and a second conversation must not begin with that."""

    def __init__(self, key: str, *, base: str = API, workspace: str = ""):
        self.key, self.base, self.workspace = key, base.rstrip("/"), workspace      # workspace: only for a key that is good for several
        self.allowed: dict[str, int] = {}               # per minute: requests, input_tokens, output_tokens. Known after the first answer
        self.instead: dict[str, str] = {}               # a retired model -> the one that has taken its place
        self.cached: dict[str, float] = {}              # standing instructions -> until when Claude keeps them (time.monotonic)
        self.failed: tuple[float, ApiError] | None = None       # when the last question found no line, and why
        self.packs: bool | None = None                  # are packed questions understood? None: not yet known
        self._quiet_until = 0.0                         # Claude has asked everybody with this key to wait
        self._last = 0.0                                # when a connection was last in use, by the clock on the wall: it goes on during sleep
        self._waiting: dict[object, float] = {}         # questions without any sign of an answer yet, and since when
        self._http: aiohttp.ClientSession | None = None
        self._old: aiohttp.ClientSession | None = None  # perhaps an answer still comes through it
        self._opening = asyncio.Lock()
        self._proxy: str | None = None

    def _doubtful(self) -> bool:
        """After a sleep, or in another network, the open connections are dead, and nothing says so: questions just vanish in them."""
        return bool(self._last) and time.time() - self._last > KEEP_OPEN or any(time.monotonic() - t > DOUBT for t in self._waiting.values())

    async def _open(self) -> aiohttp.ClientSession:
        async with self._opening:
            if self._http and self._doubtful():
                if self._old:
                    await self._old.close()
                self._old, self._http, self._last = self._http, None, 0.0
                self._waiting.clear()
            if self._http is None or self._http.closed:
                if self.base.startswith("https"):
                    self._proxy = await asyncio.to_thread(_way_out, self.base.split("//")[1])
                self._http = aiohttp.ClientSession(
                    connector=aiohttp.TCPConnector(limit=8, keepalive_timeout=KEEP_OPEN, ttl_dns_cache=600, ssl=_certificates()),
                    timeout=aiohttp.ClientTimeout(total=None, sock_connect=CONNECT, sock_read=SILENT), cookie_jar=aiohttp.DummyCookieJar(),
                    # Packed, the words of an answer would wait somewhere until there are enough of them.
                    headers={"anthropic-version": VERSION, "user-agent": AGENT, "accept-encoding": "identity"})
            return self._http

    @property
    def warm(self) -> bool:
        """Is there most likely a connection that can be used at once?"""
        return abs(time.time() - self._last) < KEEP_OPEN - 20

    def used(self, cut: bool = False) -> None:
        """A connection has done its work. cut: we have hung up, so it is gone."""
        self._last = 0.0 if cut else time.time()

    async def send(self, method: str, path: str, body: dict | None = None) -> aiohttp.ClientResponse:
        """Raises ApiError when there is no connection. Whoever gets the answer has to close it."""
        await self._open()                              # now we also know whether there is a proxy
        headers = {"authorization": f"Bearer {self.key}"} | ({"anthropic-workspace-id": self.workspace} if self.workspace else {})
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")
            headers["content-type"] = "application/json"
        packed = data is not None and len(data) > PACK_FROM and self.packs is not False and not self._proxy
        if packed:                                      # Claude Code does the same, and like us not through a proxy
            data, headers["content-encoding"] = await asyncio.to_thread(gzip.compress, data, 1), "gzip"
        if (rest := self._quiet_until - time.monotonic()) > 0:
            await asyncio.sleep(rest)
        for last in (False, False, True):
            http, me = await self._open(), object()
            self._waiting[me] = time.monotonic()
            try:
                r = await http.request(method, self.base + path, data=data, headers=headers, proxy=self._proxy, allow_redirects=False)
                break
            except (aiohttp.ServerDisconnectedError, aiohttp.ClientOSError) as e:
                # Mostly an idle connection that the other side has given up in this very moment. The next try gets another one.
                if last or isinstance(e, aiohttp.ClientConnectorError):
                    raise _no_line(e) from e
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                raise _no_line(e) from e
            finally:
                self._waiting.pop(me, None)
        self.used()
        if packed and r.status == 200:
            self.packs = True
        elif packed and r.status in (400, 415) and self.packs is None:
            # Perhaps something in between does not understand that. A failed question costs nothing: once more, as it is.
            r.release()
            self.packs = False
            again = await self.send(method, path, body)
            if again.status == r.status:
                self.packs = None                       # it was something else
            return again
        for name in ("requests", "input_tokens", "output_tokens"):
            if (n := r.headers.get(f"anthropic-ratelimit-{name.replace('_', '-')}-limit", "")).isdecimal():
                self.allowed[name] = int(n)
        return r

    def rest_now(self, seconds: float) -> None:
        self._quiet_until = max(self._quiet_until, time.monotonic() + seconds)

    @property
    def pictures_a_minute(self) -> int | None:
        """How often this account may look at the screen. New accounts begin with less than what Anthropic publishes."""
        if not self.allowed:
            return None
        return min(self.allowed.get("requests", 1 << 30), self.allowed.get("input_tokens", 1 << 30) // 2000, self.allowed.get("output_tokens", 1 << 30) // 100)

    async def ask_json(self, path: str) -> dict:
        """A question that costs nothing. Raises ApiError."""
        r = await self.send("GET", path)
        try:
            body = await r.read()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            raise _no_line(e) from e
        finally:
            r.release()
        self.used()
        if r.status != 200:
            raise explain(r.status, r.headers, body)
        return json.loads(body)

    async def knock(self, model: str) -> None:
        """Have a connection open by the time the person has said what they want."""
        if not self.warm:
            await self.ask_json(f"/v1/models/{model}")

    async def successor(self, model: str, line: str) -> str:
        """Anthropic retires its models about a year after they came, and this program may be older than that. Take the newest of the
        same line that can see and that takes our effort. Raises ApiError when there is none."""
        found = [m for m in (await self.ask_json("/v1/models?limit=100")).get("data", [])
                 if m.get("line") == line and m.get("id") != model and m.get("lifecycle", "active") != "retired"
                 and _can(m, "image_input") and _can(m, "effort", "low")]
        if not found:
            raise ApiError("unknown", "model", f"{model} is not there, and no other {line} either")
        self.instead[model] = max(found, key=lambda m: m.get("created_at", ""))["id"]
        log.warning("%s is not there any more; using %s", model, self.instead[model])
        return self.instead[model]

    async def close(self) -> None:
        """Hang up. The next question opens a new connection."""
        old, self._http, self._old, self._last = (self._http, self._old), None, None, 0.0
        for http in old:
            if http:
                await http.close()


def _can(model: dict, *path: str) -> bool:
    v: Any = model.get("capabilities") or {}
    for p in path:
        v = v.get(p) or {}
    return bool(v.get("supported"))


# ---------------------------------------------------------------- one conversation


class _Events:
    """Cuts what arrives into the events of the stream. A chunk may end anywhere, also in the middle of a Thai letter."""

    def __init__(self) -> None:
        self._rest = b""

    def feed(self, chunk: bytes) -> list[dict]:
        *whole, self._rest = (self._rest + chunk).replace(b"\r\n", b"\n").split(b"\n\n")
        out = []
        for event in whole:
            data = b"\n".join(line[5:].strip() for line in event.split(b"\n") if line.startswith(b"data:"))
            if data:
                out.append(json.loads(data))            # the name of the event stands in there once more, as "type"
        return out


@dataclass
class _Turn:
    question: dict                                      # the message as it is sent
    pictures: int
    pieces: asyncio.Queue = field(default_factory=asyncio.Queue)        # str, or None at the end
    given: list[str] = field(default_factory=list)      # the pieces that somebody has taken
    blocks: dict[int, dict] = field(default_factory=dict)               # the answer as Claude builds it: thoughts and text
    complete: set[int] = field(default_factory=set)     # which of them have their end
    used: dict[str, Any] = field(default_factory=dict)  # tokens, as Claude counts them
    model: str = ""                                     # who answers
    stop: str = ""                                      # why it ended
    details: dict = field(default_factory=dict)         # more about that, for a refusal
    sent: bool = False                                  # it is on its way, and will be charged whether we wait for it or not
    over: bool = False                                  # nobody reads it any more, and what stays of it is in the conversation
    done: bool = False                                  # Claude has said that this was all
    settled: bool = False                               # it has been charged, or was for free
    error: BrainError | None = None
    work: asyncio.Task | None = None


class ApiBrain:
    """One conversation, see `Brain` in brain.py. Besides it has

    warm()      have the standing instructions in the cache before they are needed. That costs money, the open connection does not
    """

    models: ClassVar[Mapping[str, str]] = {name: PROFILES[name].model for name in ("standard", "careful", "light")}

    def __init__(self, system: str, model: str | ApiProfile = "standard", *, on_usage: Callable[[Usage], None] | None = None,
                 line: Line | None = None, purse: Purse | None = None):
        """line, purse: for tests. Without them the conversation uses what belongs to the person, see ACCOUNT."""
        self.profile = PROFILES[model] if isinstance(model, str) else model
        self.line, self.purse, self.on_usage = line, purse, on_usage
        self.usage = ApiUsage()
        self.request_id = ""                            # of the last question: Anthropic's support asks for it
        self.last_used = time.monotonic()
        self._ended = 0.0                               # when the last answer did, by the clock on the wall: Claude forgets during our sleep too
        # The longer time has to come first. An hour costs twice the input instead of 1.25 times, and pays from the second request on
        # that comes more than five minutes after the one before.
        self._system = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral", "ttl": "1h"}}]
        self._name = hashlib.sha256(f"{self.profile.model} {self.profile.effort} {self.profile.thinking} {system}".encode("utf-8", "replace")).hexdigest()
        self._messages: list[dict] = []
        self._turn: _Turn | None = None                 # Claude is still writing
        self._read: _Turn | None = None                 # somebody is still reading, perhaps what has long been written
        self._closed = False
        self._chores: set[asyncio.Task] = set()

    @classmethod
    def check(cls) -> list[Check]:
        """For `khubin doctor`: is there a key, does Claude know it, is there money behind it?"""
        if not (key := saved_key()):
            return [Check(False, *TEXTS["no_key"], TEXTS["no_key_sub"])]

        async def look() -> KeyCheck:
            line = Line(key, base=ACCOUNT.base)
            try:
                return await check_key(line)
            finally:
                await line.close()

        if (k := asyncio.run(look())).error:
            says, fix = words(k.error)
            return [Check(False, says[0], f"{says[1]} ({k.error})", fix)]
        month = ACCOUNT.purse.month
        out = [Check(True, f"คีย์ Claude ใช้ได้ (เดือนนี้ใช้ไปราว ${month:.2f})", f"The Claude key works (about ${month:.2f} spent this month)")]
        if k.pictures_a_minute is not None and k.pictures_a_minute < ENOUGH:
            out.append(Check(None, *(w.format(k.pictures_a_minute) for w in WORDS["key.slow_account"])))
        return out

    @classmethod
    async def watch(cls, report: Callable[[BrainError], None], say: Callable[[Both], None]) -> None:
        """A key can have an end. Say so when Khubin starts, and not in the middle of the first request."""
        try:
            if (line := await ACCOUNT.line()).key:
                await line.ask_json(f"/v1/models/{cls.models['standard']}")
        except ApiError as e:
            if e.code == "bad_key":                     # anything else may well be over when somebody asks: at the start there is often no Wi-Fi
                report(e)

    @property
    def healthy(self) -> bool:
        if self._closed or self.line is None:
            return False
        if self._turn or not self._messages:
            return True
        return self.usage.pictures < MOST_PICTURES and abs(time.time() - self._ended) < FORGOTTEN

    @property
    def model(self) -> str:
        return self.line.instead.get(self.profile.model, self.profile.model)

    async def start(self) -> None:
        """Ready at once. Raises BrainError only when there is no key: whether it is any good shows with the first question."""
        if self.line is None:
            ACCOUNT.users.add(self)
            line = await ACCOUNT.line()
            if not line.key:
                raise ApiError("no_key")
            self.line, self.purse = line, self.purse or ACCOUNT.purse
        if not self.line.key:
            raise ApiError("no_key")
        self._later(self.line.knock(self.model))

    async def warm(self) -> None:
        """Have the standing instructions read before the first question. Only when somebody has begun to type or to speak: it costs
        2.5 cents with Opus when nobody has asked for an hour, and that is wasted when nothing follows."""
        if self.line.cached.get(self._name, 0.0) > time.monotonic() + 60:
            await self.line.knock(self.model)
            return
        self.line.cached[self._name] = time.monotonic() + 90        # another conversation need not do the same at the same time
        r = await self.line.send("POST", "/v1/messages", self._settings() | {"max_tokens": 0, "messages": [{"role": "user", "content": "."}]})
        try:
            body = await r.read()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            raise _no_line(e) from e
        finally:
            r.release()
        if r.status != 200:
            self.line.cached.pop(self._name, None)
            raise explain(r.status, r.headers, body)
        self._in_cache()
        self._charge(self.model, json.loads(body).get("usage") or {})

    def _later(self, work: Coroutine[Any, Any, None]) -> None:
        """Something that nobody waits for. When it fails the real question will meet the same problem, and report it."""
        async def quietly() -> None:
            try:
                await work
            except BrainError as e:
                log.info("getting ready: %s %s", e.code, e)

        t = asyncio.create_task(quietly(), name="brain-ready")
        self._chores.add(t)
        t.add_done_callback(self._chores.discard)

    # ---- the question

    def _settings(self) -> dict:
        """What has to be the same in every question, or the cache is lost."""
        s: dict[str, Any] = {"model": self.model, "system": self._system, "output_config": {"effort": self.profile.effort}}
        if self.profile.thinking:
            s["thinking"] = {"type": self.profile.thinking}
        return s

    def _body(self, turn: _Turn) -> dict:
        # The outer mark sits on the last picture by itself and moves on with every question: whatever stood before it is read from
        # the cache, at a twentieth of the price.
        return self._settings() | {"max_tokens": MOST_OUTPUT, "stream": True, "cache_control": {"type": "ephemeral"},
                                   "messages": [*self._messages, turn.question]}

    async def ask(self, text: str, pictures: Sequence[bytes] = ()) -> AsyncIterator[str]:
        """Send one message with JPEG pictures and yield the answer as it is written. Ends early, without error, when interrupted."""
        if self._closed:
            raise ApiError("unknown", "", "this conversation is closed")
        if self.line is None:
            await self.start()
        if self.purse and self.purse.empty:
            raise ApiError("limit", "budget", "the budget of this month is used up")     # no date: they can raise it now
        if self._turn:
            self._break_off(self._turn)                 # somebody asks for real: the old answer is of no use any more
        content: list[dict] = [{"type": "text", "text": text if text.strip() else "."}]
        content += [{"type": "image", "source": {"type": "base64", "media_type": _kind_of(p), "data": base64.b64encode(p).decode()}} for p in pictures]
        turn = self._turn = self._read = _Turn({"role": "user", "content": content}, len(pictures))
        self.last_used = time.monotonic()
        self.usage.pictures += len(pictures)
        turn.work = asyncio.create_task(self._answer(turn), name="brain-answer")
        self._chores.add(turn.work)
        turn.work.add_done_callback(self._chores.discard)
        try:
            while (piece := await turn.pieces.get()) is not None:
                turn.given.append(piece)
                yield piece
            if turn.error:
                raise turn.error
        finally:
            self._break_off(turn)                       # whoever asked may have gone away: a new instruction, a stop

    async def interrupt(self) -> None:
        """Stop the running answer. What was already yielded stays part of the conversation."""
        if turn := self._turn or self._read:
            self._break_off(turn)

    async def close(self) -> None:
        self._closed = True
        if self._turn:
            self._break_off(self._turn)
        for t in list(self._chores):
            t.cancel()                                  # also an answer that we only wait for to end
        await ACCOUNT.left(self)

    # ---- the answer

    async def _answer(self, turn: _Turn) -> None:
        """Get the answer, with a few more tries as long as not a word of it has come."""
        tries, error, began = 0, None, time.monotonic()
        try:
            if self.line.failed and began - self.line.failed[0] < 0.5:
                raise self.line.failed[1]               # another conversation has just tried for seconds, and Mind asks us instead
            while True:
                try:
                    await self._once(turn)
                    return
                except ApiError as e:
                    if turn.over:                       # the line broke after the last word: nobody misses anything
                        return
                    if said := _said(turn):             # it has been carried out already: whoever asks again goes on from there
                        log.warning("the answer broke off: %s", e)
                        self._finish(turn, None if said.endswith("\n") or turn.stop == "end_turn" else e, keep=True)
                        return
                    turn.blocks.clear()                 # thoughts at most: nobody has seen anything yet
                    turn.complete.clear()
                    turn.sent = False                   # and what fails is not charged
                    if e.reason == "model" and self.profile.model not in self.line.instead:
                        await self.line.successor(self.profile.model, self.profile.line)
                        continue
                    if e.again is None or tries >= len(PAUSES) or e.again > LONGEST_WAIT or time.monotonic() - began > PATIENCE:
                        raise
                    log.info("another try: %s", e)
                    if e.reason == "rate":
                        self.line.rest_now(e.again)
                    else:
                        await asyncio.sleep(max(e.again, PAUSES[tries]))
                    tries += 1
        except BrainError as e:
            error = e
        except Exception as e:                          # whoever waits for the answer must always get an end
            error = ApiError("unknown", "", repr(e)[:300])
        finally:
            if error:
                if error.code == "network" and error.again is not None:
                    self.line.failed = time.monotonic(), error
                self._finish(turn, error)
            self._settle(turn)                          # also when we have been cancelled

    async def _once(self, turn: _Turn) -> None:
        turn.sent, turn.model = True, self.model
        r = await self.line.send("POST", "/v1/messages", self._body(turn))
        self.request_id = r.headers.get("request-id", "")
        try:
            if r.status != 200:
                raise explain(r.status, r.headers, await r.read())
            events = _Events()
            async for chunk in r.content.iter_any():
                for e in events.feed(chunk):
                    self._hear(turn, e)
            if not turn.over:
                raise ApiError("network", "broken_off", "the answer has no end", again=0.0)
            self.line.used()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            raise _no_line(e) from e
        except (ValueError, KeyError) as e:
            raise ApiError("network", "broken_off", f"an event that makes no sense: {e!r}"[:300], again=0.0) from e
        finally:
            r.close()                                   # keeps a connection that was read to its end, and cuts any other at once

    def _hear(self, turn: _Turn, e: dict) -> None:
        """One event of the stream. New kinds may come at any time and are left alone."""
        kind = e.get("type")
        if kind == "content_block_delta":
            block, d = turn.blocks.setdefault(e["index"], {}), e["delta"]
            if turn.over:
                self._hang_up(turn)                     # it goes on, but nobody listens
            elif d.get("type") == "text_delta":
                block["text"] = block.get("text", "") + d["text"]
                turn.pieces.put_nowait(d["text"])
            elif d.get("type") == "thinking_delta":
                block["thinking"] = block.get("thinking", "") + d.get("thinking", "")
            elif d.get("type") == "signature_delta":
                block["signature"] = d["signature"]
        elif kind == "message_start":
            turn.used = dict(e["message"].get("usage") or {})
            turn.model = e["message"].get("model") or turn.model
            self.usage.tokens = tokens_read(turn.used)
            self._in_cache()
        elif kind == "content_block_start":
            turn.blocks[e["index"]] = dict(e["content_block"])
        elif kind == "content_block_stop":
            turn.complete.add(e["index"])
        elif kind == "message_delta":
            turn.stop, turn.details = e["delta"].get("stop_reason") or turn.stop, e["delta"].get("stop_details") or {}
            turn.used |= {k: v for k, v in (e.get("usage") or {}).items() if v is not None}        # these are sums, not additions
        elif kind == "message_stop":
            turn.done = True
            self._settle(turn)
            self._finish(turn)
        elif kind == "error":
            raise explain(0, {}, e)

    def _in_cache(self) -> None:
        self.line.cached[self._name] = time.monotonic() + HOUR

    # ---- its end

    def _finish(self, turn: _Turn, error: BrainError | None = None, keep: bool = False) -> None:
        """Claude has come to the end, or the line has broken. When that was in the middle of a line this is an error, and not a quiet
        end: the reader would take half a line for a whole one, and click at 910 6 instead of 910 640."""
        if turn.over:
            return
        if turn.stop == "refusal":
            # Whatever led to it must not stay in the conversation: Claude would refuse every later question too.
            error = ApiError("refused", turn.details.get("category") or "", turn.details.get("explanation") or "")
        elif turn.stop in ("max_tokens", "model_context_window_exceeded"):
            if not _said(turn).endswith("\n"):
                error, keep = ApiError("unknown", "cut_off"), True
        self._end(turn, [] if error and not keep else self._kept(turn, _said(turn)), error)

    def _break_off(self, turn: _Turn) -> None:
        """Nobody reads this answer any more. What nobody has read has not happened, and nobody shall read it any more."""
        if self._read is turn:
            self._read = None
        read, unread = "".join(turn.given), False
        while not turn.pieces.empty():
            unread |= turn.pieces.get_nowait() is not None
        if turn.over:                                   # all of it was here already
            turn.error = None
            turn.pieces.put_nowait(None)
            if unread and self._messages and self._messages[-2] is turn.question:
                del self._messages[-2:]
                self._remember(turn, self._kept(turn, read))
            return
        self._end(turn, self._kept(turn, read), None)
        if read.endswith("\n"):
            # Mostly it was complete: its reader leaves with the line "look" or "done". Then its end is only a moment away. It brings
            # the exact number of tokens, and leaves us an open connection. But one more word, and we hang up.
            asyncio.get_running_loop().call_later(FAREWELL, self._hang_up, turn)
        else:
            self._hang_up(turn)

    def _hang_up(self, turn: _Turn) -> None:
        """Cut the connection. There is no other way to make Claude stop."""
        if turn.settled:
            return
        self._settle(turn)
        if turn.work:
            turn.work.cancel()
        self.line.used(cut=True)
        if not self._closed:
            self._later(self.line.knock(self.model))    # the next question comes soon, and shall find an open connection

    def _end(self, turn: _Turn, answer: list[dict], error: BrainError | None) -> None:
        turn.over, turn.error, self._ended = True, error, time.time()
        if self._turn is turn:
            self._turn = None
        self._remember(turn, answer)
        turn.pieces.put_nowait(None)

    def _remember(self, turn: _Turn, answer: list[dict]) -> None:
        if answer:
            self._messages += [turn.question, {"role": "assistant", "content": answer}]
        else:                                           # without an answer the question counts as not asked: it will come again
            self.usage.pictures = max(0, self.usage.pictures - turn.pictures)

    def _settle(self, turn: _Turn) -> None:
        """Count what it has cost, once. Failed questions are for free, and so are some that were refused before the first word."""
        if turn.settled:
            return
        turn.settled = True
        refused = turn.stop == "refusal"
        if turn.sent and (not turn.error or _said(turn)) and (not refused or _said(turn) or turn.details.get("category") in PAID_REFUSALS):
            self._charge(turn.model, self._used(turn))

    @staticmethod
    def _kept(turn: _Turn, text: str) -> list[dict]:
        """What of the answer goes into the conversation: the text, and the thoughts before it, which go back exactly as they came or
        not at all."""
        if not text.strip():
            return []
        out: list[dict] = []
        for i, b in sorted(turn.blocks.items()):
            if b.get("type") == "thinking" and i in turn.complete and b.get("signature"):
                out.append({"type": "thinking", "thinking": b.get("thinking", ""), "signature": b["signature"]})
            elif b.get("type") == "redacted_thinking":
                out.append({"type": "redacted_thinking", "data": b["data"]})
            elif b.get("type") == "text":
                break                                   # without tools there are no thoughts after the first word
        return [*out, {"type": "text", "text": text}]

    def _used(self, turn: _Turn) -> dict[str, Any]:
        """The tokens of an answer. When we have hung up, nobody tells us its sum, but Anthropic charges for it all the same."""
        used = dict(turn.used)
        if not used:                                    # not even its beginning was there
            system, new = round(len(self._system[0]["text"]) / LETTERS_PER_TOKEN), turn.pictures * PICTURE_TOKENS + 150
            if self.line.cached.get(self._name, 0.0) > time.monotonic():
                used = {"cache_read_input_tokens": self.usage.tokens or system, "cache_creation_input_tokens": new}
            else:
                used = {"cache_creation_input_tokens": system + new, "cache_creation": {"ephemeral_1h_input_tokens": system}}
        if not turn.done:
            used["output_tokens"] = max(used.get("output_tokens") or 0, round(len(_said(turn)) / LETTERS_PER_TOKEN))
        return used

    def _charge(self, model: str, used: Mapping[str, Any]) -> None:
        u, usd = self.usage, cost(model, used)
        if usd is None:                                 # a model that is younger than this program: the one before it is the best guess
            u.priced, usd = False, cost(self.profile.model, used) or 0.0
        u.last_usd = usd
        u.usd += usd
        if self.purse:
            self.purse.add(usd)
            u.today, u.month = self.purse.today, self.purse.month
            if self.purse.budget:
                u.limit, u.used, u.resets_at = "budget", u.month / self.purse.budget, round(_first_of_next_month().timestamp())
                u.warning = u.used >= 0.8
        if self.on_usage:
            self.on_usage(u)


def _said(turn: _Turn) -> str:
    return "".join(b.get("text", "") for _, b in sorted(turn.blocks.items()) if b.get("type") == "text")


def _kind_of(picture: bytes) -> str:
    return "image/webp" if picture[8:12] == b"WEBP" else "image/png" if picture.startswith(b"\x89PNG") else "image/jpeg"


def _first_of_next_month() -> datetime:
    return datetime.combine((date.today().replace(day=1) + timedelta(days=32)).replace(day=1), datetime.min.time())


# ---------------------------------------------------------------- is this key any good?


@dataclass
class KeyCheck:
    ok: bool
    error: ApiError | None = None
    pictures_a_minute: int | None = None                # None when nobody has said


async def check_key(line: Line, profile: str | ApiProfile = "standard") -> KeyCheck:
    """Ask Claude about the key: whether it knows it, whether it may use the model, and whether there is money behind it.

    The first question is free. The second is ten words long and goes to the cheapest model, because nothing else tells whether the
    account has credit: about 0.0002 cents.
    """
    p = PROFILES[profile] if isinstance(profile, str) else profile
    try:
        if not line.key:
            raise ApiError("no_key")
        try:
            await line.ask_json(f"/v1/models/{p.model}")
        except ApiError as e:
            if e.reason != "model":
                raise
            await line.successor(p.model, p.line)
        r = await line.send("POST", "/v1/messages", {"model": line.instead.get(PROFILES["light"].model, PROFILES["light"].model), "max_tokens": 1,
                                                     "messages": [{"role": "user", "content": "Is this key good? Answer with one word."}]})
        try:
            body = await r.read()
        finally:
            r.release()
        if r.status != 200 and (e := explain(r.status, r.headers, body)).code != "overloaded":
            raise e                                     # when Claude is only busy the key is good
        return KeyCheck(True, None, line.pictures_a_minute)
    except ApiError as e:
        return KeyCheck(False, e)
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
        return KeyCheck(False, _no_line(e))


# ---------------------------------------------------------------- the person's own key


def saved_key() -> str:
    """"" without one. May block for some seconds: the store belongs to the system."""
    if key := os.environ.get(KEY_HERE):
        return key
    try:
        return host.secret_get(SECRET) or ""
    except Exception as e:                              # never the text: nobody knows what a store of keys writes into it
        log.warning("the key could not be read: %s", type(e).__name__)
        return ""


def tidy(text: str) -> str:
    """What people paste: with blanks around it, in quotes, or the whole line of a manual."""
    m = re.search(r"sk-ant-[A-Za-z0-9_\-]+", text)
    return m[0] if m else text.strip().strip("\"'")


def what_is_wrong(key: str) -> str:
    """ "" when this looks like a key for us. Whether it is good only Claude can tell.

    admin: it manages an organization and cannot talk to Claude. subscription: a sign-in of Claude Code, which other programs must not
    use. short: a part is missing; the Console shows a key only once, and shortened ever after.
    """
    if key.startswith("sk-ant-admin"):
        return "admin"
    if key.startswith(("sk-ant-oat", "sk-ant-ort", "sk-ant-sid")):
        return "subscription"
    if not key.startswith("sk-ant-"):
        return "no_key"
    return "short" if len(key) < 40 or "..." in key else ""


@dataclass
class Taken:
    """What has become of a key that somebody has pasted."""
    kept: bool                          # it is in use now, and Mind has to be renewed
    says: Both                          # one sentence for the person
    fix: Both | str = ""
    code: str = ""                      # "" when all is well, or as in BrainError


class Account:
    """What all conversations share: the key, the line to Claude and what it has cost."""

    def __init__(self, base: str = API):
        self.base = base
        self.users: weakref.WeakSet[ApiBrain] = weakref.WeakSet()       # conversations that have begun and are not closed
        self._purse: Purse | None = None
        self._line: Line | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._old: list[Line] = []
        self._unsaved = ""                              # a key that works but could not be saved

    @property
    def purse(self) -> Purse:
        """purse.budget: dollars a month after which we stop, 0 for none."""
        path = host.state_dir() / "spent.json"
        if self._purse is None or self._purse.path != path:
            self._purse = Purse(path, self._purse.budget if self._purse else 0.0)
        return self._purse

    async def line(self) -> Line:
        key = self._unsaved or await asyncio.to_thread(saved_key)
        if self._line is None or self._line.key != key or self._loop is not asyncio.get_running_loop():
            self._use(Line(key, base=self.base))
        return self._line

    def _use(self, line: Line) -> None:
        if self._line and self._loop is asyncio.get_running_loop():
            self._old.append(self._line)                # perhaps an answer still comes through it
        self._line, self._loop = line, asyncio.get_running_loop()

    async def left(self, brain: ApiBrain) -> None:
        """A conversation is over. After the last one nothing stays open."""
        if brain in self.users:
            self.users.discard(brain)
            if not self.users:
                await self.close()

    async def close(self) -> None:
        """Hang up everywhere. The key stays, and the next question opens a new connection."""
        lines, self._old = [*self._old, self._line], []
        for line in lines:
            if line:
                await line.close()

    async def take(self, pasted: str, model: str = "standard") -> Taken:
        """A key that somebody has pasted. One that Claude does not know is not kept, and the one before it stays in use. One without
        credit is: the person will buy some, and should not have to paste it again. Afterwards Mind has to be renewed: what Claude
        thought for one account it does not take back from another."""
        key = tidy(pasted)
        if wrong := what_is_wrong(key):
            return Taken(False, WORDS[f"key.{wrong}"], code="no_key" if wrong == "no_key" else "bad_key")
        line = Line(key, base=self.base)
        k = await check_key(line, model)
        if k.error and k.error.code == "bad_key":
            await line.close()
            return Taken(False, *words(k.error), k.error.code)
        self._use(line)
        try:
            await asyncio.to_thread(host.secret_put, SECRET, key)
            self._unsaved = ""
        except OSError as e:
            log.error("the key could not be saved: %s", e)
            self._unsaved = key
        if k.error:
            return Taken(True, *words(k.error), k.error.code)
        if self._unsaved:
            return Taken(True, WORDS["key.not_saved"])
        if k.pictures_a_minute is not None and k.pictures_a_minute < ENOUGH:
            th, en = WORDS["key.slow_account"]
            return Taken(True, (th.format(k.pictures_a_minute), en.format(k.pictures_a_minute)))
        return Taken(True, WORDS["key.good"])

    async def forget(self) -> None:
        """Take the key off this computer. In the Console it goes on working until somebody deletes it there."""
        self._unsaved = ""
        await asyncio.to_thread(host.secret_delete, SECRET)
        self._use(Line("", base=self.base))
        if not self.users:
            await self.close()


ACCOUNT = Account()


def on_a_desk() -> dict[str, Any]:
    """For the bench: a Khubin on a virtual desktop has a KHUBIN_HOME of its own, and so no key."""
    return {"env": {KEY_HERE: key}} if (key := saved_key()) else {}
