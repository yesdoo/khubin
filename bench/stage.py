"""One virtual desktop with the websites and the Khubin under test, set back to the start before every task."""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from khubin.wire import WireError

from . import desk as desks
from .control import Control
from .fixtures import home
from .fixtures.server import Site, SiteClient
from .tasks import Task
from .world import OURS, Screen, World

PROJECT = Path(__file__).resolve().parents[1]
# What the desktop itself consists of. Everything else on it belongs to the task before and is ended.
BASE = {"Xvfb", "dbus-daemon", "gnome-shell", "mutter-x11-fram", "openbox", "gjs", "gsd-xsettings", "dconf-service", "gvfsd", "gvfsd-metadata",
        "gvfsd-trash", "gvfsd-fuse", "at-spi-bus-laun", "at-spi2-registr", "xdg-permission-", "xdg-desktop-por", "xdg-document-po", "ibus-daemon",
        "ibus-memconf", "ibus-extension-", "ibus-x11", "ibus-engine-sim", "ibus-portal", "ibus-dconf"}
OLD_CLIPBOARD = "ข้อความที่ก๊อปไว้ก่อนหน้านี้"
READY = 40.0                # seconds Khubin may take until all its parts have started
LEAVE = 4.0                 # and until it has left after `quit`
# A desktop that has been through many tasks is replaced: programs leave something behind in the shell every time.
MOST_TASKS = 60
MOST_MEMORY = 1.5e9         # bytes that the desktop itself may hold when no other program is running
# Why the AI cannot be reached at all, as Khubin names it in `status`: every further task would end the same way. The last two are those of a
# brain that works with a sign-in.
NO_AI = {"no_key", "bad_key", "limit", "own_brain", "signed_out", "not_allowed", "consent"}
OWN_PROGRAMS = ("python", "claude", "node", "WebKit")          # what Khubin and its brain consist of, by the names of their processes


class StageError(RuntimeError):
    """The bench could not set the scene. That says nothing about Khubin."""


class AppError(RuntimeError):
    """Khubin did not start, or it ended by itself."""


class NoAI(RuntimeError):
    """Khubin runs but cannot reach the AI: there is no key, or what it allows is used up."""


@dataclass(frozen=True)
class AppUnderTest:
    """How the program under test is started."""
    command: tuple[str, ...] = (sys.executable, "-m", "khubin", "run")
    real: bool = True                       # the real Khubin gets its connection to the AI; the fake one does not
    settings: dict = field(default_factory=dict)
    env: dict = field(default_factory=dict)
    warm: float = 4.0                       # seconds between opening the bar and the request, as when a person starts to type
    fresh: bool = True                      # start it anew before every task


class Stage:
    def __init__(self, name: str, app: AppUnderTest, options: desks.Options = desks.Options()):
        self.name, self.app, self.options = name, app, options
        self.desk: desks.Desk | None = None
        self.site: Site | None = None
        self.control: Control | None = None
        self._process: subprocess.Popen | None = None
        self._scope = ""                    # the process group of the running Khubin
        self._given: dict | None = None     # the settings it was started with
        self._settings: dict[str, str] = {}
        self._tasks = 0

    # ---- the desktop

    def open(self) -> None:
        self.desk, reused = desks.start(self.name, self.options, owner=os.getpid())
        self._tasks = 0
        # A desktop that an earlier run left standing no longer has the settings it began with, so they are kept on it.
        first = self.desk.dir / "settings-at-start.txt"
        if not reused or not first.exists():
            first.write_text(self.desk.dconf("dump", "/"))
        self._settings = _parse(first.read_text())
        self.site = Site()
        self.site.start()

    def close(self) -> None:
        """End everything. Each part gets its turn, whatever happened to the others."""
        trouble = []
        for what, end in (("Khubin", self.end_app), ("the websites", self.site and self.site.stop), ("the desktop", self.desk and self.desk.stop)):
            try:
                if end:
                    end()
            except (desks.DeskError, OSError, subprocess.SubprocessError) as e:
                trouble.append(f"{what}: {e}")
        self.desk = self.site = self.control = self._process = None
        if trouble:
            raise StageError("could not be ended properly: " + "; ".join(trouble))

    def prepare(self, task: Task) -> World:
        """Everything as the task expects it, with Khubin ready and waiting."""
        if self.desk and (self._tasks >= MOST_TASKS or not self.desk.alive()):
            self._replace()
        if self.desk is None:
            self.open()
        self._tasks += 1
        settings = {**self.app.settings, **task.settings}
        if self.app.fresh or settings != self._given:
            self.end_app()
        self._end_programs()
        if self.control is None and self.desk.memory() > MOST_MEMORY:
            self._replace()
        home.prepare(self.desk.home, self.site.url)
        self._wake_trash()
        self._restore_settings()
        self.site.reset(task.site)
        world = World(self.desk.home, SiteClient(self.site.url, self.site.key), Screen(self.desk.env, self.desk.spawn, self.desk.size))
        subprocess.run(["gdbus", "call", "--session", "--dest", "org.gnome.Shell", "--object-path", "/org/gnome/Shell", "--method",
                        "org.freedesktop.DBus.Properties.Set", "org.gnome.Shell", "OverviewActive", "<false>"],
                       env=self.desk.env, capture_output=True, timeout=15)
        world.screen.copy(OLD_CLIPBOARD)
        world.screen.reset()
        new = self.control is None or not self.control.open
        ai = self.desk.ai() if self.app.real else {}            # one that is to stay needs its brain.py again too
        if new:
            self._launch(settings, ai)          # its parts start while the scene is being set
        try:
            self._set_scene(task, world)
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            raise StageError(f"the scene could not be set: {e}") from e
        if new:
            self._connect()
        self._open_bar()
        if not list(task.check(world)):
            raise StageError("nothing was done yet, but the check of this task is already content")
        return world

    def _replace(self) -> None:
        with contextlib.suppress(StageError):           # what is left of the old one is ended when the new one starts
            self.close()
        self.open()

    def _wake_trash(self) -> None:
        """The desktop's trash is a service that remembers what is in it. When Linux gave it nothing to watch the folder
        with (see desks.inotify_use) it goes on showing what was there before, so it is started anew."""
        for _ in range(2):
            r = subprocess.run(["gio", "list", "trash:///"], env=self.desk.env, capture_output=True, text=True, timeout=15)
            if sorted(r.stdout.split("\n")[:-1]) == home.trashed(self.desk.home):
                return
            self.desk.end([pid for pid, name in self.desk.processes() if name == "gvfsd-trash"], grace=1)

    def _set_scene(self, task: Task, w: World) -> None:
        task.seed(w)
        opened: dict[str, int] = {}
        front = ""
        for path in task.pages:
            page = path.split("?")[0].split("#")[0].strip("/") or "index"
            opened[page] = opened.get(page, 0) + 1
            w.screen.open("google-chrome", self.site.url + path)
            w.wait_open(page, count=opened[page])
            front = "google-chrome"
        if task.program:
            program, *args = task.program
            files = [w.home / a if "/" in a and not a.startswith("-") else a for a in args]
            for f in files:
                if isinstance(f, Path) and not f.exists():
                    f.touch()
            w.screen.open(program, *files)
            front = Path(files[-1]).stem if files and isinstance(files[-1], Path) else program
            w.screen.wait_for(front, 45)
        task.setup(w)
        if front:
            w.screen.front(front)
        time.sleep(0.6)

    def _restore_settings(self) -> None:
        """Undo what the last task changed in GNOME's settings, key by key: resetting all at once would restyle the
        whole desktop and make every program redraw itself."""
        now = _parse(self.desk.dconf("dump", "/"))
        for key in now.keys() | self._settings.keys():
            old = self._settings.get(key)
            if now.get(key) != old:
                self.desk.dconf(*(["reset", key] if old is None else ["write", key, old]))

    def _end_programs(self) -> None:
        """End what earlier tasks left open, but not the desktop, nor a Khubin that is to stay."""
        processes = self.desk.processes()
        keep: set[int] = set()
        if self._process and self._process.poll() is None:
            parents = {pid: _parent(pid) for pid, _ in processes}
            foreign = {w["pid"] for w in self.desk.probe("windows") if not OURS.search(w["app"])}

            def line(pid: int) -> list[int]:
                """The process and those it descends from."""
                out = [pid]
                while (up := parents.get(out[-1])) and up not in out:
                    out.append(up)
                return out
            keep = {pid for pid, _ in processes if self._process.pid in line(pid) and not foreign & set(line(pid))}
        self.desk.end([pid for pid, name in processes if name not in BASE and pid not in keep], grace=1.5)
        for log in (self.desk.dir / "log").glob("*.log"):
            if log.name != "app.log" and log.stat().st_size > 5_000_000:
                log.write_text("")                  # browsers complain a lot; hours of that would fill the disk

    # ---- the program under test

    @property
    def log(self) -> Path:
        return self.desk.dir / "log/app.log"

    def _launch(self, settings: dict, ai: dict) -> None:
        folder = self.desk.home / ".config/khubin"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        (folder / "settings.json").write_text(json.dumps(settings))
        self._socket.unlink(missing_ok=True)
        self.log.unlink(missing_ok=True)
        self._process = self.desk.spawn(self.command(), log="app", cwd=PROJECT, write=ai.get("write", ()),
                                        env={"PYTHONPATH": str(PROJECT), "PYTHONUNBUFFERED": "1", **ai.get("env", {}), **self.app.env})
        self._given, self._launched = settings, time.monotonic()

    @property
    def _socket(self) -> Path:
        return self.desk.dir / "run/khubin/control.sock"

    def _connect(self) -> None:
        """Wait until it answers and every part of it has started."""
        until = self._launched + READY + 5
        while self.control is None or not self.control.open:
            self._must_run()
            if time.monotonic() > until:
                raise AppError(f"it did not open its control socket within {READY + 5:g} s: {self.tail()}")
            time.sleep(0.05)
            try:
                self.control = Control(self._socket)
            except WireError:
                continue
        self._scope = _group(self._process.pid)
        try:
            self.control.call("watch")
            while not (s := self.control.call("status")).get("ready", True):
                self._must_run()
                if time.monotonic() > until:
                    raise AppError(f"not every part of it had started after {READY + 5:g} s, parts: {s.get('parts')}: {self.tail()}")
                time.sleep(0.1)
        except WireError as e:
            raise AppError(f"it does not answer: {e}; {self.tail()}") from e
        if dead := [n for n, alive in (s.get("parts") or {}).items() if not alive and n in ("driver", "ui")]:
            raise AppError(f"it runs without its {' and '.join(dead)}: {self.tail()}")

    def _must_run(self) -> None:
        if words := self.last_words():
            raise AppError(words)

    def last_words(self) -> str:
        """How it ended and the last lines it wrote; empty while it runs."""
        if self._process is None or self._process.poll() is None:
            return ""
        return f"it ended by itself with code {self._process.returncode}: {self.tail()}"

    def _open_bar(self) -> None:
        """What the shortcut does. The AI's session warms up while the person thinks about the words."""
        try:
            self.control.call("show", timeout=10)
            time.sleep(self.app.warm)
        except WireError as e:
            raise AppError(f"it does not open its bar: {e}; {self.tail()}") from e
        if (trouble := self.trouble()) in NO_AI:
            raise NoAI(f"{trouble}: {self.tail(300)}")

    def trouble(self) -> str:
        """The problem that Khubin reports about itself, one of the codes in khubin/core/brain.py; empty when it is well."""
        try:
            return self.control.call("status", timeout=2).get("trouble") or "" if self.control and self.control.open else ""
        except WireError:
            return ""

    def history(self) -> list[dict]:
        """Its own record of the last requests with every line the AI wrote. Not every version of it tells."""
        try:
            return self.control.call("history", timeout=2).get("items") or [] if self.control and self.control.open else []
        except WireError:
            return []

    def command(self) -> list[str]:
        return [a.format(site=self.site.url, key=self.site.key) for a in self.app.command]

    def tail(self, size: int = 600) -> str:
        """The end of what it printed and logged."""
        texts = []
        for path in (self.log, self.desk.home / ".local/state/khubin/khubin.log") if self.desk else ():
            if path.exists():
                texts.append(path.read_text(errors="replace")[-size:].strip())
        return " | ".join(t for t in texts if t) or "it printed nothing"

    def end_app(self) -> dict:
        """Ask it to leave, then make it. Returns how that went, as far as it is worth telling."""
        told: dict = {}
        began = time.monotonic()
        if self.control and not self.last_words():
            try:
                self.control.call("quit", timeout=2)
                self._process.wait(timeout=LEAVE)
                told["quit_s"] = round(time.monotonic() - began, 1)
                left = [name for pid, name in desks.members(self._scope) if name.startswith(OWN_PROGRAMS)]
                if left:
                    told["left_behind"] = left              # its helpers should be gone when it is
            except (WireError, subprocess.TimeoutExpired):
                told["quit_s"] = None                       # frozen, or it takes its time: ended below
        if self.control:
            self.control.close()
        self.control = self._given = None
        if self._process and self._process.poll() is None:
            family = [pid for pid, _ in self.desk.processes() if pid == self._process.pid or _parent(pid) == self._process.pid]
            self.desk.end(family, grace=0.5)
        self._process = None
        return told


def _parse(dump: str) -> dict[str, str]:
    """`dconf dump` as {"/org/gnome/desktop/interface/font-name": "'Ubuntu Sans 11'"}."""
    out, section = {}, ""
    for line in dump.splitlines():
        if line.startswith("["):
            section = "/" + line.strip("[]") + "/"
        elif "=" in line:
            key, _, value = line.partition("=")
            out[section.replace("///", "/") + key] = value
    return out


def _parent(pid: int) -> int:
    try:
        return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
    except (OSError, IndexError, ValueError):
        return 0


def _group(pid: int) -> str:
    """The process group (cgroup) a program runs in; everything it starts stays in the same one."""
    try:
        return Path(f"/proc/{pid}/cgroup").read_text().strip().split("::", 1)[1]
    except (OSError, IndexError):
        return ""
