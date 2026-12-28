"""The core's end of a real driver, and what else is on the desktop: a program, our bar, a person."""
from __future__ import annotations

import io
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from khubin.wire import Reply, WireError, encode

HERE, ROOT = Path(__file__).parent, Path(__file__).parents[3]
ENV = {**os.environ, "PYTHONPATH": str(ROOT)}


class Core:
    def __init__(self, command: tuple[str, ...] = (sys.executable, "-m", "khubin.driver"), start: Callable[..., Any] = subprocess.Popen):
        self.process = start(command, env=ENV, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.events: list[tuple[float, str, dict]] = []
        self.frame: Reply = Reply()
        self.bar: Lines | None = None
        self.gen = self._n = 0
        self._news, self._answers = threading.Condition(), {}
        self._listens = threading.Thread(target=self._listen, daemon=True)
        self._listens.start()
        begun = time.monotonic()
        self.hello = self.call("hello", 40)
        self.started_in = time.monotonic() - begun
        self.new_gen()

    def _listen(self) -> None:
        while line := self.process.stdout.readline():
            m = json.loads(line)
            data = self.process.stdout.read(m["bin"]) if m.get("bin") else None
            if m.get("e") == "aside":
                threading.Thread(target=self._aside, kwargs=m["p"], daemon=True).start()
            with self._news:
                if "e" in m:
                    self.events.append((time.monotonic(), m["e"], {**m["p"], **({"data": data} if data else {})}))
                else:
                    self._answers[m["id"]] = m, data
                self._news.notify_all()

    def _aside(self, n: int, on: bool) -> None:
        if self.bar:
            if on:
                self.cast("keyboard", on=False)
            self.bar.ask("aside_on" if on else "aside_off")
            self.cast("aside_done", n=n)

    def cast(self, event: str, **p: Any) -> None:
        self.process.stdin.write(encode({"e": event, "p": p}))
        self.process.stdin.flush()

    def begin(self, method: str, **p: Any) -> Callable[..., Reply]:
        with self._news:
            self._n += 1
            n = self._n
        self.process.stdin.write(encode({"id": n, "m": method, "p": p}))
        self.process.stdin.flush()

        def answer(timeout: float = 20) -> Reply:
            with self._news:
                if not self._news.wait_for(lambda: n in self._answers, timeout):
                    raise TimeoutError(f"no answer to {method}")
                m, data = self._answers.pop(n)
            if not m["ok"]:
                raise WireError(m["err"], m["msg"], m.get("details"))
            r = Reply(m["r"])
            r.data = data
            return r
        return answer

    def call(self, method: str, timeout: float = 20, **p: Any) -> Reply:
        return self.begin(method, **p)(timeout)

    # ---- as the core does it

    def new_gen(self) -> int:
        self.gen += 1
        self.cast("gen", n=self.gen)
        return self.gen

    def look(self, save: str = "", **p: Any) -> Reply:
        self.frame = self.call("look", **{"elements": False, **p})
        if save:
            self.picture().save(save)
        return self.frame

    def picture(self) -> Image.Image:
        return Image.open(io.BytesIO(self.frame.data)).convert("RGB")

    def at(self, x: float, y: float) -> dict:
        """A desktop place in pixels of the last picture."""
        w, k = self.frame["where"], self.frame["k"]
        return {"x": (x - w["x"]) * w["scale"] / k, "y": (y - w["y"]) * w["scale"] / k}

    def acting(self, verb: str, speed: str = "normal", frame: Any = "last", gen: int = 0, check: bool = True, **a: Any) -> Callable[..., Reply]:
        a = {"verb": verb, "x": None, "y": None, "x2": None, "y2": None, "n": 1, "text": "", "direction": "", "mods": [], **a}
        return self.begin("act", gen=gen or self.gen, frame=self.frame.get("frame") if frame == "last" else frame, a=a, speed=speed, check=check)

    def act(self, verb: str, timeout: float = 60, **a: Any) -> Reply:
        return self.acting(verb, **a)(timeout)

    def refusal(self, ask: Callable[[], Any]) -> str:
        try:
            ask()
        except WireError as e:
            return e.code
        return ""

    def of(self, event: str, since: float = 0.0) -> list[tuple[float, dict]]:
        with self._news:
            return [(at, p) for at, e, p in self.events if e == event and at >= since]

    def until(self, event: str, since: float, seconds: float = 3) -> tuple[float, dict] | None:
        with self._news:
            self._news.wait_for(lambda: any(e == event and at >= since for at, e, _ in self.events), seconds)
        return next(iter(self.of(event, since)), None)

    def close(self) -> tuple[int | None, float]:
        """What the driver ended with, and after how many seconds."""
        begun = time.monotonic()
        self.process.stdin.close()
        try:
            return self.process.wait(8), time.monotonic() - begun
        except subprocess.TimeoutExpired:
            self.process.kill()
            return None, 8.0


class Lines:
    """A helper of the test that answers each line with one."""

    def __init__(self, name: str):
        self.process = subprocess.Popen([sys.executable, str(HERE / f"{name}.py")], env=ENV, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        self._lock = threading.Lock()

    def ask(self, words: str) -> str:
        with self._lock:
            self.process.stdin.write(words + "\n")
            return self.process.stdout.readline().strip()

    def close(self) -> None:
        self.process.stdin.close()
        self.process.wait(5)


def test_program() -> str:
    """Python under another name: macOS leaves out all windows of a program, and our bar is a Python as well."""
    app, theirs = Path(tempfile.gettempdir()) / "Test Program.app", next(Path(sys.base_prefix).rglob("Python.app"))
    if not app.exists():
        shutil.copytree(theirs, app, symlinks=True)
        info = app / "Contents" / "Info.plist"
        info.write_bytes(plistlib.dumps({**plistlib.loads(info.read_bytes()), "CFBundleIdentifier": "org.example.test", "CFBundleName": "Test Program"}))
        subprocess.run(["codesign", "--force", "--deep", "-s", "-", str(app)], check=True, capture_output=True)
    return str(app / "Contents" / "MacOS" / "Python")


class Window:
    """The test window. No child of ours, for whatever the core has started counts as Khubin."""

    def __init__(self, second: bool = False):
        self._folder = Path(tempfile.mkdtemp())
        self._log, self._pipe = self._folder / "log", self._folder / "wishes"
        self._log.touch()
        os.mkfifo(self._pipe)
        words = [test_program(), str(HERE / "window.py"), str(self._log), str(self._pipe), *(["second"] if second else [])]
        subprocess.run(["/bin/sh", "-c", '"$@" >/dev/null 2>&1 &', "sh", *words], check=True,
                       env={**ENV, "PYTHONHOME": sys.base_prefix, "PYTHONPATH": os.pathsep.join([str(ROOT), *(p for p in sys.path if p.endswith("site-packages"))])})
        self.now = self.until("read", 0, 15)

    def got(self, since: float = 0.0) -> list[dict]:
        return [e for line in self._log.read_text("utf-8").splitlines(keepends=True) if line.endswith("\n") and (e := json.loads(line))["at"] >= since]

    def until(self, event: str, since: float, seconds: float = 4) -> dict:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if found := [e for e in self.got(since) if e["event"] == event]:
                return found[-1]
            time.sleep(0.005)
        raise TimeoutError(f"the window says nothing of {event}")

    def tell(self, word: str) -> dict:
        since = time.monotonic()
        with open(self._pipe, "w") as pipe:
            pipe.write(word + "\n")
        self.now = self.until("painted" if word.startswith("paint") else "read", since) if word != "quit" else {}
        return self.now
