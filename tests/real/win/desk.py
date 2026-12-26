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
NO_WINDOW = 0x08000000                  # as the core starts its helpers: else each of them opens a black window when we have none ourselves
ENV = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONUTF8": "1"}


# ------------------------------------------------------------------ other processes


class Helper:
    """A module of this folder as a process. It says one line of JSON for each thing that happens; it hears lines too."""

    def __init__(self, module: str, *args: str) -> None:
        self.process = subprocess.Popen([sys.executable, "-m", module, *args], env=ENV, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        text=True, encoding="utf-8", creationflags=NO_WINDOW)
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
        plain = more if isinstance(more, (int, float, str, list, dict, type(None))) else repr(more)
        self.lines.append({"check": self.name, "what": what, "good": bool(good), "more": plain})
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


def start_as_people_do(command: list[str]) -> int:
    """Starts a program with the rights that people have, although we run as administrator: Windows' "normal user" at the medium level. (The task scheduler
    does not do it for the account of GitHub's machines.) Returns its process."""
    P, D = C.c_void_p, C.c_uint32
    kernel, advapi = C.WinDLL("kernel32", use_last_error=True), C.WinDLL("advapi32", use_last_error=True)

    class Startup(C.Structure):
        _fields_ = [("size", D), ("names", P * 3), ("numbers", D * 8), ("show", C.c_uint16), ("more", C.c_uint16), ("bytes", P), ("handles", P * 3)]

    class Started(C.Structure):
        _fields_ = [("process", P), ("thread", P), ("pid", D), ("tid", D)]

    class Level(C.Structure):
        _fields_ = [("sid", P), ("attributes", D)]

    def must(library: Any, name: str, takes: list, *args: Any) -> None:
        f = getattr(library, name)
        f.argtypes, f.restype = takes, C.c_int32
        if not f(*args):
            raise C.WinError(C.get_last_error(), name)
    ours, level, token, medium, begun = P(), P(), P(), P(), Started()
    must(advapi, "OpenProcessToken", [P, D, P], P(-1), 1 | 2 | 8, C.byref(ours))
    must(advapi, "SaferCreateLevel", [D, D, D, P, P], 2, 0x20000, 1, C.byref(level), None)
    must(advapi, "SaferComputeTokenFromLevel", [P, P, P, D, P], level, ours, C.byref(token), 0, None)
    must(advapi, "ConvertStringSidToSidW", [C.c_wchar_p, P], "S-1-16-8192", C.byref(medium))
    must(advapi, "SetTokenInformation", [P, C.c_int, P, D], token, 25, C.byref(Level(medium.value, 0x20)), 16 + 12)
    must(advapi, "CreateProcessAsUserW", [P, P, C.c_wchar_p, P, P, C.c_int, D, P, C.c_wchar_p, P, P],
         token, None, subprocess.list2cmdline(command), None, None, 0, 0x08000000, None, None, C.byref(Startup(size=C.sizeof(Startup))), C.byref(begun))
    kernel.CloseHandle(P(begun.thread))
    return begun.pid
