"""What the settings can ask of a way to an AI."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, ClassVar, Mapping, TypeVar

from ... import host
from ..brain import Both, Brain, BrainError
from ..texts import TEXTS
from .purse import Purse


@dataclass(frozen=True)
class Step:
    """How far a connection has come."""
    says: Both
    share: float | None = None          # 0..1, when something is being fetched
    address: str = ""                   # to be opened in a browser, on this computer or another


@dataclass
class Taken:
    """What has become of a key, a sign-in or an address."""
    kept: bool                          # it is in use from now on
    says: Both                          # one sentence for the person
    fix: Both | str = ""                # what they can do about it
    code: str = ""                      # "" when all is well, or as in BrainError
    about: dict[str, Any] = field(default_factory=dict)         # what the settings have to remember of it. Never a key
    choices: list[str] = field(default_factory=list)            # models: one of them has to be chosen before it can go on


@dataclass(frozen=True)
class Consent:
    """What the person has to agree to before the first picture of their screen goes out."""
    id: str
    says: Both


T = TypeVar("T")
Tell = Callable[[Step], None]
THEY_DECIDE, AGAIN = 120.0, 1.0         # seconds that a person has for a question of macOS or a way through its settings, and between two tries
ASKING: Both = ("กำลังลองถามหนึ่งคำถาม", "Asking one question to try it")


class Way:
    """One way to an AI: its name, what it costs, connecting it and the class that talks to it.

    about: what the settings remember of it, a small dict: address, model, budget, and what `connect` has found out.
    """
    id: ClassVar[str]
    name: ClassVar[Both]                # as the person knows it
    maker: ClassVar[str]
    takes: ClassVar[str]                # what connecting needs: key | sign_in | address (with a key and a model) | nothing
    costs: ClassVar[Both]
    privacy: ClassVar[Both]             # where the pictures go and how long they stay
    page: ClassVar[str] = ""            # where a key is made
    paid: ClassVar[bool] = False        # by the request: there are a purse and a budget

    def __init__(self) -> None:
        self._purse: Purse | None = None

    @property
    def purse(self) -> Purse | None:
        """What it has cost, shared by all of its conversations. purse.budget: dollars a month after which we stop."""
        path = host.state_dir() / f"spent-{self.id}.json"
        if self.paid and (self._purse is None or self._purse.path != path):
            self._purse = Purse(path, self._purse.budget if self._purse else 0.0)
        return self._purse

    def brain(self, about: Mapping[str, Any]) -> type[Brain]:
        raise NotImplementedError

    def connected(self, about: Mapping[str, Any]) -> bool:
        """May take seconds: it may have to look into the store of keys."""
        raise NotImplementedError

    def consent(self, about: Mapping[str, Any], mode: str) -> Consent | None:
        """mode: standard | careful | light, as chosen in the settings."""
        return None

    async def offers(self) -> list[dict[str, Any]]:
        """What is there already and could be connected: [{address, name, models}]."""
        return []

    async def connect(self, given: Mapping[str, str], tell: Tell) -> Taken:
        """given: key, address, model, as far as the person has typed them. Tries it with a real question before it is kept. Cancel it to give up."""
        raise NotImplementedError

    async def disconnect(self, about: Mapping[str, Any]) -> Taken:
        """Forget the key or the sign-in on this computer."""
        raise NotImplementedError

    async def close(self) -> None:
        """Nobody uses it any more: hang up, and end what runs for it. It can be used again afterwards."""


def refused(e: BrainError, kept: bool = False, **about: Any) -> Taken:
    """What an error means for whoever is connecting."""
    code = e.code if e.code in TEXTS else "unknown"
    return Taken(kept, e.says or TEXTS[code], e.fix or ("" if e.code == "limit" else TEXTS.get(code + "_sub", "")), e.code, about)


async def once_allowed(work: Callable[[], Awaitable[T]], tell: Tell) -> T:
    """For what may be on another computer in the local network. macOS asks the person at the first try, and refuses that one and all others until they have
    said yes, there or in its settings. So go on trying: then nobody has to press our button again. Until then it does not find a name any more either."""
    refused, end = None, time.monotonic() + THEY_DECIDE
    while True:
        try:
            return await work()
        except BrainError as e:
            about = getattr(e, "about", "")
            refused = e if about == "lan" else refused
            if not refused or about not in ("lan", "name"):
                raise
            if time.monotonic() > end:
                raise refused from None
        tell(Step((f"{refused.says[0]} {refused.fix[0]}", f"{refused.says[1]}. {refused.fix[1]}")))
        await asyncio.sleep(AGAIN)


GOOD: Both = ("ใช้ได้แล้ว", "It works")
NOT_SAVED: Both = ("ใช้ได้แล้ว แต่บันทึกไม่ได้ ดูว่าดิสก์เต็มหรือไม่", "It works, but could not be saved. Is the disk full?")
GONE: Both = ("เลิกเชื่อมต่อแล้ว", "Disconnected")
NOT_GONE: Both = ("เลิกเชื่อมต่อแล้ว แต่ลบคีย์ออกจากเครื่องนี้ไม่ได้", "Disconnected, but the key could not be deleted from this computer")

# How keys begin. Only what cannot be anything else: "sk-" alone is used by many.
WHOSE = (("sk-ant-", "Claude"), ("sk-or-", "OpenRouter"), ("sk-proj-", "OpenAI"), ("sk-svcacct-", "OpenAI"), ("gsk_", "Groq"), ("xai-", "xAI"), ("AIza", "Google Gemini"),
         ("AQ.", "Google Gemini"), ("pxa_", "Paxa Labs"))


def of_another(key: str, name: str) -> Taken | None:
    """A key that belongs to somebody else than `name` is not even sent there."""
    whose = next((w for begins, w in WHOSE if key.startswith(begins)), name)
    return None if whose == name else Taken(False, (f"นี่คือคีย์ของ {whose} ไม่ใช่ของ {name}", f"This is a key for {whose}, not for {name}"), code="bad_key")
