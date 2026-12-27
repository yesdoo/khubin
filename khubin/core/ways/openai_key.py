"""OpenAI with the person's own API key. `KeyBrain` is also what every other service of this kind uses (other.py)."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Any, AsyncIterator, Callable, ClassVar, Mapping, Sequence

from ..brain import Brain, BrainError, Check, Usage
from ..prompt import picture_size
from . import keys
from .grid import Grid, in_pixels
from .keys import on_a_desk  # noqa: F401  (the bench asks the file of a brain for it)
from .net import tidy
from .openai_protocol import OPENAI, PROFILES, OpenAIBrain, Profile, Service, ServiceError, check
from .way import ASKING, GONE, GOOD, NOT_SAVED, Step, Taken, Tell, Way, of_another, refused

GIVE_UP = 45.0                                  # as in mind.py
TRY = Profile("gpt-6.1-terra", "none")          # who answers the question that tries a key: it costs a thousandth of a cent


class KeyBrain(OpenAIBrain):
    """One service. Not used itself: what stands here without a value is filled in by `for_service`."""
    service_used: ClassVar[Service]
    way: ClassVar[Way]
    secret: ClassVar[str]                       # the name of the key in the key store
    profiles: ClassVar[Mapping[str, Profile]]
    models: ClassVar[Mapping[str, str]]         # for the settings, the log and the doctor
    on_grid: ClassVar[bool]                     # it points from 0 to 1000 across and down, and not in pixels

    most_tokens = 40_000                        # begin anew then: every turn pays for the whole conversation

    def __init__(self, system: str, model: str = "standard", *, on_usage: Callable[[Usage], None] | None = None) -> None:
        p = self.profiles[model]
        self._grid = Grid(picture_size(system)) if self.on_grid else None
        self._key, self._mine = "", object()
        super().__init__(self._grid.system(system) if self._grid else system, p.model, self._the_key, service=self.service_used, effort=p.effort, tier=p.tier,
                         on_usage=on_usage, purse=self.way.purse)
        self.second_ask = p.second_ask          # for Mind: who thinks longer must not be taken for silent
        self.give_up = max(GIVE_UP, p.second_ask)

    async def _the_key(self) -> str:
        if not self._key:
            self._key = await asyncio.to_thread(keys.read, self.secret)
        if not self._key and self.service.needs_key:
            raise ServiceError("no_key", "no key has been entered", "no_key")
        return self._key

    async def start(self) -> None:
        try:
            await self._the_key()
        except ServiceError as e:
            raise e.worded(self.service, self.model)
        await super().start()

    async def ask(self, text: str, pictures: Sequence[bytes] = ()) -> AsyncIterator[str]:
        mine = self._mine = object()
        answer = super().ask(self._grid.message(text) if self._grid else text, pictures)
        lines = in_pixels(answer, self._grid, lambda: self._mine is mine) if self._grid else answer
        try:
            async for piece in lines:
                yield piece
        except BrainError as e:
            if e.code in ("bad_key", "no_key"):
                self._key = ""                  # they may have entered another one when they press "try again"
            raise
        finally:
            if self._grid:
                await lines.aclose()            # type: ignore[attr-defined]
            await answer.aclose()               # type: ignore[attr-defined]

    async def interrupt(self) -> None:
        self._mine = object()
        await super().interrupt()

    @classmethod
    def check(cls) -> list[Check]:
        """Costs nothing."""
        s = cls.service_used
        key = keys.read(cls.secret)
        if s.needs_key and not key:
            return [_line(ServiceError("no_key", "", "no_key").worded(s))]
        try:
            with ThreadPoolExecutor(1) as aside:            # whoever asks may be running an event loop already
                there = aside.submit(lambda: asyncio.run(check(s, key))).result()
        except ServiceError as e:
            return [_line(e)]
        lines = [Check(True, f"ต่อกับ {s.name} ได้", f"Reaches {s.name}")]
        for model in dict.fromkeys(p.model for p in cls.profiles.values()):
            if there and model not in there:
                lines.append(_line(ServiceError("unknown", "", "model").worded(s, model)))
        if s.needs_key:                         # nobody can ask for that without paying
            lines.append(Check(None, "เครดิตเหลือหรือไม่ จะรู้เมื่อสั่งงานครั้งแรก", "Whether there is credit left shows with the first request"))
        return lines


def _line(e: ServiceError) -> Check:
    th, en = e.says or (("ต่ออินเทอร์เน็ตไม่ได้", "No connection to the service") if e.code == "network" else (str(e), str(e)))
    return Check(False, th, en, e.fix or "")


def _name(p: Profile) -> str:
    return " ".join(x for x in (p.model, p.effort, p.tier if p.tier != "default" else "") if x)


def for_service(name: str, module: str, way: Way, service: Service, secret: str, profiles: Mapping[str, Profile], on_grid: bool = False) -> type[KeyBrain]:
    return type(name, (KeyBrain,), {"service_used": service, "way": way, "secret": secret, "profiles": profiles, "on_grid": on_grid,
                                    "models": {k: _name(p) for k, p in profiles.items()}, "__module__": module})


KEEPS_THE_KEY = {"credit", "budget", "own_budget", "rate", "server"}        # the key is good all the same: they need not paste it again


class OpenAI(Way):
    id, name, maker, takes = "openai", ("คีย์ของ OpenAI", "OpenAI key"), "OpenAI", "key"
    paid = True
    page = "https://platform.openai.com/api-keys"
    costs = ("จ่ายตรงกับ OpenAI ราว 1 บาทต่องานหรือน้อยกว่า เติมขั้นต่ำ 5 ดอลลาร์ และควรปิด auto-reload",
             "You pay OpenAI directly, about 1 to 3 US cents a request. The least is 5 dollars; switch off auto-reload")
    privacy = ("ภาพหน้าจอส่งตรงถึง OpenAI ไม่นำไปฝึก AI แต่อาจเก็บไว้ไม่เกิน 30 วันเพื่อตรวจการใช้งานผิดกฎ",
               "Pictures of the screen go straight to OpenAI. They are not used for training, but may be kept for up to 30 days to look for abuse")

    def brain(self, about: Mapping[str, Any]) -> type[Brain]:
        return OpenAIKey

    def connected(self, about: Mapping[str, Any]) -> bool:
        return bool(keys.read(OpenAIKey.secret))

    async def connect(self, given: Mapping[str, str], tell: Tell) -> Taken:
        key, service = tidy(given.get("key", "")), OpenAIKey.service_used
        if not key:
            return refused(ServiceError("no_key", "", "no_key").worded(service))
        if wrong := of_another(key, service.name):
            return wrong
        tell(Step(ASKING))
        trouble = None
        try:
            await check(service, key)
            await one_question(OpenAIBrain("Answer with one word.", TRY.model, key, service=service, effort=TRY.effort, tier=TRY.tier, warm_up=False, purse=self.purse))
        except ServiceError as e:
            trouble = e
            if e.about not in KEEPS_THE_KEY:
                return refused(e)
        saved = await asyncio.to_thread(keys.keep, OpenAIKey.secret, key)
        return refused(trouble, kept=True) if trouble else Taken(True, GOOD if saved else NOT_SAVED)

    async def disconnect(self, about: Mapping[str, Any]) -> Taken:
        await asyncio.to_thread(keys.forget, OpenAIKey.secret)
        return Taken(False, GONE)


async def one_question(b: Any) -> str:
    """Nothing else tells whether there is money behind a key."""
    try:
        await b.start()
        return "".join([piece async for piece in b.ask("Is this key good?")])
    finally:
        await b.close()


WAY = OpenAI()
OpenAIKey = for_service("OpenAIKey", __name__, WAY, OPENAI, "openai", PROFILES)
