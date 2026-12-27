"""The whole Khubin as an app on a real Mac, as far as macOS itself has a say in it: opened by a double click, opened once more, ended from outside, started
with the login. The real core and the real bar; stand-ins for the driver, the ears and the AI.

    KHUBIN_REAL_DESKTOP=yes python -m tests.real.mac_core [folder for pictures]

It makes a small app of the Python that runs this. The one that people get has a launcher instead (packaging/mac), which takes the place of itself in the same way."""
from __future__ import annotations

import asyncio
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ID = "io.github.yesdoo.khubin.trial"


def inside() -> int:
    """What runs in the app."""
    from khubin import host
    from khubin.core import app as A
    from khubin.core.brain import ScriptedBrain
    from khubin.core.mind import Mind

    note = open(os.environ["TRIAL"] + "/notes", "a", buffering=1)
    say = lambda **what: note.write(json.dumps(what) + "\n")                    # noqa: E731

    class NoEyes:
        async def start(self):
            return False

        async def close(self):
            pass

    class Trial(A.App):
        def helper_command(self, name):
            return super().helper_command(name) if name == "ui" else [host.python(), str(PROJECT / "tests/stub_helper.py"), name]

        def show(self, focus=True, age=0):
            say(show=True, age=age)
            super().show(focus, age)

        def _on_ui(self, event, p, data):
            if event in ("submit", "wanted", "ready", "hotkey", "keyboard", "quit"):
                say(ui=event, p=p)
            super()._on_ui(event, p, data)
    A.Eyes, A.brain.load = NoEyes, lambda: ScriptedBrain
    say(pid=os.getpid(), age=host.our_age(), trouble=host.trouble(), program=sys.executable)
    try:
        say(login_before=host.login_is_on())
        host.login_switch(True)
        say(login_on=host.login_is_on())
        host.login_switch(False)
        say(login_off=not host.login_is_on())
    except Exception as e:
        say(login_error=repr(e))

    async def run() -> int:
        begun = time.perf_counter()
        check_in = host.check_in

        def timed(*a):
            t = time.perf_counter()
            by_login = check_in(*a)
            say(by_login=by_login, check_in_ms=round((time.perf_counter() - t) * 1000))
            return by_login
        host.check_in = timed
        app = Trial()
        app.settings.set("first", {"agreed": 1, "past": [], "done": True})              # or its window would come instead of the bar
        app.settings.set("fetch_speech", False)
        app.mind = app.session.mind = Mind(lambda: ScriptedBrain(['done "ok"\n'] * 20))
        code = await app.run(show=True)
        say(ended=code, after_s=round(time.perf_counter() - begun, 1))
        return code
    return asyncio.run(run())


def make_app(at: Path) -> Path:
    app = at / "Khubin Trial.app"
    (app / "Contents/MacOS").mkdir(parents=True)
    python = Path(sys.base_prefix) / "Resources/Python.app/Contents/MacOS/Python"
    shutil.copy2(python, app / "Contents/MacOS/Khubin")
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": ID, "CFBundleName": "Khubin Trial", "CFBundleExecutable": "Khubin", "LSUIElement": True,
                                                              "CFBundlePackageType": "APPL", "CFBundleVersion": "1", "LSMinimumSystemVersion": "15.0"}))
    subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True)
    return app


async def outside(pictures: str) -> int:
    from . import mac_ui as M                   # it refuses to be loaded on a computer that somebody uses
    M.NSApplication.sharedApplication().setActivationPolicy_(M.NSApplicationActivationPolicyAccessory)
    M.OUT, trial = Path(pictures).resolve(), Path(tempfile.mkdtemp(prefix="khubin-trial-"))
    app = make_app(Path.home() / "Applications" if (Path.home() / "Applications").is_dir() else trial)
    env = {"TRIAL": str(trial), "STUB_LOG": str(trial / "log"), "PYTHONPATH": os.pathsep.join([str(PROJECT), *(p for p in sys.path if "site-packages" in p)])}

    def start(*args: str) -> None:
        subprocess.run(["open", *(x for k, v in env.items() for x in ("--env", f"{k}={v}")), *args, str(app), "--args", "-m", "tests.real.mac_core", "app"], check=True, timeout=30)

    def notes() -> list[dict]:
        return [json.loads(line) for line in (trial / "notes").read_text().splitlines()] if (trial / "notes").exists() else []

    def said(key: str, value=None) -> list[dict]:
        return [n for n in notes() if key in n and (value is None or n[key] == value)]
    b = M.Bench()
    await b.start_other()
    begun = time.monotonic()
    start("--stderr", str(trial / "stderr"))
    ready = await b.until(lambda: said("ui", "ready") and said("show"), 40)
    M.report("it_opens_with_its_bar", ready, after_s=round(time.monotonic() - begun, 1), notes=notes(), stderr=(trial / "stderr").read_text()[-1500:])
    if not ready:
        return 1
    pid = said("pid")[0]["pid"]
    await asyncio.sleep(2.5)
    M.picture("core-opened")
    await M.keys("\x1b")
    seen = []
    for n in (1, 2):
        await b.fresh()
        before = len(said("show"))
        start()                                 # macOS starts nothing, and tells the one that runs
        came = await b.until(lambda: len(said("show")) > before, 5)
        await asyncio.sleep(1)
        M.picture(f"core-opened-again-{n}")
        await M.keys(f"{'xy'[n - 1]}\r")
        await asyncio.sleep(0.6)
        front = M.front()
        await M.keys("k")
        typed = await b.until(lambda: b.last("text") == "k")
        seen.append({"shown": came, "submitted": said("ui", "submit")[-1:], "front_is_the_other": front == b.other.pid, "keys_go_there": typed})
    M.report("opened_once_more", all(s["shown"] and s["submitted"] == [{"ui": "submit", "p": {"text": "xy"[i]}}] and s["keys_go_there"] for i, s in enumerate(seen)), seen=seen)
    before = len(notes())
    await M.keys("j", "ctrl", "cmd")
    M.report("the_shortcut_reaches_the_core", await b.until(lambda: any(n.get("ui") == "hotkey" for n in notes()[before:]), 3))
    usage = subprocess.run(["ps", "-o", "%cpu=,rss=,time=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    children = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
    M.script(f'tell application id "{ID}" to quit')
    ended = await b.until(lambda: said("ended"), 10)
    await asyncio.sleep(1)
    left = [c for c in children if subprocess.run(["ps", "-p", c], capture_output=True).returncode == 0]
    M.report("it_ends_when_macos_asks", ended and not left, ended=said("ended"), left=left, helpers=len(children), cpu_rss_time=usage, stderr=(trial / "stderr").read_text()[-1500:])
    login = {k: v for n in notes() for k, v in n.items() if k.startswith("login")}
    M.report("starting_with_the_login", login.get("login_on") and login.get("login_off"), **login)
    b.other.stdin.close()
    return bool(M.FAILED)


if __name__ == "__main__":
    raise SystemExit(inside() if sys.argv[1:] == ["app"] else asyncio.run(outside(sys.argv[1] if len(sys.argv) > 1 else "mac-core-pictures")))
