"""Speech into words, by a service instead of our own recogniser: `POST {base}/audio/transcriptions`, as OpenAI has made it and many others have copied it,
on the internet and at home. core/hearing.py decides who is asked and when, and what becomes of a refusal.

    line = Line(service_at("192.168.1.20:8000"), "Systran/faster-whisper-large-v3")
    text, dollars = await line.transcribe(sound, key, thai=True)            # sound: 16 kHz mono s16le
    text = believed(text, own, length(sound))                               # own: what our own recogniser has made of the same sound

What each program and service wants was tried or read on 28 December 2026; tests/ways/fake_hearing.py says their answers back.
"""
from __future__ import annotations

import asyncio
import difflib
import io
import json
import re
import time
import wave
from contextlib import suppress
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

import aiohttp

from .. import quick
from . import openai_protocol as openai
from .net import at_home, tidy, trusted, way_out
from .openai_protocol import CONNECT, IDLE, MOST_MODELS, Service, ServiceError, explain, is_name, named_price, service_for, whole

RATE = 32_000                   # bytes of sound in a second
KEEP_AT_HOME = 4                # seconds: most programs at home hang up after 5 without a question, and to call them again takes a thousandth
LONGEST = 1_000_000             # bytes of an answer; the list of everything that OpenRouter has takes half of it
DOLLARS_A_MINUTE = {("OpenAI", "gpt-transcribe"): 0.0045}       # for those who do not name it: developers.openai.com/api/docs/pricing, 28 December 2026
UNKNOWN = 0.006 / 60            # dollars a second, when nobody names a price and there is a budget to be kept: rather too much than too little
# Whoever offers these through OpenRouter keeps no sound (openrouter.ai/api/v1/endpoints/zdr), and that is what we tell the person.
KEEP_NOTHING = ("microsoft/mai-transcribe-2.5", "microsoft/mai-transcribe-2", "elevenlabs/scribe-v3")

# The words of openai_protocol.py, but not where they speak of pictures, or send somebody to the settings who is there, or ask for what nobody has to do here.
ANOTHER = ("เลือกรุ่นอื่น", "Choose another model")
WORDS = openai.WORDS | {
    "no_key": (openai.WORDS["no_key"][0], ("ใส่คีย์ก่อน", "Enter it first")),
    "key": (openai.WORDS["key"][0], ("คัดลอกคีย์ทั้งหมดมาวางใหม่", "Copy all of the key once more and paste it")),
    "credit": (openai.WORDS["credit"][0], ("เติมเงินที่ {0} แล้วเชื่อมต่ออีกครั้ง", "Add credit there, then connect again")),
    "own_budget": (openai.WORDS["own_budget"][0], ("เพิ่มงบได้ในการตั้งค่า > AI", "You can raise it in Settings > AI")),
    **{about: (openai.WORDS[about][0], ANOTHER) for about in ("model", "privacy")},
    "deaf": (("รุ่น {1} ฟังเสียงไม่ได้", "{1} cannot hear"), ANOTHER),
    "address": (("ที่ {2} ไม่มีระบบฟังเสียง", "Nothing at {2} turns speech into text"), ("ตรวจที่อยู่และพอร์ตอีกครั้ง", "Check the address and the port")),
    "not_running": (("ไม่มีใครตอบที่ {0}", "Nobody answers at {0}"), ("เปิดโปรแกรมที่นั่นก่อน", "Start the program there first")),
    "line": (("ต่อกับ {0} ไม่ได้", "There is no connection to {0}"), None),
    "slow": (("{0} ตอบช้าเกินไป", "{0} takes too long to answer"), None),
    "loading": (("{0} กำลังโหลดรุ่นที่จะใช้", "{0} is still loading its model"), None),
    "server": (("{0} ขัดข้องชั่วคราว", "{0} has a problem right now"), None),
    "rate": (("{0} รับคำขอถี่ขนาดนี้ไม่ได้", "{0} does not take so many requests"), None),
    "size": (("ประโยคนี้ยาวเกินไปสำหรับ {0}", "This sentence is too long for {0}"), None),
}


# ---------------------------------------------------------------- who hears


# What stands at the end of an address that was copied from a manual or a browser. whisper.cpp's own .../inference stays: there it hears.
COPIED = re.compile(r"(?<=[^/:])/(audio(/(transcriptions|translations|speech))?|models|docs|redoc|health)?/*$")
BY_NAME = re.compile(r"whisper|transcri|parakeet|canary|voxtral|scribe|sense-?voice|paraformer|moonshine|(?<![a-z])(asr|stt)(?![a-z])", re.I)
SPEAKS = re.compile(r"(?<![a-z])tts(?![a-z])|kokoro|piper", re.I)


def service_at(address: str) -> Service:
    """What the person has typed or pasted -> a service. Raises ServiceError when it is no address, or when their voice would travel to it unprotected."""
    a = re.split(r"[?#]", "".join(address.split()).strip("\"'"))[0]
    a = re.sub(r"(^|//)[^/]*@", r"\1", a)                                   # a password in it would stand in the settings
    a = re.sub(r"(?<![\d.])0\.0\.0\.0(?![\d.])", "127.0.0.1", a)            # this is what a server prints when it starts
    s = service_for(COPIED.sub("", a))
    u = urlsplit(s.base)
    return replace(s, name=u.netloc) if at_home(u.hostname or "") else s    # by its port it would be called after a program for an AI


def hears(model: Mapping[str, Any]) -> bool | None:
    """Does this entry of a list of models turn speech into words? None: it does not say."""
    if task := model.get("task"):                                           # speaches
        return task == "automatic-speech-recognition"
    if isinstance(made := model.get("architecture"), dict) and isinstance(kinds := made.get("input_modalities"), list):     # llama.cpp, OpenRouter
        return "audio" in kinds
    can = model.get("capabilities") or model.get("model_ability") or model.get("labels")
    if can and isinstance(can, list) and all(isinstance(x, str) for x in can):          # Ollama and LocalAI; Xinference and Lemonade, by their manuals
        return "audio" in can and "completion" in can or "audio2text" in can or any(map(BY_NAME.search, can))
    return None


def that_hear(models: list[Any], sure: bool = False) -> list[str]:
    """Those that turn speech into words; when none is known to, and nobody has to be sure, those of which nobody knows it. Without the models that Ollama runs
    on servers of its maker: with them the sound would leave the house."""
    found: dict[str, bool | None] = {}
    for m in models:
        if isinstance(m, dict) and is_name(name := m.get("id") or m.get("name")) and not m.get("remote_host"):
            found[name] = said if (said := hears(m)) is not None else False if SPEAKS.search(name) else True if BY_NAME.search(name) else None
    return (sorted(n for n, h in found.items() if h) or sorted(n for n, h in found.items() if h is None and not sure))[:MOST_MODELS]


# ---------------------------------------------------------------- asking


class Line:
    """The line to one service. It stays open between two sentences: a new one may cost half a second."""

    def __init__(self, service: Service, model: str = "", hurry: float | None = None) -> None:
        """hurry: seconds until a connection has to be there, the search for the name included."""
        self.service, self.model = service, model
        self.at_home = at_home(urlsplit(service.base).hostname or "")
        self.price = DOLLARS_A_MINUTE.get((service.name, model), 0.0) / 60  # for a second of sound; 0 as long as nobody has named it
        self._limit = aiohttp.ClientTimeout(total=None, connect=hurry, sock_connect=CONNECT)
        self._http: aiohttp.ClientSession | None = None
        self._closing: asyncio.Task | None = None
        self._used_at, self._over = 0.0, False
        self._without: set[str] = set()                                     # wishes of ours that this service does not know
        self._one = asyncio.Lock()

    async def close(self) -> None:
        """For good: what is still being asked ends with an error."""
        self._over = True
        if self._http:
            await self._http.close()

    async def transcribe(self, sound: bytes, key: str = "", thai: bool = False) -> tuple[str, float]:
        """(the words in one line, what they have cost in dollars). Raises ServiceError with words for the person."""
        if not self.at_home:
            return await self._transcribe(sound, key, thai)
        async with self._one:                   # a computer at home does one thing after the other, and most of them go on with it when we have hung up
            return await self._transcribe(sound, key, thai)

    async def _transcribe(self, sound: bytes, key: str, thai: bool) -> tuple[str, float]:
        again = True
        while True:
            try:
                base = self.service.base
                d = await self._ask(base if base.endswith("/inference") else base + "/audio/transcriptions", key, self._form(sound, thai))
                if not isinstance(text := d.get("text"), str):
                    raise ServiceError("unknown", "an answer without words", "address")
                break
            except ServiceError as e:
                if self._give_in(e):            # comes to an end: there are three things to give in to
                    continue
                if e.about == "address" and self.service.name in ("OpenAI", "OpenRouter"):
                    e.about = "server"          # nobody has typed that address: they have trouble, or somebody in between answers with a page of his own
                if not again or e.wait is None or e.wait > 1 or e.about == "rate":
                    raise e.worded(self.service, self.model, WORDS)
                again = False
                await asyncio.sleep(e.wait)
        cost = named_price(u) if isinstance(u := d.get("usage"), dict) else None
        if cost is not None and 0 <= cost < 1:                              # a dollar for a sentence is a mistake
            self.price = cost / max(length(sound), 0.1)
        return one_line(text), self.price * length(sound)

    def _form(self, sound: bytes, thai: bool) -> aiohttp.FormData:
        """What all of them take. The language has to be named: a guess goes wrong with short pieces, and at home many take English for granted."""
        fields = [("model", self.model)] * bool(self.model) + [("response_format", "json")]
        if "language" not in self._without:
            if self.service.name == "OpenAI" and self.model.startswith("gpt-transcribe"):       # it can be told both, but not in the field of all others
                fields += [("languages[]", "th"), ("languages[]", "en")]
            elif thai or self.at_home:
                fields.append(("language", "th" if thai else "en"))
        if self.service.name == "OpenRouter":   # only to those who do not collect what people say, and rather to those who do not keep it at all
            fields.append(("provider", json.dumps({"data_collection": "deny", "zdr": "zdr" not in self._without})))
        form = aiohttp.FormData(fields)
        form.add_field("file", io.BytesIO(_wav(sound)), filename="speech.wav", content_type="audio/wav")
        return form

    def _give_in(self, e: ServiceError) -> bool:
        """Is the complaint about something that can be left out, or lies elsewhere? Then ask in that way from now on."""
        if e.about == "address" and "File Not Found (/" in str(e) and not self.service.base.endswith("/inference"):
            u = urlsplit(self.service.base)     # whisper.cpp, started as its README says: it hears only there
            self.service = replace(self.service, base=f"{u.scheme}://{u.netloc}/inference")
            return True
        wish = "language" if e.about == "request" and re.search(r"\blanguages?\b", f"{e.param} {e}", re.I) else \
            "zdr" if e.about == "privacy" and self.model not in KEEP_NOTHING else ""
        if not wish or wish in self._without:
            return False
        self._without.add(wish)
        return True

    async def models(self, key: str = "", sure: bool = False) -> list[str]:
        """Those that hear, [] when it has no list. Raises ServiceError with words for the person."""
        base, there = self.service.base, []
        lists = [base + "/models" + "?output_modalities=transcription" * (self.service.name == "OpenRouter")]
        if self.at_home:                        # what the usual list leaves out: Ollama and LocalAI have one of their own that tells what a model can do
            lists += [base.removesuffix("/v1") + more for more in ("/api/tags", "/api/models/capabilities")]
        for address in lists:
            try:
                d = await self._ask(address, key)
            except ServiceError as e:
                if address == lists[0] and e.about != "address":
                    raise e.worded(self.service, self.model, WORDS)
                continue
            if isinstance(more := d.get("data") or d.get("models"), list):
                there = more
            if any(hears(m) is not None for m in there if isinstance(m, dict)):
                break
        return that_hear(there, sure)

    async def _ask(self, address: str, key: str, form: aiohttp.FormData | None = None) -> dict[str, Any]:
        """One question and all of its answer. Raises ServiceError, without words."""
        try:
            async with self._session().request("GET" if form is None else "POST", address, data=form, proxy=way_out(address), allow_redirects=False,
                                               headers={"Authorization": f"Bearer {tidy(key)}"} if key else {}) as r:
                text, status, headers = await whole(r, LONGEST), r.status, r.headers
        except (aiohttp.ClientError, OSError) as e:                         # a TimeoutError is an OSError too
            raise openai._line_error(e, self.service) from e
        finally:
            self._used_at = time.time()
        d = None
        with suppress(ValueError, RecursionError):
            d = json.loads(text)
        if status < 300 and isinstance(d, list):
            return {"data": d}
        if status < 300 and isinstance(d, dict) and not d.get("error"):
            return d
        if status < 300:                        # a web page, or a refusal that calls itself a success
            code = d["error"].get("code") if isinstance(d, dict) and isinstance(d["error"], dict) else None
            status = code if isinstance(code, int) else 404
        raise self._refusal(status, text, headers, key)

    def _refusal(self, status: int, body: str, headers: Mapping[str, str], key: str) -> ServiceError:
        """explain() was made for questions with pictures."""
        e = explain(status, body, headers, key)
        said, about = str(e), ""
        if e.about == "key" and not key:        # there is none that it could refuse
            return ServiceError("no_key", said, "no_key")
        if status == 501 or e.about == "pictures" or re.search(r"not support audio|audio.{0,20} not supported", said, re.I):
            about = "deaf"
        elif status in (404, 405) and e.about in ("address", "request"):
            about = "model" if re.search(r"(?<![/\w])model\b", said, re.I) else "address"      # "Model 'x' is not installed", not "/v1/models"
        elif status == 503 and self.at_home and e.about == "server":
            about = "loading"
        return ServiceError("unknown", said, about) if about else e

    def _session(self) -> aiohttp.ClientSession:
        """A line that was quiet for long is not trusted. By the clock on the wall: the other one stands still while a laptop sleeps."""
        if self._over:
            raise ServiceError("network", "nobody needs this line any more", "line")
        keep, now, old = KEEP_AT_HOME if self.at_home else IDLE, time.time(), self._http
        if not old or not 0 <= now - self._used_at < keep:
            self._http = aiohttp.ClientSession(connector=aiohttp.TCPConnector(keepalive_timeout=keep, ssl=trusted()), timeout=self._limit,
                                               cookie_jar=aiohttp.DummyCookieJar(), headers={"User-Agent": "khubin/1.0", "Accept-Encoding": "identity"})
            self._closing = asyncio.create_task(old.close()) if old else None
        self._used_at = now
        return self._http


def length(sound: bytes) -> float:
    return len(sound) / RATE


def _wav(sound: bytes) -> bytes:
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setparams((1, 2, RATE // 2, 0, "NONE", ""))
        w.writeframes(sound)
    return f.getvalue()


# ---------------------------------------------------------------- what may count of an answer


THAI = re.compile(r"[฀-๿]")
GAP = re.compile(r"(?<=[฀-๿]) (?=[฀-๿])")
AM = re.compile("\u0e4d([\u0e48-\u0e4b]?)\u0e32")                 # \u0e33 in two halves, perhaps with the mark of a tone between them
IN_BRACKETS = re.compile(r"[\[(（【♪*][^\])）】]*[\])）】♪*]")              # so Whisper writes what is no speech: [BLANK_AUDIO], (Music)
# What recognisers hear in noise and silence: they have learned from the subtitles of videos.
INVENTED = re.compile(r"(?:ขอบคุณ(?:ที่|สำหรับ(?:การ)?)(?:รับชม|ติดตาม)(?:รับ)?(?:ชม)?|โปรดติดตามตอนต่อไป|thank(?:s| you)(?: so much| very much)? for (?:watching|listening)|"
                      r"subtitles by\b.*)(?:\s*(?:นะ|ครับ|ค่ะ|คะ|จ้า))*[\s.!]*", re.I)
THANKS = re.compile(r"(?:ขอบคุณ(?:มาก|นะ|ครับ|ค่ะ|คะ)*|thankyou(?:verymuch|somuch)?|thanks|you|bye)+")
LOOP = re.compile(r"(\d*\D.{1,28}?)\1{4,}")                                 # ครับครับครับครับครับ, but not 1000000000
WE_WRITE = re.compile(r"[a-z\d฀-๿]*")
LITTLE = {"yes", "no", "pause", "resume", "clear", "mute", "murmur"}        # see quick.word_for. A "stop" always counts


def one_line(text: str) -> str:
    """Without line ends, signs that nobody sees, and halves of an emoji, which break every pipe. Gemma puts a space behind every Thai word. And both it and
    Whisper write "ำ" as two letters now and then: it looks the same, but "หยุดทำงาน" would be no stop, and nobody finds such a word in what was typed."""
    t = AM.sub("\\1\u0e33", " ".join("".join(c for c in text[:10_000] if c.isprintable() or c.isspace()).split()))
    gaps = len(GAP.findall(t))
    return GAP.sub("", t) if gaps and len(THAI.findall(t)) < 8 * (gaps + 1) else t


def _letters(text: str) -> str:
    return re.sub(r"[^\w฀-๿]|_", "", text.lower())


def _said(letters: str) -> int:
    """How many letters that has when it is written as it is spoken: 1290 has 4 and is said with 22."""
    return len(letters) + 5 * sum(map(str.isdigit, letters))


def believed(text: str, own: str, seconds: float) -> str:
    """What may count of it, "" for nothing, and then ours counts. Recognisers find words in noise, say one thing without end, or keep only the last word of
    a sentence, or its first half: Whisper often ends at a short silence. Ours has heard the same sound: what both have heard is real."""
    if not INVENTED.search(own):
        text = INVENTED.sub("", text).strip()
    t, o = _letters(text), _letters(own)
    if not t or IN_BRACKETS.fullmatch(text) or len(text) > 40 + 30 * seconds:       # nobody speaks faster
        return ""
    if LOOP.search(t) and not LOOP.search(o) or THANKS.fullmatch(t) and not THANKS.fullmatch(o):
        return ""
    if len(t) > 2 * len(o) + 20 and not any(o[i:i + 4] in t for i in range(max(1, len(o) - 3))):        # much more than ours, and nothing of ours in it
        return ""
    if (word := quick.word_for(text)) == "stop":
        return text
    # Of 680 answers of eight models to one whole sentence three had less than 60 % of our letters, and those were rubbish. With a silence in the middle a small
    # Whisper lost one half 9 times in 20. Of a language that ours cannot write it says nothing
    halved = len(o) > 11 and _said(t) < 0.6 * _said(o) and WE_WRITE.fullmatch(t)
    return "" if halved or len(o) > 1.5 * len(t) and word in LITTLE else text


# ---------------------------------------------------------------- the test sentence


SAYS = "ล้าง cache ใน Chrome"
ENOUGH = 0.6                    # of `alike`: whoever knew Thai came to 0.67 or more, the others to 0.54 at most


@cache
def spoken() -> bytes:
    """The test sentence, 1.8 s, by the voice of a computer (VoxCPM2 of OpenBMB, Apache 2.0) that belongs to nobody."""
    with wave.open(str(Path(__file__).with_name("clear_the_cache.wav"))) as w:
        return w.readframes(w.getnframes())


def begun() -> bytes:
    """Its first two words, up to a silence: to wake a model that has to be loaded."""
    return spoken()[:28_800]


def alike(text: str) -> float:
    """How much of the test sentence somebody has heard, 0 to 1. English words in Thai letters are as good: the AI that reads them understands both."""
    def plain(t: str) -> str:
        return re.sub("chrome", "โครม", re.sub("cache|cash", "แคช", _letters(t)))
    return difflib.SequenceMatcher(None, plain(SAYS), plain(text), autojunk=False).ratio()
