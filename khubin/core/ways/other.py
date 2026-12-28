"""Any other service that speaks OpenAI's protocol: an address, a key where one is needed, and the name of a model. Also a server in the person's
own network. Nobody knows beforehand whether such a model finds small buttons, and how it counts places: look_test.py finds out."""
from __future__ import annotations

import asyncio
import re
from functools import lru_cache
from typing import Any, Mapping

from ..brain import Brain, BrainError
from ..prompt import system_prompt
from . import keys, look_test
from .keys import on_a_desk  # noqa: F401  (the bench asks the file of a brain for it)
from .net import tidy
from .openai_key import KEEPS_THE_KEY, KeyBrain, for_service
from .openai_protocol import KNOWN, MOST_MODELS, Profile, ServiceError, listed, service_for
from .way import GONE, GOOD, NOT_SAVED, Step, Taken, Tell, Way, of_another, once_allowed, refused

# These have learned to point from 0 to 1000 across and down. Qwen2.5 counts in pixels.
COUNTS_TO_1000 = re.compile(r"qwen-?3|qwen-?4|internvl|ui-?venus|gui-?owl|holo-?\d|gemini|gemma-?[34]|deepseek", re.I)
LOOKING = ("กำลังให้ลองกดปุ่มเล็ก 12 ปุ่มบนภาพทดสอบ", "It is trying to find 12 small buttons on a test picture")
OF_THE_MODEL = {"model", "pictures", "privacy", "verify", "request", "size"}        # what another model of the same service may put right


@lru_cache(32)
def _brain(address: str, model: str, on_grid: bool) -> type[KeyBrain]:
    s = service_for(address)
    return for_service("OtherService", __name__, WAY, s, f"service {s.base}", {"standard": Profile(model, "", "", s.second_ask)}, on_grid)


class Other(Way):
    id, name, maker, takes = "other", ("บริการอื่น", "Another service"), "", "address"
    paid = True
    costs = ("แล้วแต่บริการ เช่น OpenRouter, Groq, Mistral, xAI หรือเซิร์ฟเวอร์ของคุณเอง", "Depends on the service: OpenRouter, Groq, Mistral, xAI and others, or a server of your own")
    privacy = ("ภาพหน้าจอส่งตรงถึงบริการที่คุณใส่ที่อยู่ไว้ ดูเงื่อนไขของบริการนั้นว่าเก็บหรือนำไปใช้ต่อหรือไม่",
               "Pictures of the screen go straight to the service whose address you enter. Its own terms say whether it keeps or uses them")

    def brain(self, about: Mapping[str, Any]) -> type[Brain]:
        address, model = str(about.get("address") or ""), str(about.get("model") or "")
        try:
            if not address or not model:
                raise BrainError("no_key", "no address or no model")
            return _brain(address, model, bool(about.get("grid", COUNTS_TO_1000.search(model))))
        except ServiceError as e:
            raise BrainError("no_key", str(e), says=("ที่อยู่ของบริการนี้ใช้ไม่ได้", "The address of this service does not work"), final=True) from None

    def connected(self, about: Mapping[str, Any]) -> bool:
        try:
            make = self.brain(about)
        except BrainError:
            return False
        return not make.service_used.needs_key or bool(keys.read(make.secret))      # type: ignore[attr-defined]

    async def connect(self, given: Mapping[str, str], tell: Tell) -> Taken:
        key, model = tidy(given.get("key", "")), given.get("model", "").strip()
        try:
            s = service_for(given.get("address", ""))
        except ServiceError as e:
            return Taken(False, ("นี่ไม่ใช่ที่อยู่ที่ใช้ได้", "This is no address that can be used"),
                         ("ต้องขึ้นต้นด้วย https:// และมักลงท้ายด้วย /v1", "It has to begin with https:// and mostly ends in /v1"), e.code)
        secret = f"service {s.base}"
        key = key or await asyncio.to_thread(keys.read, secret)
        if s.needs_key and not key:
            return refused(ServiceError("no_key", "", "no_key").worded(s))
        if s in KNOWN.values() and (wrong := of_another(key, s.name)):
            return wrong
        about = {"address": s.base, "model": model, "grid": bool(COUNTS_TO_1000.search(model))}
        tell(Step(("กำลังต่อกับ " + s.name, "Connecting to " + s.name)))
        try:
            there = await once_allowed(lambda: listed(s, key), tell)
        except ServiceError as e:                       # a server at home may want a key too, and has refused none when nobody has typed one
            return refused(e if key or e.about != "key" else ServiceError("no_key", "", "no_key").worded(s))
        # those that can see; first the ones that have in their name what was typed
        others = sorted((m for m, sees in there.items() if sees and m != model), key=lambda m: (model.lower() not in m.lower(), m))[:MOST_MODELS]
        if not model:
            return Taken(False, ("เลือกรุ่นที่จะใช้", "Choose a model"), code="model", choices=others)
        before = await asyncio.to_thread(keys.read, secret)
        saved = await asyncio.to_thread(keys.keep, secret, key) if key else True
        kept = False
        try:
            tell(Step(LOOKING))
            t, about["grid"] = await self._try(about)
            kept, t.choices = t.kept, [] if t.kept else others
        except ServiceError as e:
            if e.about in ("request", "address") and there and not there.get(model):        # nobody knows these words, but its own list explains them
                e = ServiceError(e.code, str(e), "pictures" if model in there else "model").worded(s, model)
            t = refused(e, kept=e.about in KEEPS_THE_KEY - {"server", "rate"})
            kept, t.choices = t.kept, others if e.about in OF_THE_MODEL else []
        except BrainError as e:
            t = refused(e)
        finally:
            if not kept and key != before:      # also when they have given up
                await asyncio.shield(asyncio.to_thread(keys.keep, secret, before) if before else asyncio.to_thread(keys.forget, secret))
        t.about = about
        return Taken(True, NOT_SAVED, about=about) if kept and not saved and not t.code else t

    async def _try(self, about: dict[str, Any]) -> tuple[Taken, bool]:
        """Does it write our lines, does it find small buttons, and in which numbers does it point? A model may count differently once it is told
        differently, so when it does not count as we thought it is asked once more."""
        grid = about["grid"]
        for again in (True, False):
            b = _brain(about["address"], about["model"], grid)(system_prompt(look_test.SIZE))
            try:
                await b.start()
                v = await look_test.check(b.ask)
            finally:
                await b.close()
            if v.good or not again or not v.other_way:
                break
            grid = not grid
        return (Taken(True, GOOD) if v.good else Taken(False, v.says, ("เลือกรุ่นอื่น", "Choose another model"), "unknown")), grid

    async def disconnect(self, about: Mapping[str, Any]) -> Taken:
        if address := about.get("address"):
            await asyncio.to_thread(keys.forget, f"service {address}")
        return Taken(False, GONE)


WAY = Other()
