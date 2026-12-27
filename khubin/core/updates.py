"""Tells the person about a new version, and brings it when they ask for it.

Once a day, if they have not switched that off, and whenever they press the button. Nothing is ever fetched or installed without their click. The bar and
the settings window hear of every change as `update {state, version, news, share, why}`:

    ""          nothing is known, or this Khubin cannot be updated at all (then `possible` is false and nothing is shown)
    looking     asking GitHub                      current   this is the newest
    new         there is `version`                 fetching  `share` of it is here
    waiting     a request still runs; it goes on by itself afterwards
    installing  Khubin leaves in a moment and comes back
    failed      `why`: a code of update.CannotUpdate"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from typing import TYPE_CHECKING, Any, Callable

from .. import __version__, host, update
from ..update import CannotUpdate

if TYPE_CHECKING:
    from .app import App

log = logging.getLogger("khubin")
DAY, HOUR = 86400, 3600
FIRST = 60                      # seconds after the start: there is more important work then
AT_WORK = {"looking", "fetching", "waiting", "installing"}


async def in_thread(work: Callable[..., Any], *args: Any) -> Any:
    """Not asyncio's own threads: Khubin could not be closed while one of them still waits for the network."""
    loop, done = asyncio.get_running_loop(), asyncio.Event()
    out: list[Any] = [None, None]

    def run() -> None:
        try:
            out[0] = work(*args)
        except Exception as e:
            out[1] = e
        try:
            loop.call_soon_threadsafe(done.set)
        except RuntimeError:                    # we have left meanwhile
            pass
    threading.Thread(target=run, daemon=True, name="update").start()
    await done.wait()
    if out[1]:
        raise out[1]
    return out[0]


class Updates:
    def __init__(self, app: App):
        self._app = app
        self.now: dict[str, Any] = {"state": ""}
        self._file = host.state_dir() / "update.json"           # {asked: when; found: a version, and its news; trying: the version that was being installed}
        self._shown = 0.0

    def tell(self, state: str | None = None, **p: Any) -> None:
        """The new state, or the same once more for a bar that has just come."""
        if state is not None:
            self.now = {"state": state, **{k: self.now[k] for k in ("version", "news") if k in self.now}, **p}
        self._app.ui.cast("update", possible=update.possible(), **self.now)

    # ---------------------------------------------------------------- by itself

    async def watch(self) -> None:
        if not update.possible():
            return
        self._after_the_start()
        await asyncio.sleep(FIRST)
        while True:
            if self._app.settings["updates"] and self.now["state"] not in AT_WORK and self._due():
                await self.look(asked=False)
            await asyncio.sleep(HOUR)                           # a computer that sleeps at night has no long hours

    def _due(self) -> bool:
        return not 0 <= time.time() - self._kept().get("asked", 0) < DAY

    def _after_the_start(self) -> None:
        kept = self._kept()
        try:
            if trying := kept.pop("trying", ""):
                self._keep(kept)
                if update.newer(trying):
                    log.error("the update to %s was not installed", trying)
                    self.tell("failed", why="failed", version=trying)
                    return
                self._app.ui.cast("say", text=self._app.tr("update_done", __version__))
            if (version := kept.get("found", "")) and update.newer(version):
                self.tell("new", version=version, news=kept.get("news") or {})
        except (ValueError, TypeError) as e:
            log.warning("%s: %s", self._file, e)
        update.clean()

    def _kept(self) -> dict[str, Any]:
        try:
            kept = json.loads(self._file.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        return kept if isinstance(kept, dict) else {}

    def _keep(self, kept: dict[str, Any]) -> None:
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True, mode=host.PRIVATE)
            self._file.write_text(json.dumps(kept, ensure_ascii=False), "utf-8")
        except OSError as e:
            log.warning("%s: %s", self._file, e)

    # ---------------------------------------------------------------- when they ask

    def wish(self, do: str) -> None:
        if update.possible() and self.now["state"] not in AT_WORK:
            self.tell("looking")                                # at once: a second click is on its way
            self._app.later(self.look() if do == "look" else self.install())

    async def look(self, asked: bool = True) -> update.Release | None:
        """Not asked: when it does not work nobody has to hear of it, and what was known before still holds."""
        before = self.now
        self.tell("looking")
        try:
            new = await in_thread(update.look)
        except Exception as e:
            log.warning("looking for a new version: %r", e)
            if asked:
                self._failed(e)
            else:
                self.now = before
                self.tell()
            return None
        self._keep({"asked": time.time(), **({"found": new.version, "news": new.news} if new else {})})
        if new:
            log.info("there is a new version: %s", new.version)
            self.tell("new", version=new.version, news=new.news)
        else:
            self.now = {}
            self.tell("current")
        return new

    async def install(self) -> None:
        new = await self.look()                                 # what we know may be from yesterday
        if not new:
            self._say_why()
            return
        self._app.ui.cast("say", text=self._app.tr("update_begins", new.version))
        try:
            if why := host.installer.hindrance():
                raise CannotUpdate(why)
            self.tell("fetching", share=0)
            loop = asyncio.get_running_loop()
            file = await in_thread(update.fetch, new, lambda share: loop.call_soon_threadsafe(self._progress, share))
            self.tell("installing")
            ready = await in_thread(host.installer.prepare, file, new.version)
            while self._app.session.busy:
                if self.now["state"] != "waiting":
                    self.tell("waiting")
                await asyncio.sleep(1)
            self.tell("installing")
            self._keep({**self._kept(), "trying": new.version})
            await in_thread(host.installer.replace, ready)
        except Exception as e:
            log.error("the update to %s: %r", new.version, e)
            self._keep({k: v for k, v in self._kept().items() if k != "trying"})
            self._failed(e)
            self._say_why()
            return
        log.info("leaving for %s", new.version)
        self._app.quitting.set()

    def _failed(self, e: Exception) -> None:
        self.tell("failed", why=e.code if isinstance(e, CannotUpdate) else "failed")

    def _say_why(self) -> None:
        """In the bar too: they may have pressed the button in its menu."""
        if self.now["state"] == "failed":
            self._app.ui.cast("say", text=self._app.tr(f"update_{self.now['why']}"))

    def _progress(self, share: float) -> None:
        if self.now["state"] == "fetching" and (share >= 1 or time.monotonic() - self._shown > 0.3):
            self._shown = time.monotonic()
            self.tell("fetching", share=round(share, 3))
