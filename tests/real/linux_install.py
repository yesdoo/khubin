#!/usr/bin/env python3
"""The life of Khubin on somebody's Ubuntu, for real: one line in a terminal installs it from a release, it runs on a desktop, brings a new version of itself,
refuses one that is not ours, and is removed again without leaving anything.

    KHUBIN_REAL_DESKTOP=yes python3 tests/real/linux_install.py          (on a machine that nobody uses: it needs a DISPLAY with nothing on it)

GitHub is a folder with a small server in front of it, and the key is one that this program makes. HOME is a new folder. Prints one line for each step."""
from __future__ import annotations

import functools
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
    raise SystemExit("It installs and starts programs: only with KHUBIN_REAL_DESKTOP=yes, on a computer that nobody uses.")

WORK = Path(tempfile.mkdtemp(prefix="khubin-install-"))
HOME, PAGE, SOURCE = WORK / "home of ใครสักคน", WORK / "page", WORK / "source"
KHUBIN = HOME / ".local/bin/khubin"
ENV = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "PYTHON", "KHUBIN_REAL"))} | {"HOME": str(HOME), "XDG_RUNTIME_DIR": str(WORK / "run"), "LANG": "C.UTF-8"}


def step(words: str, began: float | None = None) -> None:
    print(f"ok  {words}" + (f"  ({time.monotonic() - began:.1f} s)" if began else ""), flush=True)


def run(*command: str | Path, env: dict = ENV, cwd: Path = WORK, **more) -> subprocess.CompletedProcess:
    done = subprocess.run(command, env=env, cwd=cwd, capture_output=True, text=True, timeout=900, **more)
    if done.returncode:
        raise SystemExit(f"FAILED {' '.join(map(str, command))[:200]}\n{done.stdout[-3000:]}\n{done.stderr[-3000:]}")
    return done


def publish(version: str, key: Path) -> None:
    """With the tools that make a real release. For Mac and Windows it has something, too, that nobody here fetches."""
    init = SOURCE / "khubin/__init__.py"
    init.write_text(re.sub(r'__version__ = "[^"]*"', f'__version__ = "{version}"', init.read_text()))
    (SOURCE / "packaging/news.json").write_text(json.dumps({"version": version, "th": "ทดลอง", "en": "A trial"}))
    run("git", "add", "-A", cwd=SOURCE)
    dist = PAGE / f"releases/download/v{version}"
    run(sys.executable, "packaging/linux/build.py", "--out", dist, cwd=SOURCE)
    for name in ("Khubin-mac.dmg", "Khubin-Setup.exe", "Khubin-Setup-arm64.exe"):
        (dist / name).write_text(name)
    run(sys.executable, "tools/release.py", dist, "--tag", f"v{version}", env=ENV | {"UPDATE_KEY": key.read_text()}, cwd=SOURCE)
    latest = PAGE / "releases/latest/download"
    shutil.rmtree(latest, ignore_errors=True)
    shutil.copytree(dist, latest)


def status() -> dict[str, object]:
    said = subprocess.run([KHUBIN, "status"], env=ENV, capture_output=True, text=True).stdout
    return {k: json.loads(v) for k, v in (line.split(None, 1) for line in said.splitlines())}


def until(what: str, ready, seconds: float) -> dict[str, object]:
    end, last = time.monotonic() + seconds, {}
    while time.monotonic() < end:
        last = status()
        if ready(last):
            return last
        time.sleep(0.3)
    for log in (HOME / ".local/state/khubin").glob("*.log"):
        print(f"--- {log.name}\n{log.read_text()[-4000:]}")
    raise SystemExit(f"FAILED {what}: {last}")


def ours() -> list[str]:
    """Processes that run something of this home."""
    out = []
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            line = p.read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if str(HOME / ".local/share/khubin") in line:
            out.append(line)
    return out


def main() -> None:
    for d in (HOME, PAGE, WORK / "run"):
        d.mkdir(mode=0o700)
    shutil.copytree(ROOT, SOURCE, ignore=shutil.ignore_patterns(".git", "__pycache__", "models", "bench", "tests"))
    run("git", "init", "-q", cwd=SOURCE)
    quiet = type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(quiet, directory=str(PAGE)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site = f"http://127.0.0.1:{server.server_port}/releases"
    for f in ("install.sh", "khubin/update.py"):
        (SOURCE / f).write_text((SOURCE / f).read_text().replace("https://github.com/yesdoo/khubin/releases", site))
    run(sys.executable, "tools/release_key.py", WORK / "key", cwd=SOURCE)
    publish("1.0", WORK / "key")

    t = time.monotonic()
    said = run("bash", "-c", f"wget -qO- {site}/latest/download/install.sh | bash").stdout
    size = sum(f.stat().st_size for f in (HOME / ".local").rglob("*") if f.is_file() and not f.is_symlink()) / 1e6
    step(f"installed with one line, {size:.0f} MB" + (" and the models that were there" if "KHUBIN_MODELS" in ENV else " with the models"), t)
    print("\n".join(f"      {line}" for line in said.splitlines() if line.strip()))

    t = time.monotonic()
    log = (WORK / "khubin.out").open("w")
    subprocess.Popen([KHUBIN], env=ENV, stdout=log, stderr=log, start_new_session=True)
    now = until("it did not start", lambda s: s.get("ready"), 90)
    if not (all(now["parts"].values()) and len(now["parts"]) == 3 and now["version"] == "1.0"):
        raise SystemExit(f"FAILED a part is missing: {now}")
    step("it runs with all its parts", t)

    publish("1.1", WORK / "key")
    t, old = time.monotonic(), now["pid"]
    run(KHUBIN, "update")
    now = until("the update did not come", lambda s: s.get("version") == "1.1" and s.get("ready"), 240)
    if now["pid"] == old or not all(now["parts"].values()):
        raise SystemExit(f"FAILED after the update: {now}")
    step("it has brought version 1.1 and runs again", t)
    if left := [line for line in ours() if "/versions/1.0-" in line]:
        raise SystemExit(f"FAILED still running: {left}")
    if names := [p.name for p in (HOME / ".local/share/khubin/versions").iterdir() if not p.name.startswith("1.1-")]:
        raise SystemExit(f"FAILED left behind: {names}")
    step("nothing of version 1.0 is left")

    before = [(SOURCE / f).read_text() for f in ("install.sh", "khubin/update.py")]
    for text, f in zip(before, ("install.sh", "khubin/update.py")):             # somebody who can write to the page, but has another key
        (SOURCE / f).write_text(re.sub(r"[0-9a-f]{64}", "", text) if f == "install.sh" else re.sub(r'^KEYS: .*$', "KEYS: tuple[str, ...] = ()", text, flags=re.M))
    run(sys.executable, "tools/release_key.py", WORK / "their key", cwd=SOURCE)
    publish("1.2", WORK / "their key")
    run(KHUBIN, "update")
    now = until("a foreign release was not refused", lambda s: s["update"]["state"] == "failed", 60)
    if now["update"]["why"] != "stranger" or now["version"] != "1.1":
        raise SystemExit(f"FAILED {now}")
    step("a release with another signature is refused")

    neighbour = HOME / ".local/share/tandem/keep"
    neighbour.parent.mkdir()
    neighbour.touch()
    run("bash", HOME / ".local/share/khubin/current/app/install.sh", "--uninstall", "--all")
    time.sleep(1)
    left = [str(p.relative_to(HOME)) for p in HOME.rglob("*khubin*")] + ours()
    if left or not neighbour.exists():
        raise SystemExit(f"FAILED left behind: {left}")
    step("removed, with everything that belonged to it")


try:
    main()
finally:
    subprocess.run([KHUBIN, "quit"], env=ENV, capture_output=True) if KHUBIN.exists() else None
    shutil.rmtree(WORK, ignore_errors=True)
