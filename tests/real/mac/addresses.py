"""KHUBIN_REAL_DESKTOP=yes python -m tests.real.mac.addresses MINUTES [Safari | "Google Chrome"] [SECONDS ...]: does the address that was typed open, with Enter
right behind it? The real driver writes into the address bar of a browser that knows addresses with the same beginning, and the title of its window says which
page it shows in the end. What the server is asked for says nothing: Safari loads what it proposes before anybody presses Enter.

SECONDS: other values for PROPOSED in driver/mac/keyboard.py, to be compared; 0 is a driver that does not wait. A line of JSON for each way, and for each
address that went wrong, into KHUBIN_REAL_OUT/addresses.jsonl."""
from __future__ import annotations

import faulthandler
import http.server
import itertools
import json
import multiprocessing
import os
import platform
import random
import re
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes" or sys.platform != "darwin":
    raise SystemExit("Only for a throw-away Mac: it takes the mouse and the keyboard.")

from AppKit import NSRunningApplication  # noqa: E402

from khubin.driver.mac import a11y_api as ax  # noqa: E402
from khubin.driver.mac.keyboard import PROPOSED  # noqa: E402
from khubin.wire import WireError  # noqa: E402

from .core import Core  # noqa: E402

OUT = Path(os.environ.get("KHUBIN_REAL_OUT", "out"))
IDS = {"Safari": "com.apple.Safari", "Google Chrome": "com.google.Chrome"}
WAYS: dict[str, dict] = {"as the core does it": {}, "with no pause": {"settle": False}, "with a new line at the end": {"settle": False, "line": True}}
DRIVER = "import khubin.driver.mac.keyboard as k; k.PROPOSED = {}; from khubin.driver.__main__ import main; raise SystemExit(main())"


class Page(http.server.BaseHTTPRequestHandler):
    """Every page sends its form by itself, so that /save stands in the address bar afterwards, as after a form of a person."""
    number = itertools.count(1)

    def do_GET(self) -> None:
        self._says(f"""<!doctype html><title>Form</title><form method=post action=/save><input name=of value="{self.path}"></form>
                       <script>setTimeout(() => document.forms[0].submit(), 300)</script>""")

    def do_POST(self) -> None:
        of = self.rfile.read(int(self.headers["Content-Length"])).decode().replace("%2F", "/").replace("%3F", "?").removeprefix("of=")
        self._says(f"<!doctype html><title>Number {next(self.number)} came from {of}.</title><h1>Thank you</h1>")

    def _says(self, page: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page.encode())

    def log_message(self, *_: Any) -> None: ...


def say(**about: Any) -> None:
    line = json.dumps(about, ensure_ascii=False)
    print(line, flush=True)
    with open(OUT / "addresses.jsonl", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def spin() -> None:
    while True:
        sum(i * i for i in range(1000))


class Browser:
    def __init__(self, name: str, port: int):
        self.name, self.port, self.pid = name, port, 0
        first = f"http://127.0.0.1:{port}/save"
        more = ["--args", "--no-first-run", "--no-default-browser-check", "--user-data-dir=/tmp/chrome-addresses", first] if "Chrome" in name else [first]
        subprocess.Popen(["open", "-a", name, *more], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.monotonic() + 90
        while not self.shows()[0]:
            if time.monotonic() > end:
                raise RuntimeError(f"{name} does not show the page")
            time.sleep(1)
            if found := NSRunningApplication.runningApplicationsWithBundleIdentifier_(IDS[name]):
                self.pid = found[0].processIdentifier()
        time.sleep(3)

    def shows(self) -> tuple[int, str]:
        """Its number, and the address that it came from."""
        try:
            w = ax.get(ax.app(self.pid), "AXMainWindow") if self.pid else None
            title = str(ax.get(w, "AXTitle")) if w is not None else ""
        except (ax.NoAnswer, ax.NotAllowed):
            title = ""
        n, of = (re.findall(r"Number (\d+) came from (.*)\.", title) or [("0", "")])[0]
        return int(n), of

    def goes(self, core: Core, path: str, settle: bool = True, line: bool = False) -> dict:
        before = self.shows()[0]
        core.new_gen()
        core.look()
        core.act("key", text="cmd+l")
        core.call("settle", gen=core.gen, after="key")
        begun = time.monotonic()
        core.act("type", text=f"127.0.0.1:{self.port}{path}" + "\n" * line)
        if settle:
            core.call("settle", gen=core.gen, after="type")
        if not line:
            core.act("key", text="enter")
        took, end = time.monotonic() - begun, time.monotonic() + 8
        while (now := self.shows())[0] in (0, before) and time.monotonic() < end:
            time.sleep(0.05)
        return {"wanted": path, "got": now[1] if now[0] not in (0, before) else "nothing new", "ms": round(1000 * took)}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    name, waits = sys.argv[2] if len(sys.argv) > 2 else "Safari", [float(w) for w in sys.argv[3:]] or [PROPOSED]
    until, n = time.monotonic() + 60 * float(sys.argv[1]), 1000
    faulthandler.dump_traceback_later(60 * float(sys.argv[1]) + 300, exit=True)
    print(platform.mac_ver()[0], flush=True)
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Page)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cores = {w: Core((sys.executable, "-c", DRIVER.format(w))) for w in waits}
    for core in cores.values():
        core.cast("awake", on=True)
    browser, got = Browser(name, server.server_address[1]), {}
    for busy in itertools.cycle((False, True)):
        if time.monotonic() > until:
            break
        burners = [multiprocessing.get_context("spawn").Process(target=spin, daemon=True) for _ in range(3 * busy)]
        for p in burners:
            p.start()
        for wait, way in random.sample(list(itertools.product(waits, WAYS)), len(waits) * len(WAYS)):
            time.sleep(random.uniform(0.2, 0.6))
            n += 1
            try:
                r = browser.goes(cores[wait], f"/send?{n}", **WAYS[way])
            except (WireError, TimeoutError) as e:
                say(wait=wait, way=way, error=repr(e))
                continue
            got.setdefault((wait, way), []).append(r)
            if r["got"] != r["wanted"]:
                cores[wait].look(save=str(OUT / f"wrong-{n}.jpg"))
                say(wait=wait, way=way, busy=busy, WRONG=True, **r)
                cores[wait].refusal(lambda: cores[wait].act("key", text="escape"))         # a question may stand there: send the form again?
        for p in burners:
            p.terminate()
    for (wait, way), all_ in sorted(got.items()):
        wrong = [r["got"] for r in all_ if r["got"] != r["wanted"]]
        say(browser=name, wait=wait, way=way, times=len(all_), wrong=len(wrong), instead=wrong[:10], half_ms=sorted(r["ms"] for r in all_)[len(all_) // 2])
    for core in cores.values():
        core.close()
    os._exit(0)


if __name__ == "__main__":
    main()
