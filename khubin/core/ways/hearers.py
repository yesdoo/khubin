"""Who can turn speech into words besides our own recogniser, and how one of them is connected: nobody is taken before a test sentence has come back from them.
Speech has no class for each way, as the AIs have: all of them speak the same protocol (transcribe.py)."""
from __future__ import annotations

import asyncio
import re
import time
from contextlib import suppress
from dataclasses import dataclass
from typing import Awaitable, Callable, Mapping, TypeVar
from urllib.parse import urlsplit

from ..brain import Both
from . import keys
from .local_programs import is_here
from .net import tidy
from .openai_key import KEEPS_THE_KEY
from .openai_protocol import KNOWN, LIST, LIST_AT_HOME, OPENAI, Service, ServiceError
from .transcribe import ANOTHER, ENOUGH, KEEP_NOTHING, WORDS, Line, alike, begun, length, service_at, spoken
from .way import NOT_SAVED, Step, Taken, Tell, of_another, once_allowed, refused

LEAST, MOST = 2.5, 7.5                  # seconds that a sentence waits for its words, see patience()
TRY, TRY_AT_HOME = 20, 90               # seconds for the test sentence: at home a model may have to be read from the disk first
SLOW = 2.5                              # seconds for the test sentence that one feels while one talks
T = TypeVar("T")


@dataclass(frozen=True)
class Who:
    """As the settings show them. What the page for choosing says is in first_words.py."""
    name: Both
    costs: Both
    privacy: Both                       # where the sound goes. {maker}: whose model it is
    service: Service | None = None      # None: ours, or one whose address the person types
    models: tuple[str, ...] = ()        # that can be chosen, the best one first


WHO = {
    "own": Who(("ของคู่บินเอง", "Khubin's own"), ("ฟรี", "Free"), ("เสียงไม่ออกจากเครื่องนี้", "Your voice stays on this computer")),
    "openrouter": Who(("OpenRouter", "OpenRouter"),
                      ("ราว 4 ถึง 20 บาทต่อ 1,000 ประโยค จ่ายตรงกับ OpenRouter", "About 10 to 60 US cents for 1,000 sentences, paid to OpenRouter"),
                      ("เสียงของคุณส่งไปที่ OpenRouter และ {maker} ซึ่งไม่เก็บและไม่นำไปฝึก AI",
                       "Your voice goes to OpenRouter and {maker}, who do not keep it and train no AI with it"),
                      KNOWN["openrouter.ai"], KEEP_NOTHING),
    "openai": Who(("OpenAI", "OpenAI"), ("ราว 10 บาทต่อ 1,000 ประโยค จ่ายตรงกับ OpenAI", "About 30 US cents for 1,000 sentences, paid to OpenAI"),
                  ("เสียงของคุณส่งไปที่ OpenAI ซึ่งไม่เก็บและไม่นำไปฝึก AI", "Your voice goes to OpenAI, which does not keep it and trains no AI with it"),
                  OPENAI, ("gpt-transcribe",)),
    "other": Who(("บริการอื่น หรือคอมพิวเตอร์ในวงแลน", "Another service, or a computer in your network"), ("แล้วแต่บริการ", "Depends on the service"),
                 ("เสียงของคุณส่งไปที่ที่อยู่ที่คุณใส่ไว้ ดูเงื่อนไขของบริการนั้นว่าเก็บหรือนำไปใช้ต่อหรือไม่",
                  "Your voice goes to the address that you have entered. The terms of that service say whether it keeps or uses it")),
}
AT_HOME = ("ฟรี", "Free"), ("เสียงของคุณไม่ออกจากเครือข่ายของคุณ", "Your voice stays in your own network")      # costs and privacy of "other" there
MAKERS = {"microsoft": "Microsoft", "elevenlabs": "ElevenLabs"}

NO_ADDRESS = (("นี่ไม่ใช่ที่อยู่ที่ใช้ได้", "This is no address that can be used"),
              ("คอมพิวเตอร์ในวงแลนใส่แบบ 192.168.1.20:8080 ส่วนบริการบนอินเทอร์เน็ตต้องขึ้นต้นด้วย https://",
               "Enter a computer in your network like 192.168.1.20:8080. A service on the internet begins with https://"))
NO_PORT = ("ใส่พอร์ตต่อท้ายด้วย เช่น :8080", "Add its port, for example :8080")
LET_US_IN = ("เปิดโปรแกรมบนเครื่องนั้น และตั้งให้ทั้งโปรแกรมและไฟร์วอลล์รับเครื่องอื่นในวงแลน",
             "Start the program on that computer. The program and the firewall there have to accept other computers in your network")
NO_MODEL = (("โปรแกรมที่นั่นยังไม่มีรุ่นที่ฟังเสียงได้", "The program there has no model that can hear yet"),
            ("โหลดรุ่นไว้ในโปรแกรมนั้นก่อน เช่น Ollama ให้พิมพ์ ollama pull gemma4:e2b", "Fetch one for it first. For Ollama type: ollama pull gemma4:e2b"))
WHEN_LOADED = ("รอให้โหลดเสร็จ แล้วลองอีกครั้ง ครั้งแรกอาจต้องดาวน์โหลดหลาย GB", "Wait until it is done, then try again. The first time it may fetch some GB")
LM_STUDIO = ("LM Studio แปลงเสียงเป็นข้อความไม่ได้ ใช้ llama.cpp หรือ Ollama แทน", "LM Studio cannot turn speech into text. Use llama.cpp or Ollama instead")
ONLINE = ("ดูว่าเครื่องนี้ต่ออินเทอร์เน็ตอยู่ แล้วลองใหม่", "Check the internet connection of this computer, then try again")
LATER = ("รอสักครู่แล้วลองใหม่", "Wait a moment, then try again")
TELL_US = ("ใช้เจ้าอื่นไปก่อน แล้วบอกเราที่เมนู ⋮ > แจ้งปัญหา", "Use another one for now, and tell us: menu ⋮ > Report a problem")
CHOOSE = ("เลือกรุ่นที่จะใช้", "Choose a model")
LISTENS = ("กำลังให้ลองฟังประโยคทดสอบ", "It is listening to a test sentence")
LISTENS_AT_HOME = ("กำลังให้ลองฟังประโยคทดสอบ ถ้าต้องโหลดรุ่นนี้ก่อน อาจใช้เวลาถึงหนึ่งนาที",
                   "It is listening to a test sentence. If it has to load its model first, this may take up to a minute")
HEARD = ("ใช้ได้แล้ว ได้ยินประโยคทดสอบว่า “{0}” ใช้เวลา {1:.1f} วินาที", "It works. It heard the test sentence as “{0}”, in {1:.1f} seconds")
HEARD_NOTHING = ("ไม่ได้ยินอะไรในประโยคทดสอบ", "It heard nothing in the test sentence")
NO_THAI = ("รุ่นนี้ฟังภาษาไทยไม่ออก ได้ยินประโยคทดสอบว่า “{0}”", "This model does not know Thai: it heard the test sentence as “{0}”")
BUT_NO_THAI = ("ใช้ได้แล้ว แต่ฟังภาษาไทยไม่ออก ได้ยินประโยคทดสอบว่า “{0}”", "It works, but does not know Thai: it heard the test sentence as “{0}”")
TOO_SLOW = ("ช้าเกินไป ใช้ {1:.0f} วินาทีกับประโยคสั้น ๆ", "This is too slow: {1:.0f} seconds for a short sentence")
QUICKER = ("ใช้รุ่นที่เล็กกว่า หรือเครื่องที่มีการ์ดจอ", "Use a smaller model, or a computer with a graphics card")
RATHER_SLOW = ("ช้าไปหน่อยสำหรับการพูดคุย รุ่นที่เล็กกว่าหรือการ์ดจอช่วยได้", "That is slow for talking. A smaller model or a graphics card helps")
# The same two for a service on the internet, whose computers are not theirs to change.
QUICKER_FAR = ("อินเทอร์เน็ตอาจช้าอยู่ ลองใหม่อีกครั้ง", "The internet connection may be slow just now. Try again")
RATHER_SLOW_FAR = ("ช้าไปหน่อยสำหรับการพูดคุย อินเทอร์เน็ตอาจช้าอยู่", "That is slow for talking. The internet connection may be slow just now")
NO_OTHER = ("ที่นั่นไม่มีรุ่นอื่นให้เลือก ใช้ของคู่บินเองหรือเจ้าอื่นแทน", "There is no other model there. Use Khubin's own, or another service")
OURS_KNOWS_THAI = ("แต่ของคู่บินเองฟังภาษาไทยแม่นกว่ารุ่นนี้", "But Khubin's own hears Thai better than this model")
SMALL = re.compile(r"whisper.*(tiny|base|small|medium|turbo)", re.I)        # Thai with English names in it, 40 sentences: 16 to 32 wrong letters in 100, ours 8


def patience(seconds: float, took: float) -> float:
    """How long somebody waits for the words of so many seconds of speech: 2.5 s, and as long again as this service needs for them. It needed `took` for the test
    sentence, which is 1.8 s long; small models need twice as long for twice the sound. Nobody waits for more than 7.5 s: then ours count."""
    return min(MOST, LEAST + took * max(1.0, seconds / length(spoken())))


# ---------------------------------------------------------------- keys


def key_name(base: str) -> str:
    return f"speech {base}"


def key_for(base: str) -> tuple[str, str]:
    """(the key for this service, the id of the way to an AI whose key it is). "" when the speech has one of its own, or nobody has one. May take seconds."""
    if key := keys.read(key_name(base)):
        return key, ""
    ai, name = ("openai", "openai") if base == WHO["openai"].service.base else ("other", f"service {base}")
    return (key, ai) if (key := keys.read(name)) else ("", "")


# ---------------------------------------------------------------- connecting


async def connect(who: Who, given: Mapping[str, str], before: Mapping[str, str], thai: bool, tell: Tell) -> Taken:
    """given: address, key and model, as far as the person has typed them. before: what the settings remember. thai: that is what they speak.
    about has model, seconds (for the test sentence) and, for one with an address, that."""
    model = given.get("model", "").strip() or ("" if given.get("address") else before.get("model", "")) or next(iter(who.models), "")
    try:
        s = who.service or service_at(given.get("address") or before.get("address", ""))
    except ServiceError as e:
        return Taken(False, *NO_ADDRESS, e.code)
    typed = tidy(given.get("key", ""))
    if typed and (who.service or s in KNOWN.values()) and (wrong := of_another(typed, s.name)):
        return wrong
    if not (typed and model):                           # before the store of keys is asked: that may take its time
        tell(Step(("กำลังต่อกับ " + s.name, "Connecting to " + s.name)))
    key = typed or (await asyncio.to_thread(key_for, s.base))[0]
    if s.needs_key and not key:
        return refused(ServiceError("no_key", "", "no_key").worded(s, "", WORDS))
    line = Line(s, model)
    try:
        if not model:
            there = await once_allowed(lambda: _ready(line, lambda: line.models(key), LIST_AT_HOME if line.at_home else LIST), tell)
            if len(there) > 1:
                return Taken(False, CHOOSE, code="model", choices=there)
            line.model = there[0] if there else ""      # some programs have no list, and only one model
        tell(Step(LISTENS_AT_HOME if line.at_home else LISTENS))
        taken = judged(line.model, *await once_allowed(lambda: _time(line, key), tell), thai, line.at_home)
        if not taken.kept and taken.fix != QUICKER_FAR:
            taken.choices = await _others(who, line, key)
            taken.fix = taken.fix if taken.choices or taken.fix != ANOTHER else NO_OTHER
    except ServiceError as e:
        taken = refused(e)
        if e.about in ("request", "model", "deaf") and not line.model:
            taken.says, taken.fix = NO_MODEL            # its list is empty, or nobody in it hears
        elif e.about in ("model", "deaf", "privacy", "verify"):
            taken.choices = await _others(who, line, key)
            if who.service and not taken.choices and taken.fix == ANOTHER:       # with an address of their own they may know another one by name
                taken.fix = NO_OTHER
        elif e.about == "address" and line.at_home and urlsplit(s.base).port == 1234:
            taken.fix = LM_STUDIO
        elif e.about == "loading":
            taken.fix = WHEN_LOADED
        elif e.about == "not_running" and not urlsplit(s.base).port:
            taken.fix = NO_PORT
        elif e.about == "not_running" and not is_here(s.base):
            taken.fix = LET_US_IN                       # by themselves most programs, and the firewall of Windows, answer only their own computer
        elif e.about == "line":
            taken.fix = WORDS["address"][1] if line.at_home else ONLINE
        elif e.about in ("rate", "server", "slow"):     # while they talk nobody has to do anything about it, but here nothing goes on by itself
            taken.fix = LATER
        elif e.about == "request":                      # nobody has seen what they say to a right key, see docs/RELEASE.md
            taken.fix = TELL_US
        if e.about in KEEPS_THE_KEY:
            taken.about = {"model": line.model}         # nobody has to type it again
    finally:
        await line.close()
    if taken.about:
        name = key_name(line.service.base)
        taken.about |= {} if who.service else {"address": line.service.base}
        if typed and (taken.kept or not await asyncio.to_thread(keys.read, name)):          # one that has not worked yet takes the place of no other
            if not await asyncio.to_thread(keys.keep, name, typed) and taken.kept:
                taken.says, taken.fix = NOT_SAVED, ""
    return taken


def judged(model: str, text: str, took: float, thai: bool, home: bool = True) -> Taken:
    """What the test sentence tells of a model: does it know Thai, and can anybody wait for it? Not whether it is good. home: on a computer of theirs."""
    def says(both: Both) -> Both:
        return both[0].format(text[:60], took), both[1].format(text[:60], took)
    if not text:
        return Taken(False, HEARD_NOTHING, ANOTHER, "unknown")
    if took > MOST - LEAST:
        return Taken(False, says(TOO_SLOW), QUICKER if home else QUICKER_FAR, "unknown")
    knows = alike(text) >= ENOUGH
    if thai and not knows:                              # whoever speaks something else may want it all the same
        return Taken(False, says(NO_THAI), ANOTHER, "unknown")
    advice = (RATHER_SLOW if home else RATHER_SLOW_FAR) if took > SLOW else OURS_KNOWS_THAI if thai and SMALL.search(model) else ""
    return Taken(True, says(HEARD if knows else BUT_NO_THAI), advice, about={"model": model, "seconds": round(took, 2)})


async def _others(who: Who, line: Line, key: str) -> list[str]:
    """What else they can choose there, first what sounds like it."""
    there = list(who.models)
    if not there:
        with suppress(ServiceError):
            there = await within(LIST, line.models(key), line)
    return sorted((m for m in there if m != line.model), key=lambda m: (line.model.lower() not in m.lower(), m))


async def _time(line: Line, key: str) -> tuple[str, float]:
    """What it hears in the test sentence, and how long that takes when the line is open and the model loaded, as between two sentences."""
    await awake(line, key)
    t = time.monotonic()
    text, _ = await within(TRY_AT_HOME if line.at_home else TRY, line.transcribe(spoken(), key, thai=True), line)
    return text, max(0.1, time.monotonic() - t)         # "in 0.0 seconds" is what nobody would believe


async def awake(line: Line, key: str) -> None:
    """Until it has answered once, with as little as possible."""
    await _ready(line, lambda: line.transcribe(begun(), key, thai=True), TRY_AT_HOME if line.at_home else TRY)


async def _ready(line: Line, work: Callable[[], Awaitable[T]], seconds: float) -> T:
    """What somebody answers who may still be loading a model. When that takes too long the person hears that, and not that it is slow."""
    loads: ServiceError | None = None

    async def go_on() -> T:
        nonlocal loads
        while True:
            try:
                return await work()
            except ServiceError as e:
                if e.about != "loading":
                    raise
                loads = e
            await asyncio.sleep(1)
    try:
        return await within(seconds, go_on(), line)
    except ServiceError as e:
        raise loads if loads and e.about == "slow" else e


async def within(seconds: float, work: Awaitable[T], line: Line) -> T:
    try:
        async with asyncio.timeout(seconds):
            return await work
    except TimeoutError:
        raise ServiceError("network", "", "slow").worded(line.service, line.model, WORDS) from None


# ---------------------------------------------------------------- on this computer


# Where such programs listen when nobody has changed it, as they were tried or by their manuals.
PORTS = {11434: "Ollama", 9931: "llama.cpp", 13305: "Lemonade", 8080: "", 8000: "", 9000: "", 5092: "", 5001: ""}


async def nearby() -> list[tuple[str, str, str]]:
    """What runs on this computer already and is sure to turn speech into words: (address, program, model). No other computer is asked."""
    async def at(port: int, program: str) -> list[tuple[str, str, str]]:
        line = Line(service_at(f"127.0.0.1:{port}"), hurry=0.4)
        try:
            return [(line.service.base, program or f"localhost:{port}", m) for m in await within(LEAST, line.models(sure=True), line)]
        except ServiceError:
            return []
        finally:
            await line.close()
    return [o for found in await asyncio.gather(*(at(*p) for p in PORTS.items())) for o in found]
