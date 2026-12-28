"""How one talks to OpenAI through its Responses API, and to every other service that speaks OpenAI's older protocol, Chat Completions
(OpenRouter, Groq, Mistral, xAI, vLLM and the like). openai_key.py and other.py make a way to an AI of it.

A session is nothing but a list of messages here. The service is told to keep nothing, so every question carries the whole
conversation again, with the pictures that still matter. That is less than it sounds: a picture is about 0.1 MB, and what
the service has read before it takes from its cache, for a twentieth of the price.

An answer is stopped by closing its connection. OpenAI names no other way for it, and has none on a WebSocket.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import re
import time
import uuid
from contextlib import aclosing, suppress
from dataclasses import dataclass, field, replace
from email.utils import parsedate_to_datetime
from typing import Any, AsyncGenerator, AsyncIterator, Awaitable, Callable, Mapping, Sequence
from urllib.parse import urlsplit

import aiohttp

try:
    from compression import zstd                # Python 3.14
except ImportError:
    try:
        from backports import zstd              # type: ignore[no-redef]
    except ImportError:
        zstd = None                             # type: ignore[assignment]

from ... import host
from ..brain import BrainError, Usage
from ..texts import TEXTS
from .net import at_home, tidy, trusted, way_out
from .purse import Purse

NEEDED = {"model", "messages", "input", "stream", "store", "provider"}      # never left out: the last two keep the pictures private
MANY = re.compile(r"(?:at most|up to|maximum|limit)(?: of)?\D{0,12}(\d+)\D{0,12}image|image.{0,60}(?:at most|up to|maximum|limit)\D{0,20}(\d+)", re.I)
AFFORD = re.compile(r"can only afford (\d+)")                              # OpenRouter sets aside what the longest possible answer would cost
SECRET = re.compile(r"\b(?:sk|gsk|xai)[-_][\w*-]{6,}")                     # a key, or what a service shows of it
HALVES = re.compile("[\ud800-\udfff]")                                    # an emoji is two codes in JSON; one of them alone breaks every pipe
LONGEST_ANSWER = 6000           # tokens, thinking included; ordinary answers have 60 to 200, this only ends one that runs wild
ROOM_TO_THINK = 25_000          # the same for a model that thinks more than a little: OpenAI advises to leave at least so much
IDLE = 50                       # seconds; a connection unused for longer is not trusted any more (a new one takes 0.05 s)
SILENCE = 60                    # seconds without a single byte in the middle of an answer: the line is dead, and nobody will ever tell us
CONNECT = 6                     # seconds until a computer takes our connection. One at home that is off never does, and a Mac would wait for more than a minute
LIST, LIST_AT_HOME = 15, 45     # seconds for the list of models. While a Mac asks whether we may go into the local network it holds names back, for up to 35
SHORT_WAIT = 3.0                # seconds that the person can wait for a service that says "in a moment"
A_YEAR = 366 * 86400            # seconds: whoever asks us to wait for longer has made a mistake
LONGEST = 10_000_000            # bytes of a list of models or a complaint: a camera at a mistyped address goes on for ever
MOST_MODELS = 500               # among more nobody finds one, and the page would take seconds to show them
GRACE = 0.25                    # seconds for the last bytes, when the reader has gone after a whole line: they say what the answer has cost
STALE = {"prewarm": 1500, "ask": 240}   # seconds: OpenAI forgets the instructions after 30 minutes, Ollama puts the model away after 5
PICTURE = 1436                  # tokens of a picture of 1456x819: 46 x 26 patches of 32 px, times 1.2
WARM_UP = "This is a connection check, not a request. Reply with exactly: done"
GONE = "(The picture that came with this message is no longer shown.)"


# What the person reads, in Thai and in English: what is wrong, and what to do about it. {0}: the service, {1}: the model, {2}: its address.
# What is not here (line, size) has its words in the program: they are the same for every AI.
BILLING = "platform.openai.com/settings/organization/billing"
WORDS: dict[str, tuple[tuple[str, str], tuple[str, str] | None]] = {
    "no_key": (("ยังไม่ได้ใส่ API key ของ {0}", "There is no API key for {0} yet"), ("ใส่คีย์ในการตั้งค่า", "Enter it in Settings")),
    "key": (("{0} ไม่รับคีย์นี้", "{0} does not accept this key"), ("คัดลอกคีย์มาใส่ใหม่ในการตั้งค่า", "Copy it again and enter it in Settings")),
    "credit": (("เครดิต {0} หมดแล้ว", "Your {0} credit is used up"), ("เติมเงินกับ {0} แล้วใช้ต่อได้เลย", "Add credit at {0} and go on")),
    "budget": (("ถึงวงเงินที่ตั้งไว้ใน {0} แล้ว", "You have reached the spending limit set at {0}"),
               ("เพิ่มวงเงินที่ {0} หรือรอรอบใหม่", "Raise the limit at {0}, or wait until it starts anew")),
    "own_budget": (TEXTS["budget"], TEXTS["budget_sub"]),
    "rate": (("ถามถี่เกินไป รอสักครู่แล้วลองใหม่", "Too many requests at once. Try again in a moment"), None),
    "server": (("{0} ขัดข้องชั่วคราว ลองใหม่อีกครั้ง", "{0} has a problem right now. Try again"), None),
    "model": (("{0} ไม่มีรุ่น {1} หรือคีย์นี้ใช้รุ่นนี้ไม่ได้", "{0} has no model {1}, or this key may not use it"),
              ("เลือกรุ่นอื่นในการตั้งค่า", "Choose another model in Settings")),
    "pictures": (("รุ่น {1} ดูภาพไม่ได้", "{1} cannot see pictures"), ("เลือกรุ่นอื่นในการตั้งค่า", "Choose another model in Settings")),
    "privacy": (("ผู้ให้บริการรุ่น {1} ทุกรายเก็บข้อมูลที่ส่งไปใช้ต่อ", "Everyone who offers {1} keeps what is sent to them"),
                ("เลือกรุ่นอื่น (รุ่นฟรีมักเป็นแบบนี้)", "Choose another model (free ones are often like this)")),
    "policy": (("{0} ไม่ยอมช่วยเรื่องนี้", "{0} will not help with this"), None),
    "region": (("{0} ยังไม่เปิดให้ใช้ในประเทศนี้", "{0} is not available in this country"), None),
    "verify": (("{0} ขอให้ยืนยันตัวตนก่อนใช้รุ่นนี้", "{0} wants you to verify your identity before using this model"),
               ("ยืนยันตัวตนที่ {0} หรือเลือกรุ่นอื่น", "Do that at {0}, or choose another model")),
    "certificate": (("การเชื่อมต่อกับ {0} ไม่ปลอดภัย", "The connection to {0} is not trusted"),
                    ("มักเกิดจากโปรแกรมป้องกันไวรัส เครือข่ายบริษัท หรือวันที่ในเครื่องไม่ถูกต้อง",
                     "Often the cause is a virus scanner, a company network or a wrong date on this computer")),
    "not_running": (("ไม่พบ {0} ที่ {2}", "{0} does not answer at {2}"), ("เปิดโปรแกรมนั้นก่อน แล้วลองใหม่", "Start it first, then try again")),
    "lan": (TEXTS["lan_refused"], TEXTS["lan_refused_sub"]),
    "name": (("ไม่พบเครื่องในเครือข่ายของคุณที่ชื่อตรงกับ {2}", "No computer in your network has the name in {2}"), TEXTS["lan_name_sub"]),
    "address": (("ที่อยู่ของ {0} ใช้ไม่ได้", "The address of {0} does not work"), ("ตรวจดูว่าลงท้ายด้วย /v1 หรือไม่", "Does it end in /v1?")),
    "request": (("{0} ไม่รับคำขอนี้", "{0} did not accept the request"), None),
}
# Asking once more, or the spare session, would end the same way.
HOPELESS = {"no_key", "key", "credit", "budget", "own_budget", "model", "pictures", "privacy", "policy", "region", "verify", "certificate", "not_running",
            "lan", "name", "address"}


class ServiceError(BrainError):
    """A BrainError that also knows what to tell the person.

    about: no_key | key | verify | credit | budget | own_budget | rate | model | privacy | pictures | policy | region | size | server | line | certificate |
           not_running | lan (the system keeps us out of the local network) | name (nobody there is called so) | address | request
    wait: after so many seconds the same question may work; None: asking again is of no use
    """

    def __init__(self, code: str, message: str = "", about: str = "request", *, resets_at: int | None = None,
                 wait: float | None = None, param: str = ""):
        super().__init__(code, message, resets_at)
        self.about, self.wait, self.param = about, wait, param
        self.final = about in HOPELESS

    def worded(self, service: Service, model: str = "", words: Mapping[str, tuple[Any, Any]] = WORDS) -> ServiceError:
        """With the words for the person."""
        says, fix = words.get(self.about, (None, None))
        if self.about == "credit" and service.name == "OpenAI":
            fix = f"เติมเงินที่ {BILLING}", f"Add credit at {BILLING}"
        about = service.name or service.place, model or "?", service.place
        self.says = (says[0].format(*about), says[1].format(*about)) if says else None
        self.fix = (fix[0].format(*about), fix[1].format(*about)) if fix else None
        return self


@dataclass
class Spent(Usage):
    """What a session has used so far."""
    read: int = 0                       # tokens the model has read, those from the cache too
    cached: int = 0                     # how many of them came from the cache
    stored: int = 0                     # how many of them were put into the cache, for a little more than the normal price
    wrote: int = 0                      # tokens the model has written, its thinking too
    dollars: float | None = None        # None: nobody has told us the price of this model
    last: float | None = None           # dollars for the last answer
    guessed: bool = False               # an answer was broken off, and then the service does not say what it has cost



# ---------------------------------------------------------------- services


@dataclass(frozen=True)
class Service:
    name: str                           # as the person knows it
    base: str                           # its address, up to and with /v1
    speaks: str = "chat"                # responses | chat
    needs_key: bool = True
    check: str = "/models"              # costs nothing, and answers only when the key is right
    warm: str = "knock"                 # before the first question. prewarm: fill the cache; knock: only connect; ask: load the model
    door: str = "/robots.txt"           # something small that everybody may fetch, for no other purpose than to open a line
    packs: bool = False                 # does it take questions packed with zstd? With pictures that halves them
    detail: str = ""                    # how closely to look at pictures, where the service knows that word
    effort: str = "none"                # how much to think when nobody says: as little as the model allows
    effort_in: str = "reasoning_effort"     # the field for that
    session_in: str = ""                # the field for a name of the conversation, where that helps the cache
    extra: Mapping[str, Any] = field(default_factory=dict)      # wishes: they are dropped when the model does not know them
    most: int = 4                       # pictures in one question. When there would be more ...
    keep: int = 1                       # ... only so many of the earlier ones stay
    patience: float = 20.0              # seconds until the service at least says that it has heard us
    second_ask: float = 4.0             # for Mind: seconds of silence before the spare session is asked too. give_up is at least as long

    @property
    def place(self) -> str:
        """Its address for the person and for the log: without the password that some have in it."""
        return re.sub(r"//[^/]*@", "//", self.base)


# image.context_compression is said to depend on the model and the line when it is not given. Every place has to be exact, so: never.
OPENAI = Service("OpenAI", "https://api.openai.com/v1", "responses", warm="prewarm", door="/", packs=True, detail="original", effort="low",
                 extra={"image": {"context_compression": "disabled"}})

# A model on this computer has to be loaded first, takes long to look at a picture, and two questions at once make both slower: never two.
HOME = Service("", "", needs_key=False, warm="ask", extra={"temperature": 0.1, "chat_template_kwargs": {"enable_thinking": False}},
               most=1, keep=0, patience=300, second_ask=300)

KNOWN = {
    "api.openai.com": OPENAI,
    # Pictures of somebody's screen: only to those who do not collect them, and to the quickest of these. Not to Azure: it makes the
    # picture smaller, and then every place is wrong (found by github.com/TianyuCodings/NanoSkydive, nano.py).
    "openrouter.ai": Service("OpenRouter", "https://openrouter.ai/api/v1", check="/key", effort_in="reasoning", session_in="session_id",
                             extra={"provider": {"data_collection": "deny", "sort": "latency", "ignore": ["azure"]}}),
    "api.groq.com": Service("Groq", "https://api.groq.com/openai/v1", extra={"reasoning_format": "hidden", "temperature": 0.1}, most=3, keep=1),
    "api.mistral.ai": Service("Mistral", "https://api.mistral.ai/v1", session_in="prompt_cache_key", extra={"temperature": 0.1}),
    "api.x.ai": Service("xAI", "https://api.x.ai/v1", session_in="prompt_cache_key"),
    "api.grok.com": Service("xAI", "https://api.grok.com/v1", session_in="prompt_cache_key"),
}
PORTS = {11434: "Ollama", 1234: "LM Studio", 8000: "vLLM", 8080: "llama.cpp", 9931: "llama.cpp"}


def service_for(address: str) -> Service:
    """What the person has typed or pasted -> a service. Knows the peculiarities of the common ones."""
    a = address.strip().strip("\"'")
    try:
        if "://" not in a:
            a = ("http://" if at_home(urlsplit("//" + a).hostname or "") else "https://") + a
        a = re.sub(r"/(chat/completions|completions|responses|models)$", "", a.rstrip("/"))
        u = urlsplit(a)
        host, port = u.hostname or "", u.port
    except ValueError:
        host, port, u = "", None, urlsplit("")
    if not host or u.scheme not in ("http", "https"):
        raise ServiceError("unknown", f"this is no address: {address.strip()[:80]}", "address")
    if host in KNOWN:
        return KNOWN[host]
    base = a if u.path.strip("/") else a + "/v1"
    if at_home(host):
        return replace(HOME, name=PORTS.get(port or 0, host), base=base)
    if u.scheme == "http":
        raise ServiceError("unknown", "the key and the pictures would travel unprotected: the address has to begin with https", "address")
    if host.endswith(".api.openai.com"):        # eu.api.openai.com and the like: everything stays in that region
        return replace(OPENAI, base=base)
    return Service(host, base, extra={"temperature": 0.1})


@dataclass(frozen=True)
class Profile:
    model: str
    effort: str
    tier: str = "default"               # fast: answers sooner, for twice the price. default: the normal price, whatever the project is set to
    second_ask: float = 4.0             # as in Service: who thinks longer must not be taken for silent


# See openai-api.md for the reasons; to be confirmed with measure.py and a real key. The other candidate for "standard" costs the same:
# Profile("gpt-6.2-sol", "low"). GPT-6 Luna costs a tenth, but it does not find small buttons.
PROFILES = {
    "standard": Profile("gpt-6.1-terra", "none", "fast"),
    "careful": Profile("gpt-6.2-sol", "medium", second_ask=10.0),
    "light": Profile("gpt-6.1-terra", "none", second_ask=8.0),      # one answer in ten begins only after 4 to 6 s: asking twice then would cost what it saves
}

# Dollars per million tokens: read, read from the cache, put into the cache, written. For up to 272,000 tokens in one question.
# https://developers.openai.com/api/docs/pricing, 26 December 2026.
PRICES = {
    "gpt-6.3-astra": (8.0, 0.40, 10.0, 40.0),
    "gpt-6.2-astra": (8.0, 0.40, 10.0, 40.0),
    "gpt-6.2-sol": (2.0, 0.10, 2.5, 10.0),
    "gpt-6.1-sol": (2.0, 0.10, 2.5, 10.0),
    "gpt-6.1-terra": (1.0, 0.05, 1.25, 5.0),
    "gpt-6-sol": (2.0, 0.20, 2.5, 10.0),
    "gpt-6-luna": (0.10, 0.01, 0.125, 0.50),
    "gpt-5.6-luna": (0.20, 0.02, 0.25, 1.20),
    "gpt-5.4-mini": (0.75, 0.075, 0.75, 4.50),
}
REGIONAL = 1.1                  # eu.api.openai.com and the like
# The same for services that say nothing of money in their answers: (service, how the name of the model begins). 27 December 2026,
# https://console.groq.com/docs/models and https://docs.mistral.ai/inference/pricing. xAI and OpenRouter name the price of every answer.
ELSEWHERE = {
    ("Groq", "qwen/qwen3.8-27b"): (0.80, 0.40, 0.80, 4.0),
    ("Mistral", "mistral-large"): (0.70, 0.07, 0.70, 2.10),
    ("Mistral", "mistral-small"): (0.15, 0.15, 0.15, 0.60),
    ("Mistral", "mistral-5-flash"): (0.21, 0.025, 0.21, 0.60), ("Mistral", "mistral-5-0-flash"): (0.21, 0.025, 0.21, 0.60),
    ("Mistral", "mistral-5-nano"): (0.105, 0.0125, 0.105, 0.30), ("Mistral", "mistral-5-0-nano"): (0.105, 0.0125, 0.105, 0.30),
    ("Mistral", "ministral"): (0.20, 0.20, 0.20, 0.20),
}
UNKNOWN = (2.0, 2.0, 2.0, 10.0)     # when nobody names a price and there is a budget to be kept: what a large model costs, rather too much than too little
TIERS = {"": 1.0, "default": 1.0, "fast": 2.0, "priority": 2.0, "ultrafast": 3.0}    # ultrafast: 6 from 1 March 2027


def price(model: str, read: int, cached: int, stored: int, wrote: int, tier: str = "") -> float | None:
    """Dollars for one answer, or None when we do not know what this model costs."""
    p = PRICES.get(model)
    return None if p is None or tier not in TIERS else TIERS[tier] * _sum(p, read, cached, stored, wrote)


def _sum(p: tuple[float, ...], read: int, cached: int, stored: int, wrote: int) -> float:
    return ((read - cached - stored) * p[0] + cached * p[1] + stored * p[2] + wrote * p[3]) / 1e6


def named_price(u: Mapping[str, Any]) -> float | None:
    """What an answer has cost, when the service says so. NaN is none: with it no sum is ever more than a budget, and no page can read it."""
    cost = u.get("cost")
    if isinstance(ticks := u.get("cost_in_usd_ticks"), (int, float)):           # xAI
        cost = min(ticks, 1e300) / 1e10
    if isinstance(cost, dict):                                                  # Perplexity
        cost = cost.get("total_cost")
    if not isinstance(cost, (int, float)) or not 0 <= cost < math.inf:
        return None
    if u.get("is_byok") and isinstance(more := u.get("cost_details"), dict) and isinstance(theirs := more.get("upstream_inference_cost"), (int, float)):
        cost += theirs if 0 <= theirs < math.inf else 0                         # OpenRouter with a key of another company: that one sends a bill too
    return cost


def roughly(text: str) -> int:
    """About how many tokens a text has. Thai letters weigh more than Latin ones."""
    plain = sum(c < "\x80" for c in text)
    return round(plain / 3 + (len(text) - plain) / 2)


# ---------------------------------------------------------------- what went wrong


def _read_error(body: str) -> tuple[str, str, str]:
    """(code and type, the field it is about, message) from the many shapes in which services complain."""
    try:
        d = json.loads(body)
    except (ValueError, RecursionError):
        return "", "", re.sub(r"<[^<>]*>|\s+", " ", body).strip()[:300]         # the page of some server in between. [^>]: minutes for a megabyte of "<"
    if isinstance(d, list) and d and isinstance(d[0], dict):                    # Google
        d = d[0]
    if not isinstance(d, dict):
        return "", "", str(d)[:300]
    e = d.get("error", d)
    if isinstance(e, str):                                                      # xAI, Ollama, LM Studio
        return str(d.get("code") or ""), "", e[:600]
    if isinstance(e, dict):
        if isinstance(det := e.get("detail"), list):                            # FastAPI, Mistral: one entry for each wrong field
            text = "; ".join(f"{'.'.join(map(str, x.get('loc', [])))}: {x.get('msg', '')}" for x in det if isinstance(x, dict))
            return "", text, text[:600]
        more = meta if isinstance(meta := e.get("metadata"), dict) else {}      # OpenRouter
        kind = " ".join(str(x)[:100] for x in (e.get("code"), e.get("type"), more.get("error_type"), more.get("provider_code"), more.get("limit_source")) if x)
        text, param = e.get("message") or e.get("msg") or det or e.get("title") or "", str(e.get("param") or "")         # title: Paxa Labs, and RFC 9457
        text = text if isinstance(text, str) else json.dumps(text)
        if raw := more.get("raw"):                                              # what the company behind it has said: there stands the reason
            inner = _read_error((raw if isinstance(raw, str) else json.dumps(raw))[:10_000])        # there may be one in this one too, and so on
            kind, param, text = f"{kind} {inner[0]}".strip(), param or inner[1], f"{text}: {inner[2]}"
        return kind, param, text[:600]
    return "", "", body[:300]


def _pause(headers: Mapping[str, str]) -> float | None:
    """How long the service asks us to wait, in seconds."""
    if headers.get("x-should-retry") == "false":
        return None
    wait, after = None, headers.get("retry-after", "")
    with suppress(ValueError, TypeError, OverflowError):
        wait = max(0.0, parsedate_to_datetime(after).timestamp() - time.time())
    with suppress(ValueError):
        wait = float(headers["retry-after-ms"]) / 1000 if "retry-after-ms" in headers else float(after)
    return wait if wait is not None and 0 <= wait < A_YEAR else None            # "nan" and "inf" are numbers too


def explain(status: int, body: str, headers: Mapping[str, str] = {}, key: str = "") -> ServiceError:
    """The complaint of a service -> what we tell the person. The order matters: the same status stands for different things."""
    if len(key) > 7:
        body = body.replace(key, "<key>")       # some repeat it, and what we return is written into the log
    kind, param, text = _read_error(SECRET.sub("<key>", body))
    low = f"{kind} {text}".lower()
    wait = _pause(headers)
    say = f"{status or ''} {kind}: {text}".strip(" :")

    def found(*patterns: str) -> bool:
        return re.search("|".join(patterns), low) is not None

    if found(r"policy_violation|content_policy|_policy\b|usage polic|moderation|flagged|safety system|request blocked|\brefusal\b"):
        return ServiceError("refused", say, "policy", param=param)
    if status == 413 or found(r"context.length|context window|maximum context|too many tokens|prompt is too long|request too large"):
        return ServiceError("too_long", say, "size", param=param)
    if headers.get("x-ratelimit-limit-req-minute") == "0" or found(r"no_api_budget|api.budget.exhausted"):      # Mistral, as long as nobody has paid
        return ServiceError("limit", say, "credit")
    # Only too much at the same moment (OpenRouter), or too fast: there OpenAI and Groq speak of billing too, where more speed can be bought.
    many = found(r"in_flight") or found(r"rate.?limit.?(reached|exceeded)|\brate_limited\b|slow_down") and not found(r"insufficient.quota")
    if not many and found(r"spend_limit|usage_limit|spending limit|key_limit|_budget|budget exhausted|limit exceeded for (this|your) key|\bkey limit exceeded"):
        return ServiceError("limit", say, "budget", resets_at=int(time.time() + wait) if wait else None)
    if not many and (status == 402 or found(r"credit.?balance|insufficient.(quota|credit|balance|funds)|(out of|available|more|add|any) credits|billing")):
        return ServiceError("limit", say, "credit")
    if many or status == 429 or found(r"rate.?limit|slow_down|too many requests"):
        # The person hears "very busy, try again in a moment", and that is what it is: for them there is no quota that has run out.
        return ServiceError("overloaded", say, "rate", resets_at=int(time.time() + (wait or 30)),
                            wait=wait if wait is not None else None if headers.get("x-should-retry") == "false" else 1.0)
    if found(r"must be verified|verify organization"):
        return ServiceError("unknown", say, "verify", param=param)
    if found(r"unsupported_country|country, region"):
        return ServiceError("unknown", say, "region")
    if body.lstrip()[:1] == "<" and status in (401, 403, 407, 451, 511):        # not the service: a firewall, a proxy, a hotel's sign-in page
        return ServiceError("network", say, "line")
    if found(r"data policy|settings/privacy"):          # OpenRouter: all who offer this model collect what they are sent, as with many free ones
        return ServiceError("unknown", say, "privacy", param=param)
    if found(r"(image|vision|multimodal|modalit).{0,80}(not support|unsupported|not enabled|not allowed|only support)",
             r"(not support|unsupported|no endpoints).{0,80}(image|vision|multimodal)",
             r"not a multimodal model|at most 0 image|content must be a string"):
        return ServiceError("unknown", say, "pictures", param=param)
    # Everybody has words of their own for a model that they do not have, or not for this key; some say it with 401 or 503, some in Chinese. But
    # "… with this model is not supported" is about one of our wishes, and _less helps.
    if re.match(r"(body\.)?model(?![\w.])", param) or found(
            r"(invalid|unknown|unsupported|no such|not a valid).model|model_not_|supported( \w+)? model names|not allowed to access model",
            r"(?<!/)model.{0,80}(not exist|not (be )?found|is not available|decommissioned|deprecated|no longer (available|accessible|supported))",
            r"(?<!this )model( \S+)? is not supported|no endpoints found|no available channel for model|no models loaded|模型.{0,60}(不存在|无可用)"):
        return ServiceError("unknown", say, "model", param=param)
    if status == 401 or found(r"invalid.api.key|incorrect api key|no api key|api key not valid|missing scopes|insufficient permission|authentication"):
        return ServiceError("bad_key", say, "key")
    if status in (403, 404) and body.lstrip()[:1] != "<" and found(r"(?<![/\w])model\b"):       # forbidden or not there, and not the address "/models"
        return ServiceError("unknown", say, "model", param=param)
    if status >= 500 or status == 408 or found(r"overloaded|server_error|unavailable|at capacity|timed? ?out|disconnected"):
        return ServiceError("overloaded", say, "server", wait=wait if wait is not None else None if headers.get("x-should-retry") == "false" else 0.4)
    if status == 403:
        return ServiceError("bad_key", say, "key")
    if status == 404 or 300 <= status < 400:
        return ServiceError("unknown", say, "address")
    return ServiceError("unknown", say, "request", param=param)


# ---------------------------------------------------------------- the stream


async def whole(resp: aiohttp.ClientResponse, most: int = LONGEST) -> str:
    """All of an answer. Raises ServiceError when it does not end."""
    body = b""
    async for piece in resp.content.iter_any():
        body += piece
        if len(body) > most:
            raise ServiceError("unknown", "it does not stop talking", "address")
    return body.decode("utf-8", "replace")


async def _events(resp: aiohttp.ClientResponse) -> AsyncGenerator[dict, None]:
    """The events of an answer, as they come. The network tears them apart anywhere, even in the middle of a Thai letter."""
    if "json" in resp.content_type:             # no stream: everything comes at once, at the end
        d = await resp.json()
        for item in d.get("output") or []:
            if item.get("type") == "message":
                yield {"type": "response.output_item.added", "item": item}
                for c in item.get("content") or []:
                    yield {"type": "response.refusal.delta", "delta": c["refusal"]} if c.get("refusal") else {"type": "response.output_text.delta", "delta": c.get("text")}
        yield {"type": f"response.{d.get('status')}", "response": d} if d.get("object") == "response" else d
        return
    rest, data = b"", []
    async for chunk in resp.content.iter_any():
        *lines, rest = (rest + chunk).split(b"\n")
        for line in lines:
            line = line.rstrip(b"\r")
            if line.startswith(b"data:"):
                data.append(line[5:].strip())
            elif not line and data:             # a line that begins with a colon is only a sign of life
                text, data = b"\n".join(data), []
                if text == b"[DONE]":
                    return
                with suppress(ValueError):
                    if isinstance(event := json.loads(text), dict):
                        yield event


class Tidy:
    """Smaller models show their thinking between <think> tags, or put the answer in a code block. Neither is meant for us."""

    def __init__(self) -> None:
        self._held, self._thinks, self._thought = "", False, False
        self._fresh = True                      # at the beginning of a line

    def feed(self, piece: str) -> str:
        self._held += piece
        out = ""
        while self._held:
            if self._thinks:
                _, tag, after = self._held.partition("</think>")
                if not tag:
                    self._held = self._held[-7:]                        # the end of it may come in two pieces
                    break
                self._held, self._thinks, self._thought = after, False, True
                continue
            if self._thought:                                           # the empty lines between the thinking and the answer
                self._held = self._held.lstrip("\n")
                self._thought = not self._held
                continue
            if self._fresh:
                start = self._held.lstrip(" \t")
                if start.startswith("<think>"):
                    self._held, self._thinks = start[7:], True
                    continue
                if start.startswith("```"):
                    _, end, after = self._held.partition("\n")
                    if not end:
                        break
                    self._held = after
                    continue
                if not start or "<think>".startswith(start) or "```".startswith(start):
                    break                                               # it could still become one of them
            line, end, self._held = self._held.partition("\n")
            out += line + end
            self._fresh = bool(end)
        return out

    def rest(self) -> str:
        """What is left when the answer is complete."""
        left, self._held = self._held, ""
        return "" if self._thinks or left.lstrip().startswith("```") else left


def _whole_letters(text: str) -> tuple[str, str]:
    """(what can be handed on, half an emoji that has to wait for its other half)"""
    half = text[-1:] if "\ud800" <= text[-1:] <= "\udbff" else ""
    text = text[:-1] if half else text
    return (text.encode("utf-16", "surrogatepass").decode("utf-16", "replace") if HALVES.search(text) else text), half


# ---------------------------------------------------------------- the session


@dataclass
class _Message:
    role: str                                   # user | assistant
    text: str
    pictures: list[str] = field(default_factory=list)       # as data addresses
    phase: str = ""                             # OpenAI's own mark on an answer; it wants it back unchanged


@dataclass
class _Turn:
    question: _Message
    pieces: asyncio.Queue = field(default_factory=asyncio.Queue)        # str, or None at the end
    job: asyncio.Task | None = None
    said: str = ""                              # what has been handed on
    begun: bool = False                         # something has come
    ended: bool = False                         # everything has come, and it is good
    over: bool = False                          # nobody reads it any more
    interrupted: bool = False
    error: BrainError | None = None

    def __post_init__(self) -> None:
        self.again()

    def again(self) -> None:
        """Before every try: nothing of one that has failed may get into the next."""
        self.tidy, self.half = Tidy(), ""
        self.phase = self.refusal = ""
        self.heard = self.paid = False          # the service has taken the question; what it has cost is counted
        self.used: dict | None = None           # tokens, as the service has counted them; some send them again and again
        self.tier = ""                          # at which speed, and price, it was really answered
        self.why = ""                           # why the model has stopped writing: stop | length | content_filter | ...

    def take(self, text: str) -> str:
        """What the model has written -> what can be handed on. Empty lines before the first word are nothing: an answer of nothing else
        counts as none, so that the question is put again."""
        text, self.half = _whole_letters(self.half + text)
        text = self.tidy.feed(text)
        return text if self.begun else text.lstrip()


@dataclass
class _Learned:
    """What a model does not take. Found out by asking, and remembered, so that only the very first question is slower."""
    without: set[str] = field(default_factory=set)          # fields
    efforts: set[str] = field(default_factory=set)          # amounts of thinking
    most: int = 99                                          # pictures in one question
    longest: int = 1_000_000                                # tokens of one answer, because the credit is not enough for more
    rate: float | None = None                               # what it really costs, as a part of UNKNOWN; None: nobody has said


_learned: dict[tuple[str, str], _Learned] = {}
_read_at: dict[tuple, float] = {}       # when a model has last read these instructions, for whichever session: the cache is the same for all


def _with_key(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"} if key else {}


def _line_error(e: BaseException, service: Service) -> ServiceError:
    """No connection, or it broke, or it is silent."""
    say = f"{type(e).__name__}: {e}"[:300]
    if isinstance(e, aiohttp.ClientConnectorCertificateError | aiohttp.ClientConnectorSSLError):
        return ServiceError("network", say, "certificate")
    if isinstance(e, aiohttp.InvalidURL):
        return ServiceError("unknown", say, "address")
    if at_home(urlsplit(service.base).hostname or "") and isinstance(e, aiohttp.ClientConnectorError | aiohttp.ConnectionTimeoutError):
        # In the text: a name with several addresses has several errors. wait: the first try after an update is refused although it is allowed.
        if f"[Errno {host.LAN_REFUSED}]" in str(getattr(e, "os_error", "")):
            return ServiceError("network", f"the system does not let us reach {service.place}", "lan", wait=1.0)
        if isinstance(e, aiohttp.ClientConnectorDNSError):
            return ServiceError("network", f"nobody has the name in {service.place}", "name")
        return ServiceError("network", f"{service.name} does not answer at {service.place}", "not_running")
    if isinstance(e, asyncio.TimeoutError):
        return ServiceError("network", f"no sign of life from {service.name}", "line")
    # A connection that the other side had closed long ago shows that only when it is used again. A new one will do.
    broke = isinstance(e, aiohttp.ServerDisconnectedError | aiohttp.ClientOSError | aiohttp.ClientPayloadError) and not isinstance(e, aiohttp.ClientConnectorError)
    return ServiceError("network", say, "line", wait=0 if broke else None)


class OpenAIBrain:
    """One conversation. Has the shape of Brain in core/brain.py."""

    def __init__(self, system: str, model: str, key: str | Callable[[], Awaitable[str]] = "", *, service: Service = OPENAI,
                 effort: str = "", tier: str = "", on_usage: Callable[[Usage], None] | None = None, warm_up: bool = True, purse: Purse | None = None):
        """key: the key itself, or something that fetches a fresh one before every question.
        tier, only for OpenAI: "default" for the normal speed and price, "fast" for twice the price, "" for what the project is set to.
        purse: one for all sessions of the program, to show what everything together has cost."""
        self.system, self.model, self.key, self.service = system, model.strip(), key, service
        self.tier, self.on_usage, self.warm_up = tier, on_usage, warm_up
        self.usage, self.purse = Spent(), purse
        self.last_used = time.monotonic()
        self._effort = effort or service.effort
        self._id = uuid.uuid4().hex
        self._said: list[_Message] = []
        self._session: aiohttp.ClientSession | None = None
        self._used_at = 0.0                     # by the clock on the wall: the other one stands still while a laptop sleeps
        self._open = False                      # is there a connection that nobody uses?
        self._sent = ""                         # the key of the last question, to keep it out of messages
        self._turn: _Turn | None = None
        self._chores: set[asyncio.Task] = set()

    @property
    def healthy(self) -> bool:
        return self._session is not None

    @property
    def _cache(self) -> tuple:
        return self.service.base, self.model, self._thinking(), self.tier, hash(self.system)

    @property
    def _fresh_at(self) -> float:
        """When the model last read our instructions, from this session or from another one that has the same."""
        return _read_at.get(self._cache, 0.0)

    @_fresh_at.setter
    def _fresh_at(self, at: float) -> None:
        _read_at[self._cache] = at

    def _cold(self) -> bool:
        return time.time() - self._fresh_at > STALE.get(self.service.warm, float("inf"))

    async def start(self) -> None:
        if self.service.needs_key and not self.key:
            raise ServiceError("no_key", "no key has been entered", "no_key").worded(self.service)
        if not self.model:
            raise ServiceError("unknown", "no model has been chosen", "model").worded(self.service)
        self._connect()
        if self.warm_up and self._cold():
            self._fresh_at = time.time()        # already now: a second warm-up at the same time would have to be paid too
            self._chore(self._warm(), "brain-warm").add_done_callback(self._not_warm)
        elif self.warm_up:                      # another session has done it, or is at it
            self._chore(self._knock(), "brain-new-line")

    def _not_warm(self, job: asyncio.Task) -> None:
        if job.cancelled():                     # perhaps before its first step, and then nothing inside it can say so
            self._fresh_at = 0.0

    async def wake(self) -> None:
        """For the moment when the person begins to type or to speak: then the line is open again and the instructions are in the cache
        when the question comes. Saves 0.03 s with OpenAI, up to 0.3 s with others, and several seconds with a model at home."""
        if self._session and not self._turn:
            self._connect()
            if self._cold():
                self._fresh_at = time.time()
                await self._warm()
            elif not self._open and not any(c.get_name() in ("brain-warm", "brain-new-line") for c in self._chores):     # else it is on its way
                await self._knock()

    async def close(self) -> None:
        await self.interrupt()
        for c in (chores := list(self._chores)):
            c.cancel()
        if chores:
            await asyncio.wait(chores, timeout=1)
        if s := self._session:
            self._session = None
            await s.close()

    def _chore(self, work: Any, name: str) -> asyncio.Task:
        t = asyncio.create_task(work, name=name)
        self._chores.add(t)
        t.add_done_callback(self._chores.discard)
        return t

    # ---- the line

    def _connect(self) -> None:
        """A line that has been quiet for long is not trusted: a router may have forgotten it, and then the first request after
        a pause would hang."""
        old, now = self._session, time.time()
        if old and 0 <= now - self._used_at < IDLE:
            self._used_at = now
            return
        self._used_at, self._open = now, False
        self._session = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(limit=8, keepalive_timeout=IDLE, ssl=trusted()),
            timeout=aiohttp.ClientTimeout(total=None, sock_connect=CONNECT, sock_read=max(SILENCE, self.service.patience)),
            headers={"User-Agent": "khubin/1.0", "Accept-Encoding": "identity"})     # packed answers would come in lumps
        if old:
            self._chore(old.close(), "brain-old-line")

    async def _post(self, body: dict) -> aiohttp.ClientResponse:
        assert self._session
        self._sent = tidy(self.key if isinstance(self.key, str) else await self.key())
        headers = {"Content-Type": "application/json"} | _with_key(self._sent)
        data = json.dumps(body, ensure_ascii=False).encode("utf-8", "replace")
        if zstd and self.service.packs and "zstd" not in self._known().without:
            data, headers["Content-Encoding"] = zstd.compress(data), "zstd"
        path = "/responses" if self.service.speaks == "responses" else "/chat/completions"
        async with asyncio.timeout(self.service.patience):
            return await self._session.post(self.service.base + path, data=io.BytesIO(data), headers=headers, proxy=way_out(self.service.base),
                                            allow_redirects=False)

    async def _knock(self) -> None:
        """Open a line, without a key and without asking for anything."""
        u = urlsplit(self.service.base)
        with suppress(aiohttp.ClientError, OSError):
            if self._session:
                async with self._session.get(f"{u.scheme}://{u.netloc}{self.service.door}", proxy=way_out(self.service.base), allow_redirects=False) as r:
                    await r.read()              # to the end: otherwise the line could not be used again
                self._open = True

    async def _warm(self) -> None:
        """Before the first question: connect, and let the service read the standing instructions, so that the question finds them in the
        cache. Whatever fails here fails again with the first real question, and is reported then."""
        good = False
        try:
            if self.service.warm == "prewarm":
                body = self._body([])
                for wish in ("stream", "stream_options", "max_output_tokens"):
                    body.pop(wish, None)
                async with await self._post(body | {"prompt_cache_options": {"prewarm": True}}) as r:
                    d = json.loads(await r.text())
                    if r.status < 300 and d.get("usage"):
                        self._count(d["usage"], d.get("service_tier") or self.tier)
            elif self.service.warm == "ask":
                body = self._body([_Message("user", WARM_UP)]) | {"max_tokens": 1}
                async with await self._post(body) as r:
                    await r.read()
            else:
                await self._knock()
            good = self._open = True
        except Exception:                       # also the key store that is locked, or a sign-in that has run out
            pass
        finally:
            if not good:                        # broken off counts too: no other session may rely on it
                self._fresh_at = 0.0

    # ---- what is sent

    def _known(self) -> _Learned:
        return _learned.setdefault((self.service.base, self.model), _Learned())

    def _thinking(self) -> str:
        """How much the model shall think. Many cannot do without; some do not want to be told: they decide themselves."""
        refused = self._known().efforts
        return next((e for e in (self._effort, "low" if self._effort in ("none", "minimal") else "") if e not in refused), "")

    def _body(self, messages: Sequence[_Message]) -> dict:
        s, known, effort = self.service, self._known(), self._thinking()
        longest = min(known.longest, LONGEST_ANSWER if effort in ("none", "minimal", "low") else ROOM_TO_THINK)
        thinking = {} if not effort else {s.effort_in: {"effort": effort, "exclude": True} if s.effort_in == "reasoning" else effort}
        tier = {"service_tier": self.tier} if self.tier else {}
        if s.speaks == "responses":
            # The instructions stand in the first message. In the field "instructions" newer models never take them from the cache.
            mark = {} if "prompt_cache_breakpoint" in known.without else {"prompt_cache_breakpoint": {"mode": "explicit"}}
            first = {"role": "developer", "content": [{"type": "input_text", "text": self.system, **mark}]}
            body = {"model": self.model, "input": [first, *map(self._item, messages)], "stream": True,
                    "store": False,             # left out it means True: the service would keep every picture for 30 days
                    "reasoning": {"effort": effort} if effort else {}, "max_output_tokens": longest,
                    "stream_options": {"include_obfuscation": False}, **tier, **s.extra}
        else:
            openai = s.base.startswith(OPENAI.base)
            body = {"model": self.model, "messages": [{"role": "system", "content": self.system}, *map(self._item, messages)],
                    "stream": True, "stream_options": {"include_usage": True},
                    "max_completion_tokens" if openai else "max_tokens": longest,
                    **({"store": False} if openai else {}), **({s.session_in: self._id} if s.session_in else {}), **thinking, **tier, **s.extra}
        return {k: v for k, v in body.items() if k not in known.without and v != {}}

    def _item(self, m: _Message) -> dict:
        without = self._known().without
        if m.role == "assistant":
            return {"role": m.role, "content": m.text} | ({"phase": m.phase} if m.phase else {})
        detail = {"detail": self.service.detail} if self.service.detail and "detail" not in without else {}
        if self.service.speaks == "responses":
            return {"role": m.role, "content": [{"type": "input_text", "text": m.text},
                                                *({"type": "input_image", "image_url": p, **detail} for p in m.pictures)]}
        if not m.pictures:
            return {"role": m.role, "content": m.text}
        return {"role": m.role, "content": [{"type": "text", "text": m.text},
                                            *({"type": "image_url", "image_url": {"url": p, **detail}} for p in m.pictures)]}

    def _make_room(self, coming: int) -> None:
        """Leave out old pictures, several at once: what stands after a change has to be read anew by the service, for the full price.
        With at most 4 a turn costs what it would cost with all of them, and a question has 0.5 MB instead of 6."""
        have, most = [m for m in self._said if m.pictures], min(self.service.most, self._known().most)
        if sum(len(m.pictures) for m in have) + coming <= most:
            return
        left = min(self.service.keep, most - coming)
        for m in reversed(have):
            left -= len(m.pictures)
            if left < 0:
                m.pictures, m.text = [], f"{m.text}\n{GONE}"

    def _give_in(self, e: ServiceError, body: dict) -> bool:
        """Is the complaint about something that we would like but do not need? Then ask without it."""
        known, about = self._known(), f"{e.param} {e}"
        if e.about == "credit" and (m := AFFORD.search(about)) and 1000 <= int(m[1]) < known.longest:      # an ordinary answer has 200
            known.longest = int(m[1])
            return True
        if e.about in ("policy", "credit", "budget", "rate", "region", "server"):      # above all: never send a picture twice that they object to
            return False
        most = min(known.most, self.service.most)
        fewer = int(m[1] or m[2]) if (m := MANY.search(about)) else most // 2 if "too many images" in about.lower() else 0
        if 0 < fewer < most:
            known.most = fewer
            return True
        if e.about == "verify" and "stream" in body:        # some models are streamed only to those who have shown OpenAI a passport
            known.without |= {"stream", "stream_options"}
            return True
        wishes = {k for k in body if k not in NEEDED}
        wishes |= {name for name, there in (("detail", self.service.detail), ("zstd", self.service.packs), ("prompt_cache_breakpoint", "input" in body)) if there}
        for wish in sorted(wishes, key=len, reverse=True):
            name = "context_compression|'image'" if wish == "image" else wish       # "the image is broken" does not speak of our wish
            if wish in known.without or not re.search(rf"(?<![a-z_])(?:{name})(?![a-z_])", about, re.I):       # OpenRouter: "Reasoning is mandatory …"
                continue
            if wish == self.service.effort_in or wish == "reasoning":
                if not (now := self._thinking()):
                    return False
                known.efforts.add(now)
            else:
                known.without.add(wish)
            return True
        return False

    def _less(self, body: dict) -> _Learned | None:
        """The complaint names nothing that we know, as with a service that nobody has tried yet. The first suspicion: this model cannot do
        without thinking. Then everything goes that not every service understands."""
        known = self._known()
        if self._thinking() == "none":
            return replace(known, efforts=known.efforts | {"none"})
        if wishes := {k for k in body if k not in NEEDED}:
            return replace(known, without=known.without | wishes | {"detail"}, efforts=known.efforts | {self._effort, "low"})
        return None

    # ---- asking

    async def ask(self, text: str, pictures: Sequence[bytes] = ()) -> AsyncIterator[str]:
        """Send one message with JPEG pictures and yield the answer as it is written. Ends early, without error, when interrupted."""
        if t := self._turn:                     # two at once: the newer one counts, and the older ends without error
            t.interrupted = True
            self._end(t)
        if not self._session:
            raise ServiceError("unknown", "not started")
        if self.purse and self.purse.empty:
            raise ServiceError("limit", "the budget of this month is used up", "own_budget").worded(self.service)
        self._connect()
        self._make_room(len(pictures))
        t = self._turn = _Turn(_Message("user", text, ["data:image/jpeg;base64," + base64.b64encode(p).decode() for p in pictures]))
        self.last_used = time.monotonic()
        t.job = self._chore(self._talk(t), "brain-answer")
        try:
            while (piece := await t.pieces.get()) is not None:
                if t.over:                      # stopped, or another question has come: what is part of the conversation is settled
                    return
                t.said += piece
                yield piece
            if t.error and not t.interrupted:
                raise t.error.worded(self.service, self.model) if isinstance(t.error, ServiceError) else t.error
        finally:
            self._end(t)

    async def interrupt(self) -> None:
        """Stop the running answer. What was already yielded stays part of the conversation."""
        if t := self._turn:
            t.interrupted = True
            t.pieces.put_nowait("")             # wake whoever reads this answer
            self._end(t)

    def _end(self, t: _Turn) -> None:
        """Nobody reads this answer any more."""
        if t.over:
            return
        t.over = True
        t.pieces.put_nowait(None)               # whoever still waits for this answer waits in vain: another question has come
        if self._turn is t:
            self._turn = None
        if not t.ended and t.job and not t.job.done():
            if t.said.endswith("\n") and not t.interrupted:
                self._chore(self._let_finish(t), "brain-last-bytes")
            else:
                self._break_off(t)
        if t.said:                              # a question without any answer is not kept: it will be put again, with a newer picture
            self._said += [t.question, _Message("assistant", t.said, phase=t.phase)]
        self.usage.pictures = sum(len(m.pictures) for m in self._said)
        if self.on_usage:
            self.on_usage(self.usage)

    def _break_off(self, t: _Turn) -> None:
        """Close the connection: then the service stops writing."""
        if t.job:
            t.job.cancel()
        self._settle(t, broken=True)
        self._open = False
        if not at_home(urlsplit(self.service.base).hostname or ""):
            self._chore(self._knock(), "brain-new-line")            # the person has something else to say: be ready for it

    async def _let_finish(self, t: _Turn) -> None:
        """The program stops reading when it has the line "look" or "done". Often only the last bytes are missing then: they say what the
        answer has cost, and after them the connection can be used again."""
        assert t.job
        await asyncio.wait([t.job], timeout=GRACE)
        if not t.job.done():
            self._break_off(t)
        if self.on_usage:
            self.on_usage(self.usage)

    async def _talk(self, t: _Turn) -> None:
        tries, before = 0, None
        try:
            while True:
                t.again()
                body = self._body([*self._said, t.question])
                try:
                    return await self._once(t, body)
                except ServiceError as e:
                    if t.used or t.begun or t.heard and e.about == "line":      # it was read, and that is paid for, whatever became of the answer
                        self._settle(t, broken=True)
                    if t.begun:
                        raise
                    if self._give_in(e, body):  # comes to an end: every time there is one wish less
                        self._make_room(len(t.question.pictures))
                        t.question.pictures = t.question.pictures[-self._known().most:]
                        continue
                    if e.about == "request" and self.service.speaks == "chat" and e.param.split(".")[0] not in NEEDED and (less := self._less(body)):
                        before = before or self._known()
                        _learned[self.service.base, self.model] = less
                        continue
                    if before:                  # none of this was the reason
                        _learned[self.service.base, self.model] = before
                    if e.wait is None or e.wait > SHORT_WAIT or tries >= 2:
                        raise
                    tries += 1
                    await asyncio.sleep(e.wait)
        except BrainError as e:
            t.error = t.error or e
        except Exception as e:                  # whoever waits for pieces must always get an end
            t.error = ServiceError("unknown", repr(e)[:300])
        finally:
            t.pieces.put_nowait(None)

    async def _once(self, t: _Turn, body: dict) -> None:
        """Ask, and hand on what comes."""
        try:
            async with await self._post(body) as resp:
                if resp.status >= 300:
                    raise explain(resp.status, await whole(resp), resp.headers, self._sent)
                new, t.heard = self.service.speaks == "responses", True
                try:
                    async with asyncio.timeout(None) as limit, aclosing(_events(resp)) as events:
                        async for event in events:
                            if piece := t.take(self._read_response(event, t) if new else self._read_chat(event, t)):
                                t.begun = True
                                t.pieces.put_nowait(piece)
                            if new and t.why:
                                break
                            if t.why and not limit.when():      # in the older protocol the number of tokens comes after the reason, if it comes
                                limit.reschedule(asyncio.get_running_loop().time() + 1)
                except TimeoutError:
                    if not t.why:
                        raise
                self._judge(t)
                # The answer is complete, and the reader need not wait for the rest: a few bytes, without which the connection
                # could not be used again.
                t.pieces.put_nowait(None)
                with suppress(asyncio.TimeoutError, aiohttp.ClientError):
                    async with asyncio.timeout(1):
                        while not resp.content.at_eof():
                            await resp.content.readany()
                        self._open = True
        except (aiohttp.ClientError, OSError) as e:             # a TimeoutError is an OSError too
            raise _line_error(e, self.service) from e

    def _judge(self, t: _Turn) -> None:
        """The stream is at its end. Is the answer?"""
        if t.why:
            self._settle(t)
        cut = t.why in ("length", "max_output_tokens")
        if t.why and not cut and (left := t.tidy.rest() if t.begun else t.tidy.rest().strip()):
            t.begun = True
            t.pieces.put_nowait(left)
        if t.refusal:
            raise ServiceError("refused", t.refusal[:400], "policy")
        if t.why == "content_filter":
            raise ServiceError("refused", "the service has stopped the answer", "policy")
        if t.why == "error":
            raise ServiceError("overloaded", "the service has failed in the middle of the answer", "server", wait=0.4)
        if cut:                                 # its last line may be half a line, which must never be carried out
            raise ServiceError("unknown", "the answer was cut off because it had become too long", "size")
        if not t.why:
            raise ServiceError("network", "the connection broke in the middle of the answer", "line", wait=0)
        t.ended, self._fresh_at = True, time.time()

    # ---- reading an answer

    def _read_response(self, e: dict, t: _Turn) -> str:
        """One event of the Responses API -> text to hand on."""
        kind = e.get("type") or ""
        if kind == "response.output_text.delta":
            return e.get("delta") or ""
        if kind == "response.refusal.delta":
            t.refusal += e.get("delta") or ""
        elif kind == "response.output_item.added" and (item := e.get("item") or {}).get("type") == "message":
            t.phase = item.get("phase") or ""
            if t.begun:
                return "\n"                     # a second message is no continuation of the last line of the first
        elif kind in ("response.completed", "response.incomplete", "response.failed"):
            r = e.get("response") or {}
            t.used, t.tier = r.get("usage"), r.get("service_tier") or ""
            if kind == "response.failed":
                raise explain(0, json.dumps({"error": r.get("error") or {}}))
            t.why = "stop" if kind == "response.completed" else (r.get("incomplete_details") or {}).get("reason") or "length"
        elif kind == "error" or not kind and e.get("error"):
            raise explain(int(e.get("status") or 0), json.dumps(e if "error" in e else {"error": e | {"type": ""}}))
        return ""

    def _read_chat(self, e: dict, t: _Turn) -> str:
        """One piece of a Chat Completions stream -> text to hand on."""
        t.used, t.tier = e.get("usage") or t.used, e.get("service_tier") or t.tier
        choices = e.get("choices") or [{}]
        if wrong := e.get("error") or choices[0].get("error"):      # OpenRouter and others: the answer had already begun when it went wrong
            code = wrong.get("code") if isinstance(wrong, dict) else 0
            raise explain(code if isinstance(code, int) else 0, json.dumps({"error": wrong}))
        delta = choices[0].get("delta") or choices[0].get("message") or {}
        t.refusal += delta.get("refusal") or ""
        t.why = choices[0].get("finish_reason") or t.why
        text = delta.get("content") or ""
        if isinstance(text, list):              # Mistral: thinking and text side by side
            text = "".join(c.get("text") or "" for c in text if isinstance(c, dict) and c.get("type") == "text")
        return text

    # ---- counting

    def _settle(self, t: _Turn, broken: bool = False) -> None:
        """What this answer has cost, once: as the service says it, or by guess when it was broken off before that."""
        if t.paid:
            return
        t.paid = True
        if t.used or not broken:
            self._count(t.used, t.tier)
        else:
            self._guess(t)

    def _count(self, u: dict | None, tier: str) -> None:
        if not u:                               # it does not tell: then only the size of the conversation, by eye
            self.usage.tokens = roughly(self.system + "".join(m.text for m in self._said)) + PICTURE * sum(len(m.pictures) for m in self._said)
            return
        more = u.get("input_tokens_details") or u.get("prompt_tokens_details") or {}
        read = u.get("input_tokens") or u.get("prompt_tokens") or 0
        wrote = u.get("output_tokens") or u.get("completion_tokens") or 0
        thought = (u.get("output_tokens_details") or u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
        self.usage.tokens = read + wrote - thought
        self._add(read, more.get("cached_tokens") or 0, more.get("cache_write_tokens") or 0, wrote, named_price(u), tier)

    def _guess(self, t: _Turn) -> None:
        """What an answer has cost that was broken off: rather too much than too little."""
        new = roughly(t.question.text) + PICTURE * len(t.question.pictures)
        old = max(self.usage.tokens, roughly(self.system))
        self.usage.guessed = True
        if self.purse:
            self.purse.guessed = True
        self._add(old + new, old, new, roughly(t.said) + 50, None, self.tier)

    def _add(self, read: int, cached: int, stored: int, wrote: int, dollars: float | None, tier: str) -> None:
        u = self.usage
        u.read, u.cached, u.stored, u.wrote = u.read + read, u.cached + cached, u.stored + stored, u.wrote + wrote
        known, full = self._known(), _sum(UNKNOWN, read, cached, stored, wrote)
        if dollars is not None:
            known.rate = dollars / full if full else known.rate
        elif self.service.speaks == OPENAI.speaks:
            dollars = price(self.model, read, cached, stored, wrote, tier)
            dollars = dollars * REGIONAL if dollars and self.service.base != OPENAI.base else dollars
        elif p := next((p for (name, begins), p in ELSEWHERE.items() if name == self.service.name and self.model.startswith(begins)), None):
            dollars = _sum(p, read, cached, stored, wrote)
        elif known.rate is not None:            # broken off, but it has named the price of others
            dollars = known.rate * full
        elif self.purse and self.purse.budget and self.service.needs_key:
            dollars, self.purse.guessed = full, True
        u.last = dollars
        if dollars is not None:
            u.dollars = (u.dollars or 0) + dollars
            if self.purse:
                self.purse.add(dollars)
                self.purse.show(u)
        elif self.purse and self.service.needs_key:
            self.purse.guessed = True           # it has cost something, and nobody tells us how much


# ---------------------------------------------------------------- for the settings


async def _get(session: aiohttp.ClientSession, service: Service, key: str, path: str) -> dict:
    async with session.get(service.base + path, headers=_with_key(key), proxy=way_out(service.base), allow_redirects=False) as r:
        text = await whole(r)
        if r.status >= 300:
            raise explain(r.status, text, r.headers, key)
        try:
            d = json.loads(text)
        except ValueError:
            raise ServiceError("unknown", "something answers there, but it does not speak this protocol", "address") from None
        return d if isinstance(d, dict) else {"data": d}


def _sees(model: dict) -> bool:
    """False only when the service says that this model takes no pictures."""
    made = model.get("architecture")                                                # OpenRouter puts it in there, DeepSeek beside the name
    kinds = (made if isinstance(made, dict) else model).get("input_modalities")
    able = (model.get("capabilities") or {}) if isinstance(model.get("capabilities"), dict) else {}
    return "image" in kinds if kinds else able.get("vision") is not False           # Mistral


async def check(service: Service, key: str = "") -> list[str]:
    """Is the key right, and which models that can see does it open? Costs nothing. Raises ServiceError when something is wrong.

    It cannot tell whether there is money on the account: that shows only with a question that is paid for."""
    return sorted(m for m, sees in (await listed(service, key)).items() if sees)


async def listed(service: Service, key: str = "") -> dict[str, bool]:
    """The same for all of its models: can it see?"""
    limit = aiohttp.ClientTimeout(total=LIST_AT_HOME if at_home(urlsplit(service.base).hostname or "") else LIST, sock_connect=CONNECT, sock_read=LIST)
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=trusted()), timeout=limit, headers={"User-Agent": "khubin/1.0"}) as session:
        try:
            if service.check != "/models":              # OpenRouter shows its models to everybody, with a wrong key too
                await _get(session, service, tidy(key), service.check)
            models = (await _get(session, service, tidy(key), "/models")).get("data") or []
        except ServiceError as e:
            if e.about == "key" and re.search(r"api\.model\.read|missing scopes", str(e), re.I):
                return {}                               # a key that may ask but not look into the list is a good key
            raise e.worded(service)
        except (aiohttp.ClientError, OSError) as e:
            raise _line_error(e, service).worded(service) from e
    return {m["id"]: _sees(m) for m in models if isinstance(m, dict) and is_name(m.get("id"))}


def is_name(name: Any) -> bool:
    """Could it be that of a model? The page shows it, and the settings remember it, up to 500 letters: no mark that makes it look like another, and no half
    of an emoji, which breaks the message to the page."""
    return isinstance(name, str) and 0 < len(name) <= 500 and name.isprintable()
