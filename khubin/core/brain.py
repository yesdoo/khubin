"""The AI behind Khubin, as everybody else in here knows it, and which one is used.

    make = brain.load()
    b = make(system_prompt(...), "standard", on_usage=...)
    await b.start()
    async for piece in b.ask("REQUEST: ...", [jpeg]): ...

Which one that is, the person chooses in the settings, among those in ways/. Who wants to connect something else puts a file brain.py with a class
Brain into the settings folder; docs/PLATFORMS.md says how. Whether there is a key, a sign-in or a program behind it is nobody else's business: the
brain answers what the doctor, the settings and the bar want to know.
"""
from __future__ import annotations

import asyncio
import importlib.util
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import AsyncIterator, Callable, ClassVar, Mapping, NamedTuple, Protocol, Sequence

from .. import host

Both = tuple[str, str]                  # a sentence for the person, in Thai and in English
FINAL = {"no_key", "bad_key", "limit", "refused", "own_brain", "consent"}


class BrainError(Exception):
    """Something the person has to know about.

    code: no_key | bad_key | limit | overloaded | network | refused | too_long | unknown. Their words are in texts.py. consent: before the first
    picture goes to this AI the person has to agree to something; says tells what.
    says, fix: for any other code a brain brings the words along: what is wrong, and what to do about it (a command behind ": ").
    final: to ask once more, or somebody else, would end the same way.
    """

    def __init__(self, code: str, message: str = "", resets_at: int | None = None, *, says: Both | None = None, fix: Both | None = None,
                 final: bool | None = None):
        super().__init__(message or code)
        self.code, self.resets_at, self.says, self.fix = code, resets_at, says, fix
        self.final = code in FINAL if final is None else final


@dataclass
class Usage:
    pictures: int = 0                   # in this conversation
    tokens: int = 0                     # size of the conversation at the last answer
    limit: str = ""                     # which one: per_day, budget (the one that the person has set), ...
    used: float | None = None           # 0..1 of that limit, when the service says so
    resets_at: int | None = None
    warning: bool = False


class Check(NamedTuple):
    """One line of `khubin doctor`."""
    ok: bool | None                     # None: not needed, only good to know
    th: str
    en: str
    fix: str | Both = ""                # a command, or a sentence in Thai and in English
    told: str = ""                      # for a report that everybody can read, where `en` may name a service, a model or a computer of the person

    def lines(self, thai: bool) -> list[str]:
        fix = self.fix if isinstance(self.fix, str) else self.fix[0 if thai else 1]
        out = [f" {({True: '✓', False: '✗', None: '–'})[self.ok]} {self.th if thai else self.en}"]
        return out + ([f"     → {fix}"] if fix and not self.ok else [])


class Brain(Protocol):
    """One conversation with the AI. mind.py always has two of them, so that the second can step in.

    It may also have a class method `watch(report, say)`, a coroutine that runs as long as Khubin does, for what ends by itself, like a
    sign-in: report(BrainError) shows a problem in the bar, say((Thai, English)) only a sentence.

    And these, for mind.py: `wake()`, a coroutine, called when the bar opens, to open the line again and refill a cache; `second_ask` and
    `give_up`, how many seconds of silence are normal; `slow_after`, when the person hears that it takes longer than usual, if that is sooner than
    `second_ask`; `most_tokens`, the size at which a conversation begins anew.
    """
    models: ClassVar[Mapping[str, str]]     # what can be chosen in the settings: standard, careful, light -> what stands behind it, for the log
    usage: Usage
    last_used: float                        # time.monotonic() of the last question, or of the beginning

    def __init__(self, system: str, model: str = "standard", *, on_usage: Callable[[Usage], None] | None = None) -> None: ...

    @classmethod
    def check(cls) -> list[Check]: ...      # is everything there that it needs? May take some seconds

    async def start(self) -> None: ...      # raises BrainError. The first question should not be slower than the others
    def ask(self, text: str, pictures: Sequence[bytes] = ()) -> AsyncIterator[str]: ...
    # yields the answer as it is written; pictures are JPEG. It ends early, without error, when it is interrupted, and by itself when
    # nobody reads it any more. What was yielded stays part of the conversation. Raises BrainError
    async def interrupt(self) -> None: ...
    async def close(self) -> None: ...      # whoever still waits for an answer gets its end at once

    @property
    def healthy(self) -> bool: ...          # it was started and has not died


# ---------------------------------------------------------------- which one


def own_file() -> Path:
    return host.config_dir() / "brain.py"


_loaded: dict[tuple[Path, tuple[int, int]], ModuleType] = {}


def load() -> type[Brain]:
    """The class to use, by the settings as they are now. Raises BrainError when there is none."""
    try:
        file, there = own_file(), own_file().stat()
        changed = there.st_mtime_ns, there.st_size      # the clock of Windows has ticks of 15 ms
    except OSError:
        from . import ways
        return ways.brain()
    if host.guarded():
        raise BrainError("own_brain", f"{file} is not used by the app, because every other program could then see the screen through it. Start Khubin from its source for that")
    if (file, changed) not in _loaded:
        spec = importlib.util.spec_from_file_location("khubin_brain", file)
        module = sys.modules["khubin_brain"] = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except Exception as e:              # whatever stands in it: the bar has to say so
            raise BrainError("own_brain", f"{file}: {e!r}") from e
        _loaded[file, changed] = module
    if not (found := getattr(_loaded[file, changed], "Brain", None)):
        raise BrainError("own_brain", f"{file} has no class Brain")
    if not isinstance(models := getattr(found, "models", None), Mapping) or not models:
        raise BrainError("own_brain", f"{file}: its Brain does not say which models it has, like models = {{'standard': 'name'}}")
    return found


def chosen(make: type[Brain], wanted: str) -> str:
    """Which of its models to use: the one from the settings, or the first when this brain does not have that."""
    return wanted if wanted in make.models else next(iter(make.models))


# ---------------------------------------------------------------- for tests


class ScriptedBrain:
    """Answers from a list or a function, at the speed of a real model, without any AI."""

    models = {"standard": "scripted", "careful": "scripted", "light": "scripted"}

    @classmethod
    def check(cls) -> list[Check]:
        return []

    def __init__(self, answers, *, first_delay: float = 0.0, per_line: float = 0.0):
        self.answers, self.first_delay, self.per_line = answers, first_delay, per_line
        self.usage = Usage()
        self.asked: list[tuple[str, tuple[bytes, ...]]] = []
        self._stop = asyncio.Event()
        self.closed = False
        self.last_used = time.monotonic()

    healthy = True

    async def start(self) -> None:
        pass

    async def _nap(self, seconds: float) -> bool:
        """True when interrupted during the nap."""
        try:
            await asyncio.wait_for(self._stop.wait(), max(seconds, 0.0001))
            return True
        except asyncio.TimeoutError:
            return False

    async def ask(self, text: str, pictures: Sequence[bytes] = ()) -> AsyncIterator[str]:
        self._stop = asyncio.Event()
        self.asked.append((text, tuple(pictures)))
        self.usage.pictures += len(pictures)
        answer = self.answers(text) if callable(self.answers) else (self.answers.pop(0) if self.answers else "done\n")
        if isinstance(answer, BrainError):
            raise answer
        if await self._nap(self.first_delay):
            return
        for line in answer.splitlines(keepends=True):
            if await self._nap(self.per_line):
                return
            yield line

    async def interrupt(self) -> None:
        self._stop.set()

    async def close(self) -> None:
        self.closed = True
