"""The models of the ears and the eyes: fetched once from their makers, in the background, while the person goes on.

They are not part of the download, because the speech recognition alone has 665 MB. It is only fetched when the person has agreed to it, and it can be
put off (the setting "fetch_speech"). Until it is there they type, and until the eyes are there buttons are known by the names that programs give.
Licences: khubin/ears/LICENCES.md and THIRD_PARTY.md.
"""
from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path
from typing import Any, Callable, Coroutine, Iterable

from .. import host
from .eyes import MODELS, eyes_dir
from .fetch import FetchError, File, Progress, download

log = logging.getLogger("khubin")
PRUKSA = "https://huggingface.co/geniustree/pruksa/resolve/93b82e508fd9ede460cafc64e3742362cc2be490/"
SILERO = "https://raw.githubusercontent.com/snakers4/silero-vad/63d4a2a7bfce8cd9bb39ed8fa0afcb5236d73e01/"
OPENTHAI = MODELS[-1]
# Always exactly these files: what was measured is what is installed.
EARS = (
    File("silero_vad.onnx", SILERO + "src/silero_vad/data/silero_vad.onnx", 2_204_103, "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31"),
    File("tokens.txt", PRUKSA + "onnx_int8/tokens.txt", 31_888, "4db0575d9abb9b053b4c1c4211865968e90c694fa4dfd9c21f0626d55b1dc94d"),
    File("PRUKSA_NOTICE", PRUKSA + "NOTICE", 2_261, "71afb150a9726860cafad5b1a0e91e03be9aeab5bb6b24572a605a0986bfd124"),
    File("decoder_joint_int8.onnx", PRUKSA + "onnx_int8/decoder_joint_int8.onnx", 10_309_883, "9b10408650ec5faba487dde779ea54c43def2cf0c12f9389d33f7c9dedf90c96"),
    File("encoder_int8.onnx", PRUKSA + "onnx_int8/encoder_int8.onnx", 652_467_408, "c368bfea959cd9527004c1ccba6ba02a5b93a39ef06b136a71955a3e5efa32b7"))
EYES = (*(File(m.name, f"https://huggingface.co/{m.repo}/resolve/{m.revision}/{m.path}", m.size, m.sha256) for m in MODELS),
        File("NOTICE", f"https://huggingface.co/{OPENTHAI.repo}/resolve/{OPENTHAI.revision}/NOTICE", 1117, "bf146b77496b7893d28a5900dc7286631c767429240b61ba04aa1d495a86168d"))
AGAIN, SELDOM = 30, 3600                        # seconds until the next try, twice as long after each one that failed, up to an hour


def ears_dir() -> Path:
    return host.models_dir() / "ears"


def there(files: Iterable[File], folder: Path) -> bool:
    """At a glance: each file was checked before it got its name."""
    try:
        return all((folder / f.name).stat().st_size == f.size for f in files)
    except OSError:
        return False


async def fetch_all(files: tuple[File, ...], folder: Path, tell: Callable[[float], None]) -> None:
    """tell: the share of all of them together."""
    total, before = sum(f.size for f in files), 0
    for f in files:
        def on(p: Progress, before: int = before) -> None:
            tell((before + p.done) / total)
        await download(f, folder, on)
        before += f.size


class Models:
    """What the person sees of it: `state` is here | off (put off, or not yet agreed to) | fetching | failed; `share` 0..1 of the speech recognition;
    `why`, when it has failed: a code of FetchError."""

    def __init__(self, later: Callable[[Coroutine], asyncio.Task], changed: Callable[[], None], arrived: Callable[[str], None]):
        """changed(): the state is another one, or the share has grown. arrived(kind): "ears" or "eyes" can be used now."""
        self._later, self._changed, self._arrived = later, changed, arrived
        self._work: asyncio.Task | None = None
        self.share, self.why = 0.0, ""
        self.state = "here" if there(EARS, ears_dir()) else "off"

    def told(self) -> dict[str, Any]:
        return {"state": self.state, "share": round(self.share, 2), "why": self.why, "mb": round(sum(f.size for f in EARS) / 1e6)}

    def fetch(self, ears: bool = True) -> None:
        """Whatever is missing. ears: also the large one; without it an attempt that runs is given up."""
        if self._work:
            self._work.cancel()
        want = [] if there(EYES, eyes_dir()) else [("eyes", EYES, eyes_dir())]
        if self.state != "here":
            want += [("ears", EARS, ears_dir())] if ears else []
            self._now("fetching" if ears else "off", self.share)
        self._work = self._later(self._go_on(want)) if want else None

    async def _go_on(self, want: list[tuple[str, tuple[File, ...], Path]]) -> None:
        for kind, files, folder in want:
            wait = AGAIN
            while True:
                try:
                    await fetch_all(files, folder, (lambda share: self._now("fetching", share)) if kind == "ears" else lambda _: None)
                    break
                except (FetchError, OSError) as e:
                    code = e.code if isinstance(e, FetchError) else "no_folder"
                    log.warning("models: the %s could not be fetched: %s (%s)", kind, code, e)
                    if kind == "ears":
                        self._now("failed", self.share, code)
                    elif code != "network":
                        break                           # Khubin can do without its eyes: no reason to keep the ears waiting
                await asyncio.sleep(wait)
                wait = min(2 * wait, SELDOM)
            if there(files, folder):
                log.info("models: the %s are here", kind)
                if kind == "ears":
                    self._now("here", 1.0)
                self._arrived(kind)

    def _now(self, state: str, share: float, why: str = "") -> None:
        if (state, round(share, 2), why) != (self.state, round(self.share, 2), self.why):
            self.state, self.share, self.why = state, share, why
            self._changed()


# ---------------------------------------------------------------- without a window, for the installer: tools/fetch_*.py


def in_a_terminal(files: tuple[File, ...], folder: Path, ready: str, without: str) -> int:
    """What is there already stays. `ready` and `without` tell the person what it means that all of them are there, or not."""
    shown = -1

    def tell(share: float) -> None:
        nonlocal shown
        if (percent := int(100 * share)) != shown and (sys.stdout.isatty() or percent % 10 == 0):
            shown = percent
            print(f"\r  {percent} %", end="", flush=True)

    try:
        asyncio.run(fetch_all(files, folder, tell))
    except FetchError as e:
        print(f"\n{e.code}: {e}\n{without}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"\nCannot write to {folder}: {e} / เขียนไฟล์ลงโฟลเดอร์นี้ไม่ได้", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. / หยุดแล้ว", file=sys.stderr)
        return 130
    print(f"\r  {ready}  ({folder})")
    return 0
