#!/usr/bin/env python3
"""The finished Khubin for Mac or Windows brings a new version of itself: as people have it, with its own installer, driver and bar.

    python tests/real/app_update.py source 1.0.0     changes the source folder: this version, a key made here, and GitHub on this computer
    ... build the download with packaging/, and move it to releases/1.0.0/
    python tests/real/app_update.py source 1.1.0     and the same once more
    KHUBIN_REAL_DESKTOP=yes python tests/real/app_update.py run Khubin-mac.dmg | Khubin-Setup.exe | Khubin-Setup-arm64.exe

Only for machines that are thrown away afterwards (.github/workflows/update.yml): it installs, and what it writes into the source folder must never be committed."""
from __future__ import annotations

import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.stdout.reconfigure(encoding="utf-8")
RELEASES, KEY = ROOT / "releases", ROOT.parent / "khubin-trial-key"
PORT = 8765
SITE = f"http://127.0.0.1:{PORT}/releases"
OLD, NEW = "1.0.0", "1.1.0"
MAC = sys.platform == "darwin"
if MAC:
    KHUBIN = Path("/Applications/Khubin.app/Contents/MacOS/Khubin")
else:
    HOME = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Khubin"
    KHUBIN = HOME / "bin/khubin.exe"


def run(*command: object, seconds: float = 300, **more) -> str:
    done = subprocess.run([str(c) for c in command], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=seconds, **more)
    if done.returncode:
        raise SystemExit(f"FAILED {command}: {done.stdout[-2000:]} {done.stderr[-2000:]}")
    return done.stdout


def source(version: str) -> None:
    init = ROOT / "khubin/__init__.py"
    init.write_text(re.sub(r'__version__ = "[^"]*"', f'__version__ = "{version}"', init.read_text("utf-8")), "utf-8")
    (ROOT / "packaging/news.json").write_text(json.dumps({"version": version, "th": "ทดลอง", "en": "A trial"}), "utf-8")
    if not KEY.exists():
        for f in ("install.sh", "khubin/update.py"):
            text = (ROOT / f).read_text("utf-8").replace("https://github.com/yesdoo/khubin/releases", SITE)
            (ROOT / f).write_text(text, "utf-8", newline="\n")
        run(sys.executable, "tools/release_key.py", KEY, cwd=ROOT)


def install(file: Path) -> None:
    if MAC:
        folder = ROOT.parent / "mounted"
        folder.mkdir()
        run("/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", folder, file)
        run("/usr/bin/ditto", folder / "Khubin.app", KHUBIN.parents[2])
        run("/usr/bin/hdiutil", "detach", "-force", folder)
        run("/usr/bin/open", KHUBIN.parents[2])
    else:
        run(file, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART")
        subprocess.Popen([HOME / "khubinw.exe"], cwd=HOME)


def status() -> dict:
    if not KHUBIN.exists():
        return {}
    try:
        said = subprocess.run([KHUBIN, "status"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20).stdout
        return {k: json.loads(v) for k, v in (line.split(None, 1) for line in said.splitlines() if line.strip())}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}                                   # in the middle of being exchanged


def until(what: str, ready, seconds: float) -> dict:
    end, last = time.monotonic() + seconds, None
    while time.monotonic() < end:
        now = status()
        if now != last:
            print(f"      {time.strftime('%X')} {json.dumps(now, ensure_ascii=False)[:300]}", flush=True)
            last = now
        if now and ready(now):
            return now
        time.sleep(0.5)
    for log in (Path.home() / "Library/Logs/Khubin", Path(os.environ.get("LOCALAPPDATA", "/nowhere")) / "Khubin/Logs"):
        for f in log.glob("*.log"):
            print(f"--- {f.name}\n{f.read_text('utf-8', 'replace')[-5000:]}")
    raise SystemExit(f"FAILED {what}")


def publish(name: str) -> None:
    """Version 1.1.0, by the tools that make a real release. For the other systems it has something that nobody here fetches."""
    dist = RELEASES / "download" / f"v{NEW}"
    dist.mkdir(parents=True)
    for f in ("Khubin-mac.dmg", "Khubin-Setup.exe", "Khubin-Setup-arm64.exe", "Khubin-linux.tar.gz", "install.sh"):
        shutil.copy(RELEASES / NEW / name, dist) if f == name else (dist / f).write_text(f)
    run(sys.executable, "tools/release.py", dist, "--tag", f"v{NEW}", cwd=ROOT, env=os.environ | {"UPDATE_KEY": KEY.read_text(), "PYTHONUTF8": "1"})
    shutil.copytree(dist, RELEASES / "latest/download")
    quiet = type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), functools.partial(quiet, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()


def update(name: str) -> None:
    if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
        raise SystemExit("It installs programs: only with KHUBIN_REAL_DESKTOP=yes, on a computer that nobody uses.")
    publish(name)
    install(RELEASES / OLD / name)
    now = until("it did not start", lambda s: s.get("ready"), 120)
    print(f"ok  {now['version']} runs, parts {now['parts']}", flush=True)
    assert now["version"] == OLD
    t, old = time.monotonic(), now["pid"]
    run(KHUBIN, "update")
    now = until("the update did not come", lambda s: s.get("version") == NEW and s.get("ready"), 300)
    assert now["pid"] != old
    print(f"ok  {NEW} runs {time.monotonic() - t:.0f} s after the click, parts {now['parts']}", flush=True)
    if MAC:
        run("/usr/bin/codesign", "--verify", "--deep", "--strict", KHUBIN.parents[2])
        assert not list(Path("/Applications").glob(".Khubin-update-*")), "something was left"
    run(KHUBIN, "update")
    until("it asked again and did not say that it is the newest", lambda s: s["update"]["state"] == "current", 60)
    run(KHUBIN, "quit")
    print("ok  it knows that it is the newest", flush=True)


if __name__ == "__main__":
    {"source": source, "run": update}[sys.argv[1]](sys.argv[2])
