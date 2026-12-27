"""Google Gemini as the AI, paid for (or used free of charge) with the person's own API key.

The API forgets everything between two calls, so the conversation lives here and goes along each time: all the words, but only the
newest pictures. It is asked over plain HTTPS (streamGenerateContent), and what it writes is passed on as it arrives, with its places
on a grid of 0 to 1000 turned into pixels (grid.py).

Everything about models, prices and limits is as of 26 December 2026. A key is never written into an address, a message or a log.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import re
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator, Awaitable, Callable, ClassVar, Mapping, Sequence

import aiohttp

from ..brain import FINAL, Both, Brain, BrainError, Check, Usage
from ..prompt import picture_size
from ..texts import TEXTS
from . import keys
from .grid import Grid, Places
from .keys import on_a_desk  # noqa: F401  (the bench asks the file of a brain for it)
from .net import tidy, trusted, way_out
from .purse import Purse
from .way import ASKING, GONE, GOOD, NOT_SAVED, Consent, Step, Taken, Tell, Way, of_another, refused

# v1 is the stable one: a program that people install and forget must not break when Google tries something out in v1beta. Google's own
# libraries have used it since November 2026, and it knows every field we send.
BASE = "https://generativelanguage.googleapis.com/v1"
SECRET = "gemini"                                       # the name of the key in the key store
CLIENT = "khubin-desktop/1.0"                           # Google asks programs to say who they are; it is the same for everybody


@dataclass(frozen=True)
class Profile:
    model: str
    thinking: str                                       # minimal | low | medium | high; it cannot be switched off altogether
    instead: str = ""                                   # answers when this one is overloaded, gone, or used up for today


PROFILES = {
    "standard": Profile("gemini-helium", "minimal", "gemini-3.5-flash-lite"),
    "careful": Profile("gemini-helium", "medium", "gemini-4-hydrogen"),
    "light": Profile("gemini-3.5-flash-lite", "minimal", "gemini-3.1-flash-lite"),
}
# The levels a model knows; asking for another one is an error 400.
LEVELS = {
    "gemini-helium": ("minimal", "low", "medium", "high"), "gemini-4-hydrogen": ("low", "medium", "high"), "gemini-4-neon": ("low", "medium", "high"),
    "gemini-4-carbon": ("low", "medium", "high"), "gemini-3.8-flash": ("low", "medium", "high"), "gemini-3.6-flash": ("minimal", "low", "medium", "high"),
    "gemini-3.5-flash-lite": ("minimal", "low", "medium", "high"), "gemini-3.1-flash-lite": ("minimal", "low", "medium", "high"),
}
# USD per million tokens: read, read from the cache, written (thinking counts as written). Paid tier, "standard".
PRICES = {
    "gemini-helium": (1.50, 0.075, 7.50), "gemini-4-hydrogen": (1.50, 0.075, 7.50), "gemini-4-neon": (3.00, 0.15, 15.00), "gemini-4-carbon": (4.00, 0.20, 20.00),
    "gemini-3.8-flash": (1.50, 0.15, 7.50), "gemini-3.6-flash": (1.50, 0.15, 7.50),           # half of it until 31 December 2026
    "gemini-3.5-flash-lite": (0.30, 0.03, 2.50), "gemini-3.1-flash-lite": (0.25, 0.025, 1.50),
}
# From this day on a token that is put into the cache costs more than one that is only read. The API does not say which those are.
CACHE_WRITES_COST = datetime(2027, 1, 12, 8, tzinfo=timezone.utc).timestamp(), 1.25
# Requests a day without paying. Google shows them only to the owner of the key; these are what users were told in error messages.
FREE_A_DAY = {"gemini-helium": 20, "gemini-3.8-flash": 20, "gemini-3.6-flash": 20, "gemini-3.5-flash-lite": 500, "gemini-3.1-flash-lite": 500}
PAID_ONLY = "gemini-4-neon"                             # without a paid key it answers with an error, which tells what kind of key it is

FEWEST, MOST = 2, 4                                     # pictures that go along: past MOST they are cut to FEWEST, so that the cache stays useful in between
LONGEST = {"minimal": 8192, "low": 8192}                # tokens of one answer with its thoughts: a brake for an answer that never ends
TRIES = 2                                               # calls for one question when Google is overloaded: the second goes to the other model
SHORT_WAIT = 6.0                                        # seconds; a limit per minute that ends so soon is waited for
IDLE = 50                                               # seconds; a line that has been quiet for longer is not trusted any more
SLOW = {"minimal": 4.0, "low": 6.0}                     # seconds of silence before the person hears that it takes longer than usual; 20 for the others
GOES_ON = ("broke_off", "busy", "internal", "odd_answer")       # ends of an answer after which the next picture may simply go on from there


# ---------------------------------------------------------------- what can go wrong


# What the person reads, in Thai and in English: what is wrong, and what to do about it. What is not here has its words in core/texts.py.
WORDS: dict[str, tuple[Both, Both | None]] = {
    "no_key": (("ยังไม่ได้ใส่คีย์ Gemini", "There is no Gemini key yet"), TEXTS["no_key_sub"]),
    "key_invalid": (("Google ไม่รู้จักคีย์นี้", "Google does not know this key"), ("คัดลอกคีย์มาใส่ใหม่ในการตั้งค่า", "Copy it again and enter it in Settings")),
    "key_new": (("Google ยังไม่รับคีย์นี้", "Google does not accept this key yet"),
                ("ถ้าเพิ่งสร้าง รอหนึ่งนาทีแล้วลองใหม่ ถ้ายังไม่ได้ ให้คัดลอกใหม่ทั้งคีย์ หรือสร้างคีย์ใหม่",
                 "If it is new, wait a minute and try again. If that does not help, copy the whole key again or make a new one")),
    "no_access": (("Google ไม่ให้โปรเจกต์ของคีย์นี้ใช้งาน", "Google does not let the project of this key in"),
                  ("ดูสาเหตุที่ aistudio.google.com/projects", "aistudio.google.com/projects tells you why")),
    "key_blocked": (("Google ปิดคีย์นี้แล้ว", "Google has blocked this key"), ("สร้างคีย์ใหม่ที่ aistudio.google.com/apikey", "Make a new one at aistudio.google.com/apikey")),
    "verify": (("Google ขอให้ยืนยันด้วยมือถือ", "Google wants you to confirm with your phone"), ("เปิด aistudio.google.com/projects", "Open aistudio.google.com/projects")),
    "region": (("Gemini ใช้จากที่นี่ไม่ได้", "Gemini is not available where you are"), ("ถ้าเปิด VPN อยู่ ให้ปิดก่อน", "If a VPN is on, turn it off")),
    "paid_only": (("Google ไม่ให้คีย์นี้ใช้ฟรี", "This key has no free requests"), ("ตั้งค่าการชำระเงินที่ aistudio.google.com/billing", "Set up billing at aistudio.google.com/billing")),
    "billing": (("การชำระเงินกับ Google มีปัญหา", "There is a problem with your payment to Google"), ("ดูที่ aistudio.google.com/billing", "See aistudio.google.com/billing")),
    "no_credit": (("เครดิต Gemini หมดแล้ว", "Your Gemini credit is used up"), ("เติมที่ aistudio.google.com/billing", "Add some at aistudio.google.com/billing")),
    "own_budget": (TEXTS["budget"], TEXTS["budget_sub"]),
    "per_day": (("โควตาฟรีวันนี้หมดแล้ว", "Today's free requests are used up"), None),
    "per_minute": (("ถามถี่เกินไป รอสักครู่แล้วลองใหม่", "Too many requests at once. Try again in a moment"), None),
    "spending": (("ใช้เงินกับ Google เร็วเกินที่บัญชีนี้ทำได้ รอสักครู่แล้วลองใหม่", "That was more money in a few minutes than this account may spend. Try again in a moment"), None),
    "spend_cap": (("ถึงวงเงินที่ตั้งไว้กับ Google แล้ว", "The spend cap at Google is reached"), ("เพิ่มได้ที่ aistudio.google.com/spend", "Raise it at aistudio.google.com/spend")),
    "model_gone": (("Google ไม่มีโมเดลนี้แล้ว", "Google does not have this model any more"), ("เลือกโหมด AI อื่น หรืออัปเดตคู่บิน", "Choose another AI mode, or update Khubin")),
    "busy": (("ตอนนี้ Gemini ไม่ว่าง รอสักครู่แล้วลองใหม่", "Gemini is busy. Try again in a moment"), None),
    "internal": (("Google ขัดข้องชั่วคราว ลองใหม่อีกครั้ง", "Google has a problem right now. Try again"), None),
    "blocked": (("ตัวกรองของ Google ไม่ยอมให้ตอบเรื่องนี้", "Google's filter has refused this"), ("ลองสั่งอีกแบบ", "Try to say it differently")),
    "certificate": (("ต่อกับ Google อย่างปลอดภัยไม่ได้", "No safe connection to Google"),
                    ("โปรแกรมกันไวรัสหรือเครือข่ายที่ทำงานอาจขวางอยู่", "A virus scanner or the network at work may be in between")),
}
SWITCHED = ("{0} ไม่ว่าง รอบนี้ให้ {1} ตอบแทน", "{0} is busy; {1} answers this time")
SWITCHED_FOR_LONGER = ("{0} ใช้ไม่ได้ตอนนี้ {1} จะตอบแทน", "{0} cannot be used at the moment; {1} answers instead")
FREE = ("คีย์แบบฟรี: Google นำภาพหน้าจอของคุณไปพัฒนาบริการได้ และพนักงานอาจเปิดดูได้ ถ้ามีเรื่องส่วนตัวหรืองานลูกค้าบนจอ ให้ใช้คีย์แบบจ่ายเงิน",
        "Free key: Google may use the pictures of your screen to improve its products, and people there may see them. For anything private or for work, use a paid key")

CODES = {"no_key": "no_key", "key_invalid": "bad_key", "key_new": "bad_key", "key_blocked": "bad_key", "no_access": "bad_key", "verify": "bad_key",
         "model_gone": "unknown", "region": "refused", "own_budget": "limit"}
HOPELESS = {"certificate", "model_gone"}                # besides those whose code says so already


class GeminiError(BrainError):
    """reason: more exact than the code, for a sentence that helps.

    no_key, key_invalid, key_new (wrong, or made less than a minute ago), key_blocked, no_access, verify (Google wants to see a phone), region,
    no_credit, billing (trouble with the payment), own_budget, per_day, per_minute, spending, spend_cap, paid_only (this model is not there for keys without
    payment), model_gone, busy, internal, line, certificate, broke_off, blocked, cut, odd_answer, asked_wrong, too_long
    """

    def __init__(self, code: str, reason: str, message: str = "", resets_at: float | None = None):
        super().__init__(code, message[:400] or reason, None if resets_at is None else math.ceil(resets_at))
        self.free = self.passing = False                # it is a key without payment; the same question may pass the next time
        self.quota: int | None = None
        self.now(reason)

    def now(self, reason: str) -> None:
        says, fix = WORDS.get(reason, (None, None))
        self.reason, self.says, self.fix = reason, says, fix
        self.final = self.code in FINAL or reason in HOPELESS


def problem(reason: str, code: str = "", message: str = "", resets_at: float | None = None) -> GeminiError:
    return GeminiError(code or CODES[reason], reason, message, resets_at)


def explain(status: int, body: object, now: float | None = None) -> GeminiError:
    """An error as the API words it -> what it means for the person. body: the JSON, or the text when it was none."""
    now = time.time() if now is None else now
    if isinstance(body, list):                          # the streaming address wraps errors in a list now and then
        body = body[0] if body else {}
    err = body.get("error", body) if isinstance(body, dict) else {"message": str(body)}
    if not isinstance(err, dict):
        err = {"message": str(err)}
    status = err.get("code") if isinstance(err.get("code"), int) and err.get("code") else status
    text, name = str(err.get("message") or ""), str(err.get("status") or "")
    details = [d for d in err.get("details") or [] if isinstance(d, dict)]
    whys = " ".join(str(d.get("reason") or "") for d in details)
    low = f"{text} {whys}".lower()
    say = f"{status} {name}: {text}"

    if status == 401:                                   # before the words: with keys of the new kind (AQ., all since 28 May 2026) Google
        return problem("key_new", "", say)    # says "API key not valid" to a wrong one and to one that needs another minute
    if "api_key_invalid" in low or "api key not valid" in low or "api key expired" in low:
        return problem("key_invalid", "", say)
    if "free tier is not available in your country" in low:
        return problem("paid_only", "limit", say)
    if "location is not supported" in low or "not available in your country" in low:
        return problem("region", "refused", say)
    if status == 402 or "credit" in low and "deplet" in low:
        return problem("no_credit", "limit", say)
    if status == 403:
        if "free_tier_verification" in low or "must be verified" in low:
            return problem("verify", "", say)
        if "billing" in low or "payment" in low:
            return problem("billing", "limit", say)
        return problem("key_blocked" if "leaked" in low or "blocked" in low else "no_access", "", say)
    if status == 404:
        return problem("model_gone", "", say)
    if status == 429:
        if "spending cap" in low or "spend cap" in low:
            return problem("spend_cap", "limit", say)
        quotas = [v for d in details for v in d.get("violations") or [] if isinstance(v, dict)]
        ids = " ".join(str(v.get("quotaId") or "") for v in quotas)
        wait = next((_seconds(d["retryDelay"]) for d in details if d.get("retryDelay")), None)
        if wait is None and (m := re.search(r"retry in ([\d.]+)\s*(ms|s)\b", low)):
            wait = float(m[1]) / (1000 if m[2] == "ms" else 1)
        if not quotas and wait is None and "resource has been exhausted" in low:
            return problem("busy", "overloaded", say)   # it names no limit because none was reached: Google has no room. Paid keys meet it too
        daily = "perday" in ids.lower() or "per day" in low or (wait or 0) > 3600
        if daily and (wait or 0) <= 3600:
            wait = None                                 # "retry in 34 s" stands there too, but the day is counted until midnight
        e = problem("per_day" if daily else "spending" if "spend" in low else "per_minute", "limit", say,
                    now + wait if wait is not None else pacific_midnight(now) if daily else now + 60)
        e.free = "freetier" in ids.lower() or "free_tier" in low
        e.quota = next((int(v["quotaValue"]) for v in quotas if str(v.get("quotaValue") or "").isdecimal()), None)
        if e.quota is None and (m := re.search(r"limit: (\d+)", low)):
            e.quota = int(m[1])
        if e.quota == 0 and e.free:
            e.resets_at = None
            e.now("paid_only")
        return e
    if status == 400 and ("token count" in low and "exceed" in low or "too long" in low or "payload size" in low):
        return problem("too_long", "too_long", say)
    if status in (500, 502, 503, 504, 408, 499, 409):
        return problem("internal" if status == 500 else "busy", "overloaded", say)
    return problem("asked_wrong" if status == 400 else "odd_answer", "unknown", say)


def _seconds(delay: object) -> float | None:
    m = re.fullmatch(r"([\d.]+)s?", str(delay).strip())
    return float(m[1]) if m else None


def pacific_midnight(now: float) -> float:
    """When the requests of a day are counted anew: midnight in California, 15:00 in Thailand, 14:00 in summer.
    By rule and not from the time zone files, because Windows has none for Python."""
    utc = datetime.fromtimestamp(now, timezone.utc)

    def sunday(month: int, nth: int) -> datetime:
        first = datetime(utc.year, month, 1, tzinfo=timezone.utc)
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (nth - 1))

    summer = sunday(3, 2) + timedelta(hours=10) <= utc < sunday(11, 1) + timedelta(hours=9)     # 2:00 there
    off = timedelta(hours=7 if summer else 8)
    return ((utc - off).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1) + off).timestamp()


# ---------------------------------------------------------------- counting


@dataclass
class Spent:
    """What this conversation has used so far."""
    calls: int = 0
    read: int = 0                                       # tokens, without those from the cache
    cached: int = 0
    written: int = 0                                    # with thoughts
    thoughts: int = 0                                   # of these
    usd: float = 0.0                                    # at the price of the paid tier


_today: dict[tuple[int, str], tuple[float, float]] = {}  # (key, model) -> (until when, requests since the last midnight in California; inf: no use asking)


def _count(key: str, model: str, now: float | None = None) -> tuple[float, float]:
    """One more request today. The API never says how many are left, so we have to count them ourselves."""
    now = time.time() if now is None else now
    until, n = _today.get((hash(key), model), (0.0, 0))
    until, n = (until, n + 1) if now < until else (pacific_midnight(now), 1)
    _today[(hash(key), model)] = (until, n)
    return n, until


# ---------------------------------------------------------------- reading the stream


class _Lines:
    """Bytes -> lines. They end with CR, LF or both and nothing else: a text may well contain other signs that Python takes for a line end."""

    def __init__(self) -> None:
        self._buf, self._cr = b"", False

    def feed(self, data: bytes) -> list[bytes]:
        if self._cr and data[:1] == b"\n":
            data = data[1:]
        self._cr = data[-1:] == b"\r" if data else self._cr
        *lines, self._buf = re.split(rb"\r\n|\r|\n", self._buf + data)
        return lines

    def rest(self) -> bytes:
        rest, self._buf = self._buf, b""
        return rest


async def events(chunks: AsyncIterator[bytes]) -> AsyncIterator[dict]:
    """Server-sent events -> their JSON. An error in the middle of an answer comes as bare JSON over several lines, without "data:"."""
    lines, data, bare = _Lines(), [], b""

    def take(line: bytes) -> list[object]:
        nonlocal data, bare
        if line.startswith(b"data:"):
            data.append(line[6:] if line[5:6] == b" " else line[5:])
        elif not line:
            if data:
                done, data = b"\n".join(data), []
                return [] if done.strip() == b"[DONE]" else [json.loads(done)]
        elif bare or line.lstrip()[:1] in (b"{", b"["):
            bare += line
            try:
                done, bare = json.loads(bare), b""
                return [done]
            except ValueError:
                pass                                    # not all of it has come yet
        return []

    async for chunk in chunks:
        for line in lines.feed(chunk):
            for e in take(line):
                yield e[0] if isinstance(e, list) and e else e          # type: ignore[misc]
    for line in (lines.rest(), b""):
        for e in take(line):
            yield e[0] if isinstance(e, list) and e else e              # type: ignore[misc]


# ---------------------------------------------------------------- the real thing


@dataclass
class _Said:
    """A question and its answer."""
    text: str
    pictures: list[str]                                 # base64
    answer: str = ""


@dataclass
class _Turn:
    pieces: asyncio.Queue = field(default_factory=asyncio.Queue)        # str, or None at the end
    job: asyncio.Task | None = None
    error: GeminiError | None = None
    interrupted: bool = False
    heard: bool = False                                 # something has come
    whole: bool = False                                 # and its last line is complete
    over: bool = False                                  # it has ended by itself, or was hung up


class GeminiBrain:
    """system: the standing instructions as for any other AI, with places in pixels of a picture of this size.
    free: whether the key belongs to a project without payment; None when nobody knows yet (a limit will show it).
    proxy: None for that of the system, "" for none."""

    def __init__(self, system: str, key: str, size: tuple[int, int], profile: str | Profile = "standard", *, free: bool | None = None,
                 on_usage: Callable[[Usage], None] | None = None, on_switch: Callable[[str, str, str], None] | None = None, purse: Purse | None = None,
                 base: str = BASE, proxy: str | None = None):
        self.profile = PROFILES[profile] if isinstance(profile, str) else profile
        self.grid = Grid(size)
        self.system = self.grid.system(system)
        self.free, self.on_usage, self.on_switch, self.purse = free, on_usage, on_switch, purse
        self.usage, self.spent = Usage(), Spent()
        self.model = self.profile.model                 # the one that answers now
        self.last_used = time.monotonic()
        self._key, self._base = tidy(key), base.rstrip("/")
        self._proxy = way_out(self._base) if proxy is None else proxy or None
        self._http: aiohttp.ClientSession | None = None
        self._old: set[aiohttp.ClientSession] = set()   # lines that nobody uses any more
        self._used_at = 0.0                             # by the clock on the wall: the other one may stand still while a laptop sleeps
        self._spoilt = False                            # Google has refused something, and it may have been the conversation before it
        self._turn: _Turn | None = None
        self._said: deque[_Said] = deque()
        self._strayed = False
        self._chores: set[asyncio.Task] = set()
        # For Mind. Its second session means one more request: with 20 of them a day nobody can afford that. And who thinks longer is not hanging yet.
        self.slow_after = SLOW.get(self.profile.thinking, 20.0)
        if free or self.profile.thinking in ("medium", "high"):
            self.second_ask = 45.0 if free else 20.0

    def __repr__(self) -> str:
        return f"<GeminiBrain {self.model}>"            # never the key

    @property
    def healthy(self) -> bool:
        return self._http is not None and not self._http.closed and not self._spoilt

    # ---- beginning and end

    async def start(self) -> None:
        """Ready to be asked: the key is good, the model is there, and the line is open: measured from Thailand, that takes 0.04 to
        0.18 s, which the first question then need not wait. Costs nothing and does not count as a request."""
        if not self._key:
            raise problem("no_key", "", "no key has been entered")
        self._connect()
        self.model = self._usable()
        try:
            try:
                await self._look_up(self.model)
            except GeminiError as e:
                # A model that has been retired is refused with 404, and with a key of the new kind sometimes with 401, as if that were wrong.
                other = self.profile.instead
                if e.reason not in ("model_gone", "key_new", "busy", "internal") or not other or other == self.model:
                    raise
                if e.code != "overloaded":              # that will have passed when somebody asks for real
                    await self._look_up(other)          # fails the same way when it is the key after all
                    self._no_use(self.model, time.time() + 3600)
                    old, self.model = self.model, other
                    self._tell(old, other, "model_gone")
        except BaseException:
            await self.close()
            raise

    def _connect(self) -> aiohttp.ClientSession:
        """The line, or a new one after a rest. A router forgets a quiet line without telling anybody, and so does whoever closes it while
        the laptop sleeps: the next question would then wait for a minute for an answer that nobody is going to give."""
        now = time.time()
        if self._http is None or not 0 <= now - self._used_at < IDLE:
            old, self._http = self._http, aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(limit=8, keepalive_timeout=IDLE + 10, ttl_dns_cache=600, ssl=trusted()),
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=60),
                headers={"x-goog-api-key": self._key, "x-goog-api-client": CLIENT, "Accept-Encoding": "identity"})
            if old:
                self._old.add(old)
                self._later(self._leave_old())
        self._used_at = now
        return self._http

    async def _leave_old(self) -> None:
        for old in list(self._old):
            await old.close()
            self._old.discard(old)

    async def _look_up(self, model: str) -> dict:
        try:
            async with self._connect().get(f"{self._base}/models/{model}", proxy=self._proxy, allow_redirects=False, timeout=aiohttp.ClientTimeout(total=15)) as r:
                body = await _body(r)
                if r.status != 200:
                    raise self._safe(explain(r.status, body))
                return body if isinstance(body, dict) else {}
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            raise self._safe(_line_problem(e)) from None

    # ---- which model

    def _usable(self) -> str:
        """The model of the profile, unless it is known to be of no use for now: Mind makes new sessions all the time, and none of them
        should have to find that out for itself."""
        for m in (self.profile.model, self.profile.instead):
            until, n = _today.get((hash(self._key), m), (0.0, 0))
            if m and not (n == math.inf and time.time() < until):
                return m
        return self.profile.model

    def _no_use(self, model: str, until: float) -> None:
        _today[(hash(self._key), model)] = (until, math.inf)

    async def wake(self) -> None:
        """Open the line again after a rest or a stop, so that the next question need not wait for it. Fails silently."""
        try:
            if self.healthy:
                await self._look_up(self.model)
        except GeminiError:
            pass                                        # the question will meet the same problem and report it

    async def is_free(self) -> bool | None:
        """Is this a key without payment? Then Google may use the pictures of the screen, and people there may look at them.
        Asks a model that only paid keys may use: an error means free; a real answer costs less than 0.001 USD. None: no telling."""
        body = {"contents": [{"role": "user", "parts": [{"text": "Reply with: ok"}]}], "store": False,
                "generationConfig": {"maxOutputTokens": 32, "thinkingConfig": {"thinkingLevel": "LOW"}}}
        if not self.healthy:
            return self.free
        try:
            async with self._connect().post(f"{self._base}/models/{PAID_ONLY}:generateContent", json=body, proxy=self._proxy, allow_redirects=False) as r:
                if r.status == 200:
                    self.free = False
                else:
                    e = explain(r.status, await _body(r))
                    if e.free:
                        self.free = True
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            pass
        return self.free

    async def close(self) -> None:
        if t := self._turn:                             # first of all: whoever waits for an answer need not wait until everything is closed
            t.interrupted = t.over = True
            t.pieces.put_nowait(None)
            if t.job:
                t.job.cancel()
        for c in list(self._chores):
            c.cancel()
        if self._http:
            self._old.add(self._http)
            self._http = None
        await self._leave_old()

    # ---- asking

    async def ask(self, text: str, pictures: Sequence[bytes] = ()) -> AsyncIterator[str]:
        """Send one message with JPEG pictures and yield the answer as it is written. Ends early, without error, when interrupted."""
        if self._turn:
            await self.interrupt()
        if not self.healthy:
            raise problem("odd_answer", "unknown", "not started")
        if self.purse and self.purse.empty:
            raise problem("own_budget")
        if self._strayed:
            text, self._strayed = text + "\nYour last places were not on the grid. x and y go from 0 to 1000.", False
        self.model = self._usable()
        said = _Said(self.grid.message(text), [base64.b64encode(p).decode() for p in pictures])
        self._make_room(len(pictures))
        self.usage.pictures += len(pictures)
        self.last_used = time.monotonic()
        turn = self._turn = _Turn()
        turn.job = asyncio.create_task(self._talk(turn, said), name="gemini-ask")
        try:
            while (piece := await turn.pieces.get()) is not None:
                if turn.interrupted:
                    return
                if piece:
                    yield piece
            if turn.error and not turn.interrupted:
                raise turn.error
        finally:
            # Whoever asked may have gone away: then the answer has to end too, and with it what it costs.
            self._stop(turn)
            if self._turn is turn:
                self._turn = None

    async def interrupt(self) -> None:
        """Stop the running answer. What was already yielded stays part of the conversation."""
        if (t := self._turn) is None or t.interrupted:
            return
        self._turn = None
        self._stop(t)
        t.pieces.put_nowait(None)                       # wake the reader of this answer

    def _stop(self, t: _Turn) -> None:
        """Hanging up is the only way to stop Gemini. It is told at once; the next question gets a new line, opened right away."""
        if t.over:
            return
        t.interrupted = t.over = True
        t.job.cancel()
        self._later(self.wake())

    def _later(self, work: Awaitable[None]) -> None:
        if not self.healthy:
            work.close()
            return
        c = asyncio.ensure_future(work)
        self._chores.add(c)
        c.add_done_callback(self._chores.discard)

    async def _talk(self, turn: _Turn, said: _Said) -> None:
        """One question until its answer has ended, with a second try when that makes sense and nothing has been heard yet."""
        model, tries = self.model, 0
        try:
            while True:
                tries += 1
                try:
                    await self._exchange(turn, said, model)
                    if turn.heard or tries >= TRIES:    # an answer without a word is no answer: asked again, it nearly always has some
                        return
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                    if turn.whole:
                        return                          # what has come was carried out; the next picture goes on from there, or meets the trouble again
                    if turn.heard or tries > 1 or not _stale(e):
                        raise _line_problem(e, turn.heard) from None
                except GeminiError as e:
                    if turn.whole and e.reason in GOES_ON:
                        return
                    if turn.heard or not (model := await self._again(e, model, tries)):
                        raise
        except asyncio.CancelledError:
            raise
        except GeminiError as e:
            turn.error = self._safe(e)
            if e.reason == "blocked" and self._said:
                self._spoilt = True                     # it would be refused again with every question that follows: Mind has to begin anew
        except Exception as e:                          # whoever waits for pieces must always get an end
            turn.error = self._safe(problem("odd_answer", "unknown", repr(e)))
        finally:
            turn.over = True
            turn.pieces.put_nowait(None)

    async def _again(self, e: GeminiError, model: str, tries: int) -> str:
        """Is it worth asking once more? Then the name of the model that should answer."""
        reason = e.reason
        other = self.profile.instead if self.profile.instead != model else ""
        if e.free:
            self.free = True
        if reason in ("per_day", "paid_only", "model_gone"):
            self._no_use(model, (reason == "per_day" and e.resets_at) or time.time() + 3600)
            if other:
                self.model = other                      # each model has a count of its own; for now this one answers
                self._tell(model, other, reason)
                return other
        if reason == "per_minute" and tries <= TRIES and (wait := (e.resets_at or 0) - time.time()) <= SHORT_WAIT:
            await asyncio.sleep(max(0.2, wait))
            return model
        if tries >= TRIES:
            return ""
        if reason == "per_minute" and other:            # a free key has 5 a minute, and a long request of the person needs more
            self._tell(model, other, reason)
            return other
        if reason in ("busy", "internal") or e.passing:      # too many people ask the same model: the other one often has time
            if other:
                self._tell(model, other, reason)
            await asyncio.sleep(0.3)
            return other or model
        return model if reason == "odd_answer" else ""  # it tried to call a function, for instance: not billed, and rarely twice

    def _tell(self, old: str, new: str, why: str) -> None:
        if self.on_switch:
            self.on_switch(old, new, why)

    def _request(self, said: _Said, model: str) -> dict:
        """The whole conversation, oldest first. The beginning stays the same from call to call as long as possible: that is what the
        cache needs."""
        contents: list[dict] = []
        for s in (*self._said, said):
            parts: list[dict] = [{"inlineData": {"mimeType": "image/jpeg", "data": p}} for p in s.pictures]
            contents.append({"role": "user", "parts": [*parts, {"text": s.text}]})      # Google advises: the picture before the words
            if s is not said:
                contents.append({"role": "model", "parts": [{"text": s.answer}]})
        known = LEVELS.get(model, ("low",))
        level = self.profile.thinking if self.profile.thinking in known else known[0]
        return {
            "systemInstruction": {"parts": [{"text": self.system}]},
            "contents": contents,
            "generationConfig": {"thinkingConfig": {"thinkingLevel": level.upper()}, "maxOutputTokens": LONGEST.get(level, 32768),
                                 "mediaResolution": "MEDIA_RESOLUTION_HIGH"},
            "store": False,                             # otherwise a project that pays keeps every picture of the screen for 55 days
        }

    async def _exchange(self, turn: _Turn, said: _Said, model: str) -> None:
        self._note_request(model)
        # A title in Windows may hold half an emoji, which no UTF-8 can carry: better a question mark there than no question at all.
        body = json.dumps(self._request(said, model), ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")
        places, ended, hint, sum_up = Places(self.grid), "", "", {}
        async with self._connect().post(f"{self._base}/models/{model}:streamGenerateContent", params={"alt": "sse"}, data=io.BytesIO(body),
                                        headers={"Content-Type": "application/json"}, proxy=self._proxy, allow_redirects=False) as r:
            if r.status != 200:
                raise explain(r.status, await _body(r))
            try:
                async for e in events(r.content.iter_any()):
                    if not isinstance(e, dict):
                        continue
                    if "error" in e:
                        raise explain(int((e["error"] or {}).get("code") or 500) if isinstance(e["error"], dict) else 500, e)
                    sum_up = e.get("usageMetadata") or sum_up
                    if why := (e.get("promptFeedback") or {}).get("blockReason"):
                        no = problem("blocked", "refused", f"Google does not answer this: {why}")
                        no.passing = why == "OTHER"     # the filter without a name often lets the same question pass
                        raise no
                    first = (e.get("candidates") or [{}])[0]
                    for part in (first.get("content") or {}).get("parts") or []:
                        if (text := part.get("text")) and not part.get("thought"):
                            if not turn.heard:          # now it has been read: only from here on it is part of the conversation
                                turn.heard = True
                                self._said.append(said)
                            said.answer += text
                            turn.pieces.put_nowait(places.feed(text))
                            turn.whole = not places.open
                    ended, hint = first.get("finishReason") or ended, first.get("finishMessage") or hint
            finally:
                self._used_at = time.time()
                self._sum_up(sum_up, model)
                self._strayed = self._strayed or places.strays > 0
        if ended == "STOP":
            turn.pieces.put_nowait(places.finish())
        elif ended == "MAX_TOKENS":
            raise problem("cut", "overloaded" if turn.heard else "unknown", "the answer became too long")
        elif ended in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "LANGUAGE", "ESCALATION", "PUP_LIMITED_DISABLED"):
            raise problem("blocked", "refused", f"Google broke the answer off: {ended} {hint}")
        elif ended:                                     # MALFORMED_FUNCTION_CALL, UNEXPECTED_TOOL_CALL, MALFORMED_RESPONSE, OTHER
            raise problem("odd_answer", "overloaded" if turn.heard else "unknown", f"the answer ended with {ended} {hint}")
        else:                                           # its last line may be half a line: nobody may carry that out
            raise problem("broke_off", "network", "the answer broke off")

    def _make_room(self, coming: int) -> None:
        """Only the newest pictures go along. They are dropped several at a time, because every time costs the cache."""
        if sum(len(s.pictures) for s in self._said) + coming <= MOST:
            return
        shown = coming
        for s in reversed(self._said):
            if s.pictures and shown + len(s.pictures) > max(FEWEST, coming):
                s.pictures, s.text = [], _aged(s.text)
            shown += len(s.pictures)

    # ---- counting

    def _note_request(self, model: str) -> None:
        sent, until = _count(self._key, model)
        self.spent.calls += 1
        most = FREE_A_DAY.get(model) if self.free else None
        if most:
            u = self.usage
            u.limit, u.used, u.resets_at = "per_day", min(1.0, sent / most), int(until)
            u.warning = sent >= 0.8 * most
            if self.on_usage:
                self.on_usage(u)

    def _sum_up(self, m: dict, model: str) -> None:
        if not m:
            return
        read, cached = m.get("promptTokenCount") or 0, m.get("cachedContentTokenCount") or 0
        written = (m.get("candidatesTokenCount") or 0) + (m.get("thoughtsTokenCount") or 0)
        self.usage.tokens = read + written
        s, price = self.spent, PRICES.get(model, (0.0, 0.0, 0.0))
        s.read, s.cached, s.written = s.read + read - cached, s.cached + cached, s.written + written
        s.thoughts += m.get("thoughtsTokenCount") or 0
        since, more = CACHE_WRITES_COST
        more = more if time.time() >= since and read >= 4096 and model.startswith(("gemini-4", "gemini-helium")) else 1.0      # at most so much
        usd = ((read - cached) * price[0] * more + cached * price[1] + written * price[2]) / 1e6
        s.usd += usd
        if self.purse and not self.free:
            self.purse.add(usd)
            self.purse.show(self.usage)
            if self.on_usage:
                self.on_usage(self.usage)

    def _safe(self, e: GeminiError) -> GeminiError:
        return _without(self._key, e)


def _without(key: str, e: GeminiError) -> GeminiError:
    """Google does not repeat keys in its answers, as far as anybody knows. Make sure of it before one reaches a log."""
    if key and key in str(e):
        e.args = (str(e).replace(key, "(key)"),)
    return e


def _line_problem(e: BaseException, heard: bool = False) -> GeminiError:
    if isinstance(e, (aiohttp.ClientConnectorCertificateError, aiohttp.ClientConnectorSSLError)):
        return problem("certificate", "network", f"the certificate of Google was not accepted: {e!r}")
    return problem("broke_off" if heard else "line", "network", f"the connection to Google failed: {e!r}")


def _stale(e: BaseException) -> bool:
    """The line was an old one that the other end had closed: nobody has read the question."""
    return isinstance(e, (aiohttp.ServerDisconnectedError, ConnectionResetError, BrokenPipeError)) or \
        isinstance(e, aiohttp.ClientOSError) and not isinstance(e, aiohttp.ClientConnectorError)


def _aged(text: str) -> str:
    """An old message without what only made sense together with its picture."""
    text = re.sub(r"\nCONTROLS in front.*?(?=\n(?:Go on|REQUEST|SCREEN|RESULT)|\Z)", "", text, flags=re.S)
    return "(an older picture was here)\n" + text


async def _body(r: aiohttp.ClientResponse) -> object:
    data = b""
    while len(data) < 3_000_000 and (more := await r.content.readany()):       # read(n) gives what has come so far: 1 to 7 kB of the list of models
        data += more
    raw = data.decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except ValueError:
        return re.sub(r"<[^>]+>|\s+", " ", raw).strip()[:300] or (r.reason or "")


async def check_key(key: str, *, base: str = BASE, proxy: str | None = None) -> list[str]:
    """For the settings window: which of the models we know does this key offer? Free of charge. Raises BrainError when the key is no good.
    It does not show whether the project may use them: see GeminiBrain.is_free and the first real question."""
    names: list[str] = []
    page, key = "", tidy(key)
    if not key:
        raise problem("no_key", "", "no key has been entered")
    proxy = way_out(base) if proxy is None else proxy or None
    try:
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=trusted()), timeout=aiohttp.ClientTimeout(total=20),
                                         headers={"x-goog-api-key": key, "x-goog-api-client": CLIENT}) as http:
            while True:
                async with http.get(f"{base.rstrip('/')}/models", params={"pageSize": "1000"} | ({"pageToken": page} if page else {}), proxy=proxy,
                                    allow_redirects=False) as r:
                    body = await _body(r)
                    if r.status != 200 or not isinstance(body, dict):
                        raise _without(key, explain(r.status, body))
                names += [str(m.get("name", "")).removeprefix("models/") for m in body.get("models") or []
                          if "generateContent" in (m.get("supportedGenerationMethods") or ["generateContent"])]
                if not (page := body.get("nextPageToken") or ""):
                    return [m for m in LEVELS if m in names]
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
        raise _without(key, _line_problem(e)) from None


# ---------------------------------------------------------------- as the program uses it


_say: Callable[[Both], None] | None = None              # a sentence in the bar


class GeminiKey(GeminiBrain):
    """One conversation with the key and the purse of the person."""
    models: ClassVar[Mapping[str, str]] = {name: f"{p.model} {p.thinking}" for name, p in PROFILES.items()}
    is_free_key: ClassVar[bool | None] = None
    base: ClassVar[str] = BASE
    most_tokens = 100_000

    def __init__(self, system: str, model: str = "standard", *, on_usage: Callable[[Usage], None] | None = None):
        super().__init__(system, "", picture_size(system), model, free=self.is_free_key, on_usage=on_usage, on_switch=_switched, purse=WAY.purse, base=self.base)

    async def start(self) -> None:
        self._key = tidy(await asyncio.to_thread(keys.read, SECRET))
        await super().start()

    @classmethod
    def check(cls) -> list[Check]:
        """Costs nothing."""
        async def look() -> list[Check]:
            try:
                there = await check_key(keys.read(SECRET), base=cls.base)
            except GeminiError as e:
                t = refused(e)
                return [Check(False, *t.says, t.fix)]
            gone = [m for m in dict.fromkeys(p.model for p in PROFILES.values()) if m not in there]
            return [Check(True, "คีย์ Gemini ใช้ได้", "The Gemini key works")] + [Check(None, f"Google ไม่มี {_named(m)} แล้ว", f"Google does not offer {_named(m)}") for m in gone]

        with ThreadPoolExecutor(1) as aside:            # whoever asks may be running an event loop already
            return aside.submit(lambda: asyncio.run(look())).result()

    @classmethod
    async def watch(cls, report: Callable[[BrainError], None], say: Callable[[Both], None]) -> None:
        global _say
        _say = say


class FreeGeminiKey(GeminiKey):
    is_free_key = True


class PaidGeminiKey(GeminiKey):
    is_free_key = False


def _named(model: str) -> str:
    return model.replace("-", " ").title()


def _switched(old: str, new: str, why: str) -> None:
    """The quality changes: they should know."""
    if _say:
        words = SWITCHED if why in ("busy", "internal", "per_minute", "blocked") else SWITCHED_FOR_LONGER
        _say((words[0].format(_named(old), _named(new)), words[1].format(_named(old), _named(new))))


class Gemini(Way):
    id, name, maker, takes = "gemini", ("คีย์ของ Google Gemini", "Google Gemini key"), "Google", "key"
    paid = True
    page = "https://aistudio.google.com/apikey"
    costs = ("คีย์แบบจ่ายเงินราว 1 ถึง 3 บาทต่องาน จ่ายตรงกับ Google คีย์ฟรีมีไว้ลองใช้: โหมดประหยัดได้ราว 125 ถึง 250 งานต่อวัน โหมดมาตรฐาน 5 ถึง 10 งาน และบางช่วงช้า",
             "With a paid key about 2 to 10 US cents a request, paid to Google. A free key is for trying it out: about 125 to 250 requests a day in the light mode, "
             "5 to 10 in the standard mode, and slow at times")
    privacy = ("คีย์แบบจ่ายเงิน: ภาพหน้าจอส่งตรงถึง Google ไม่นำไปพัฒนาบริการ แต่เก็บไว้ 55 วันเพื่อตรวจการใช้งานผิดกฎ " + FREE[0],
               "Paid key: pictures of the screen go straight to Google. They are not used to improve its products, but kept for 55 days to look for abuse. " + FREE[1])

    def brain(self, about: Mapping[str, Any]) -> type[Brain]:
        return {True: FreeGeminiKey, False: PaidGeminiKey}.get(about.get("free"), GeminiKey)       # type: ignore[arg-type]

    def connected(self, about: Mapping[str, Any]) -> bool:
        return bool(keys.read(SECRET))

    def consent(self, about: Mapping[str, Any], mode: str) -> Consent | None:
        """As long as nobody knows what kind of key it is, it counts as a free one."""
        return None if about.get("free") is False else Consent("gemini-free", FREE)

    async def connect(self, given: Mapping[str, str], tell: Tell) -> Taken:
        key, trouble = tidy(given.get("key", "")), None
        if wrong := of_another(key, "Google Gemini"):
            return wrong
        tell(Step(ASKING))
        try:
            await check_key(key, base=GeminiKey.base)
        except GeminiError as e:
            return refused(e)
        b = GeminiBrain("Answer with one word.", key, (1456, 819), "light", base=GeminiKey.base, purse=self.purse)
        try:
            await b.start()
            free = await b.is_free()
            async for _ in b.ask("Is this key good?"):
                pass
        except GeminiError as e:
            if e.code not in ("limit", "overloaded"):   # else the key is good all the same: they need not paste it again
                return refused(e)
            free, trouble = b.free, e
        finally:
            await b.close()
        saved = await asyncio.to_thread(keys.keep, SECRET, key)
        about = {"free": free is not False}
        return refused(trouble, kept=True, **about) if trouble else Taken(True, GOOD if saved else NOT_SAVED, about=about)

    async def disconnect(self, about: Mapping[str, Any]) -> Taken:
        await asyncio.to_thread(keys.forget, SECRET)
        return Taken(False, GONE)


WAY = Gemini()
