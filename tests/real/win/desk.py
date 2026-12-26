"""What the checks need of a real desktop: windows that write down what reaches them, somebody else's hand, a stand-in for our own ui, and a
runner in which nothing can hang for longer than it is allowed to."""
from __future__ import annotations

import ctypes as C
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[3]
ENV = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONUTF8": "1"}


# ------------------------------------------------------------------ other processes


class Helper:
    """A module of this folder as a process. It says one line of JSON for each thing that happens; it hears lines too."""

    def __init__(self, module: str, *args: str) -> None:
        self.process = subprocess.Popen([sys.executable, "-m", module, *args], env=ENV, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.said: list[dict] = []
        self._news = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.process.stdout:
            with self._news:
                self.said.append(json.loads(line))
                self._news.notify_all()

    def wait(self, right: Callable[[dict], bool], seconds: float = 10) -> dict:
        with self._news:
            if not self._news.wait_for(lambda: any(map(right, self.said)), seconds):
                raise TimeoutError(f"nothing of that kind came: {self.said[-5:]}")
            return next(m for m in reversed(self.said) if right(m))

    def ask(self, **m: Any) -> None:
        self.process.stdin.write(json.dumps(m) + "\n")
        self.process.stdin.flush()

    def end(self) -> None:
        self.process.kill()


def until(true: Callable[[], Any], seconds: float = 5.0) -> Any:
    """What it says as soon as that is something, or at last."""
    begun = time.monotonic()
    while not (found := true()) and time.monotonic() - begun < seconds:
        time.sleep(0.02)
    return found


# ------------------------------------------------------------------ the checks


class Report:
    def __init__(self, folder: Path, name: str) -> None:
        self.folder, self.name, self.lines, self.failed = folder, name, [], 0

    def __call__(self, what: str, good: bool, more: Any = "") -> None:
        self.failed += not good
        self.lines.append({"check": self.name, "what": what, "good": bool(good), "more": more if isinstance(more, (int, float, str, list, dict, type(None))) else repr(more)})
        print(f"{'ok  ' if good else 'FAIL'}  {self.name}: {what}   {more}", flush=True)

    def note(self, what: str, more: Any) -> None:
        self.lines.append({"check": self.name, "what": what, "good": None, "more": more})
        print(f"      {self.name}: {what}   {more}", flush=True)


def run(module: str, checks: dict[str, tuple[Callable[[Report], None], float]]) -> int:
    """Each check in a process of its own with a time limit (seconds): one that hangs says where every thread stands, and the next one goes on.
    `python -m MODULE OUT [names]` is the runner, `python -m MODULE OUT --one NAME` such a process."""
    out, *names = sys.argv[1:]
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    if names and names[0] == "--one":
        return _one(folder, names[1], *checks[names[1]])
    bad = []
    for name in names or checks:
        print(f"\n== {name} (at most {checks[name][1]:g} s)", flush=True)
        begun = time.monotonic()
        p = subprocess.Popen([sys.executable, "-X", "faulthandler", "-m", module, out, "--one", name], env=ENV, cwd=ROOT)
        try:
            code = p.wait(checks[name][1] + 20)
        except subprocess.TimeoutExpired:
            code = "hung"
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, timeout=20)
        print(f"== {name}: {code} after {time.monotonic() - begun:.1f} s", flush=True)
        if code:
            bad.append(name)
    print("\nnot all well in: " + ", ".join(bad) if bad else "\nall well", flush=True)
    return len(bad)


def _one(folder: Path, name: str, check: Callable[[Report], None], limit: float) -> int:
    import faulthandler
    faulthandler.dump_traceback_later(limit, exit=True)
    r = Report(folder, name)
    try:
        check(r)
    except Exception:
        r("ran to its end", False, traceback.format_exc()[-1500:])
    (folder / f"{name}.json").write_text(json.dumps(r.lines, ensure_ascii=False, indent=1), "utf-8")
    sys.stdout.flush()
    os._exit(1 if r.failed else 0)


def lone_pid(window: int) -> int:
    pid = C.c_uint32()
    C.windll.user32.GetWindowThreadProcessId(C.c_void_p(window), C.byref(pid))
    return pid.value
