"""A model on the person's own computer: no key, no account, and no picture of the screen leaves it. An experiment: the small model that fits
there did 11 to 13 of 20 very short tasks. Either it runs in Ollama, LM Studio or the like already, or we fetch llama.cpp and a model."""
from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Any, Callable, ClassVar, Mapping

from ... import host
from ..brain import Both, Brain, BrainError, Check, Usage
from ..prompt import own_wishes, picture_size
from . import local_programs as programs
from . import look_test
from .keys import on_a_desk  # noqa: F401  (the bench asks the file of a brain for it)
from .local_brain import NOT_THERE, LocalBrain, Place
from .local_programs import CHOICES, LocalError, Own, Progress
from .way import GONE, Step, Taken, Tell, Way, refused

log = logging.getLogger("khubin")
MODEL = CHOICES["small"]
TO_FETCH = {"ollama": "qwen3.5:4b", "lmstudio": "qwen/qwen3.5-4b", "llamacpp": "ggml-org/Qwen3.5-4B-GGUF:Q4_K_M"}       # the same model, as others call it
QUICK, SLOW = 2.0, 6.0              # seconds until the first step

FETCHING = ("กำลังดาวน์โหลดโมเดล", "Fetching the model")
STARTING = ("กำลังเตรียมโมเดล ครั้งแรกอาจใช้เวลาครึ่งนาที", "Getting the model ready. The first time this may take half a minute")
LOOKING = ("กำลังจับเวลากับภาพทดสอบหนึ่งภาพ", "Timing it with one test picture")
NOT_FETCHED = ("ยังไม่ได้ดาวน์โหลดโมเดล", "The model has not been fetched yet"), ("กดเชื่อมต่อในการตั้งค่า", "Press Connect in Settings")
WORDS: dict[str, tuple[Both, Both | None]] = {
    "no_build": (("ไม่มีโปรแกรมรันโมเดลสำหรับเครื่องแบบนี้", "There is no program that runs a model on this kind of computer"), None),
    "no_room": (("พื้นที่ดิสก์ไม่พอ", "The disk is too full"), ("ต้องมีที่ว่างราว 4 GB", "About 4 GB have to be free")),
    "no_memory": (("หน่วยความจำของการ์ดจอไม่พอ", "The graphics card has not enough free memory"), ("ปิดเกมหรือโมเดลอื่นก่อน แล้วลองใหม่", "Close games and other models, then try again")),
    "network": (("ดาวน์โหลดไม่สำเร็จ", "It could not be fetched"), ("ลองใหม่ได้เลย จะทำต่อจากที่ค้างไว้", "Try again: it goes on where it stopped")),
    "damaged": (("ไฟล์ที่ดาวน์โหลดไม่สมบูรณ์", "The file that came is damaged"), ("ลองใหม่อีกครั้ง", "Please try again")),
    "blocked": (("ระบบไม่ให้โปรแกรมรันโมเดลเริ่มทำงาน", "The system does not let the program start that runs the model"),
                ("ใช้ Ollama หรือ LM Studio แทนได้ เปิดโปรแกรมนั้น แล้วเชื่อมต่อใหม่", "Use Ollama or LM Studio instead: start it, then connect again")),
    "crashed": (("โปรแกรมรันโมเดลหยุดทำงาน", "The program that runs the model has ended"), ("ลองใหม่อีกครั้ง", "Please try again")),
    "slow": (("โมเดลยังไม่พร้อม ใช้เวลานานเกินไป", "The model took too long to get ready"), ("ลองใหม่อีกครั้ง", "Please try again")),
    "refused": (("โปรแกรมนั้นดาวน์โหลดโมเดลไม่ได้", "That program could not fetch the model"), ("ดาวน์โหลดในโปรแกรมนั้นเอง แล้วเชื่อมต่อใหม่", "Fetch it there yourself, then connect again")),
}


def _as_brain(e: LocalError) -> BrainError:
    says, fix = WORDS[e.code]
    return BrainError("unknown", f"{e.code}: {e}", says=says, fix=fix, final=True)


class LocalModel(LocalBrain):
    """As the program makes it."""
    where: ClassVar[Place | None] = None            # None: our own llama.cpp, whose address is new every time
    models: ClassVar[Mapping[str, str]] = {"standard": f"{MODEL.title} (llama.cpp)"}

    def __init__(self, system: str, model: str = "standard", *, on_usage: Callable[[Usage], None] | None = None):
        super().__init__(self.where or Place("llamacpp", "", MODEL.id), system=host.PROMPT["desktop"].split()[0], wants=own_wishes(system), size=picture_size(system),
                         on_usage=on_usage)

    async def start(self) -> None:
        if self.where is None:
            self.place = await WAY.run()
        await super().start()

    @property
    def healthy(self) -> bool:
        return super().healthy and (self.where is not None or WAY.runs_at(self.place))      # else Mind makes a new one, and that starts it again

    async def _ended(self) -> bool:
        """The line of a program that dies breaks a moment before the system tells us of its end. Until then the next question would go to it too."""
        if self.where is None:
            await WAY.own.ended(1.0)
        return not self.healthy

    async def _revive(self) -> bool:
        if self.where is not None or not await self._ended():
            return False
        self.place = await WAY.run()                    # not left to Mind, which waits 12 s for a second conversation: loading may take longer
        old, self._http = self._http, self._line()
        if old:
            await old.close()
        return True

    @classmethod
    def check(cls) -> list[Check]:
        if cls.where is None:
            return [Check(True, f"มีโมเดล {MODEL.title} ในเครื่องนี้", f"The model {MODEL.title} is on this computer")] if WAY.own.is_here(MODEL) else \
                [Check(False, *NOT_FETCHED[0], NOT_FETCHED[1])]
        with ThreadPoolExecutor(1) as aside:        # whoever asks may be running an event loop already
            r = aside.submit(lambda: asyncio.run(programs.look(cls.where.base))).result()
        if r and any(m.id == cls.where.model for m in r.models):
            return [Check(True, f"{r.title} มีโมเดล {cls.where.model}", f"{r.title} has the model {cls.where.model}")]
        return [Check(False, *NOT_THERE[0], NOT_THERE[1])]


@lru_cache(32)
def _brain(kind: str, address: str, model: str) -> type[LocalModel]:
    if not address:
        return LocalModel
    return type("LocalModel", (LocalModel,), {"where": Place(kind, address, model), "models": {"standard": f"{model} ({kind})"}, "__module__": __name__})


class Local(Way):
    id, name, maker, takes = "local", ("โมเดลในเครื่องนี้ (ทดลอง)", "A model on this computer (experimental)"), "Qwen", "nothing"
    costs = ("ฟรี ไม่ต้องมีคีย์หรือบัญชี เหมาะกับงานสั้นทีละขั้น เช่น เปิดหน้า กดปุ่ม กรอกช่องเดียว ในการทดสอบทำได้ราวครึ่งหนึ่งกว่า ๆ ของงานสั้น 20 งาน "
             "เข้าใจภาษาอังกฤษดีกว่าภาษาไทย ต้องใช้พื้นที่ 3.4 GB และการ์ดจอที่มีหน่วยความจำว่าง 4.5 GB หรือ Mac ที่มีแรม 16 GB",
             "Free, without key or account. Good for one small step at a time: open something, press a button, fill in a field. In our test it managed a little more than half "
             "of 20 such tasks, and it understands English better than Thai. Needs 3.4 GB of disk and a graphics card with 4.5 GB free, or a Mac with 16 GB")
    privacy = ("ภาพหน้าจอไม่ออกจากเครื่องนี้", "The pictures of your screen stay on this computer")

    def __init__(self) -> None:
        super().__init__()
        self._own: Own | None = None
        self._starting: tuple[object, asyncio.Lock] | None = None

    @property
    def own(self) -> Own:
        folder = host.models_dir() / "llama"
        if self._own is None or self._own.folder != folder:
            self._own = Own(folder, on_exit=lambda words: log.warning("the model on this computer has ended"))
        return self._own

    async def run(self) -> Place:
        """Where our own llama.cpp answers. Starts it when it does not run."""
        loop = asyncio.get_running_loop()
        if self._starting is None or self._starting[0] is not loop:
            self._starting = loop, asyncio.Lock()
        async with self._starting[1]:
            own = self.own
            if not (own.running and own.endpoint):
                if not own.is_here(MODEL):
                    raise BrainError("no_key", "the model is not here", says=NOT_FETCHED[0], fix=NOT_FETCHED[1])
                try:
                    here = await own.start(MODEL)
                except LocalError as e:
                    raise _as_brain(e) from e
                log.info("a model runs on this computer, on %s", here.device or "the processor")
            return Place("llamacpp", own.endpoint.base, own.endpoint.model, own.endpoint.key)

    def runs_at(self, place: Place) -> bool:
        return self.own.running and self.own.endpoint is not None and self.own.endpoint.base == place.base

    def brain(self, about: Mapping[str, Any]) -> type[Brain]:
        return _brain(str(about.get("kind") or "other"), str(about.get("address") or ""), str(about.get("model") or ""))

    def connected(self, about: Mapping[str, Any]) -> bool:
        return bool(about.get("model")) if about.get("address") else self.own.is_here(MODEL)

    async def offers(self) -> list[dict[str, Any]]:
        return [{"address": r.base, "name": r.title, "models": [m.id for m in r.seeing()]} for r in await programs.find()]

    async def connect(self, given: Mapping[str, str], tell: Tell) -> Taken:
        """given: nothing for our own, which is fetched first; or the address of a program that runs already, and one of its models. One that it
        does not have is fetched by it."""
        def fetched(p: Progress) -> None:
            tell(Step(FETCHING, p.share))

        about: dict[str, Any] = {"kind": "", "address": "", "model": ""}
        ran, taken = self.own.running, None
        try:
            if address := given.get("address", "").strip():
                if not programs.is_here(address) or not (r := await programs.look(address)):
                    return Taken(False, *NOT_THERE, code="network")
                there, model = [m.id for m in r.seeing()], given.get("model", "").strip()
                if not model:
                    return Taken(False, ("เลือกโมเดล", "Choose a model"), code="model", choices=there or [TO_FETCH[r.kind]] if r.kind in TO_FETCH else there)
                if not any(m.id == model for m in r.models):
                    model = await programs.pull(r, model, fetched)
                    r = await programs.look(address) or r
                if any(m.id == model and m.away for m in r.models):         # it looks like every other one in Ollama
                    return Taken(False, ("โมเดลนี้รันบนเซิร์ฟเวอร์ของคนอื่น ภาพหน้าจอจะออกจากเครื่องนี้", "This model runs on somebody's server: the pictures of your screen would leave this computer"),
                                 ("เลือกโมเดลอื่น", "Choose another model"), "unknown")
                about = {"kind": r.kind, "address": r.base, "model": model}
            else:
                await self.own.fetch(MODEL, fetched)
            tell(Step(STARTING))
            taken = await self._try(about, tell)
        except LocalError as e:
            taken = refused(_as_brain(e))
        except BrainError as e:
            taken = refused(e)
        finally:
            if not ran and not (taken and taken.kept):          # also when they have given up: it holds 4 GB of memory
                await self.close()
        return taken

    async def _try(self, about: dict[str, Any], tell: Tell) -> Taken:
        """The name of a computer does not tell how quick it is: time one picture."""
        jpeg, spots = look_test.draw()
        b = self.brain(about)("")
        try:
            await b.start()
            tell(Step(LOOKING))
            answer = "".join([piece async for piece in b.ask(f'REQUEST (typed): click the button "{next(iter(spots))}"', [jpeg])])
            seconds = b.seconds.get("line") or b.seconds.get("first") or 0.0        # type: ignore[attr-defined]
        finally:
            await b.close()
        if not answer.startswith("click "):
            return Taken(False, ("โมเดลนี้กดปุ่มบนภาพทดสอบไม่ได้", "This model could not press a button on the test picture"),
                         ("เลือกโมเดลอื่นที่ดูภาพได้", "Choose another one that can see pictures"), "unknown")
        words = (f"ใช้ได้แล้ว ใช้เวลาราว {seconds:.1f} วินาทีต่อหนึ่งขั้น", f"It works, and needs about {seconds:.1f} seconds for every step")
        advice = ("เครื่องนี้ช้าสำหรับงานแบบนี้", "This computer is slow for this") if QUICK < seconds <= SLOW else \
            ("วิธีเชื่อมต่อ AI แบบอื่นจะเร็วกว่ามาก", "Another way to an AI will be much quicker") if seconds > SLOW else ""
        return Taken(True, words, advice, about=about)

    async def disconnect(self, about: Mapping[str, Any]) -> Taken:
        """What we have fetched goes too: it takes 3.4 GB, and can be fetched again."""
        await self.close()
        if not about.get("address"):
            await asyncio.to_thread(self.own.remove, MODEL)
        return Taken(False, GONE)

    async def close(self) -> None:
        if self._own:
            await self._own.stop()


WAY = Local()
