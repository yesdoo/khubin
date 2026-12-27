"""python -m tests.real.mac.addresses [TIMES] [Safari | "Google Chrome"]: does the address that was typed arrive, with Enter right behind it? The real
driver writes into the address bar of a browser that knows addresses with the same beginning, and a small server on this computer says which one was asked for.
One line of JSON for each way, and for every address that went wrong, into KHUBIN_REAL_OUT/addresses.jsonl."""
from __future__ import annotations

import faulthandler
import http.server
import json
import multiprocessing
import os
import platform
import random
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from AppKit import NSRunningApplication

from khubin.driver.mac import a11y_api as ax
from khubin.wire import WireError

if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
    raise SystemExit("Only for a throw-away Mac: it takes the mouse and the keyboard.")

from .core import Core  # noqa: E402

OUT = Path(os.environ.get("KHUBIN_REAL_OUT", "out"))
IDS = {"Safari": "com.apple.Safari", "Google Chrome": "com.google.Chrome"}
SENDS = b"<!doctype html><title>Address book</title><h1>New address</h1><form method=post action=/save><input name=name><button>Save</button></form>" \
        b"<script>setTimeout(() => document.forms[0].submit(), 300)</script>"
came: list[tuple[float, str, str]] = []


class Page(http.server.BaseHTTPRequestHandler):
    """Every page sends its form by itself, so that /save stands in the address bar afterwards."""

    def do_GET(self) -> None:
        if "favicon" not in self.path and "apple-touch" not in self.path:
            came.append((time.monotonic(), "GET", self.path))
        self._says(SENDS)

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        came.append((time.monotonic(), "POST", self.path))
        self._says(b"<!doctype html><title>Thank you</title><h1>Thank you</h1>")

    def _says(self, page: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, *_: Any) -> None: ...


def say(**about: Any) -> None:
    line = json.dumps(about, ensure_ascii=False)
    print(line, flush=True)
    with open(OUT / "addresses.jsonl", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def waits(method: str, since: float, seconds: float, only: str = "") -> str:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := [p for t, m, p in list(came) if t >= since and m == method and p.startswith(only)]:
            return found[0]
        time.sleep(0.004)
    return ""


def spin() -> None:
    while True:
        sum(i * i for i in range(1000))


class Looks:
    """What accessibility says of the field that has the keyboard, every few ms."""

    def __init__(self, pid: int):
        self.seen: list[tuple[float, float, Any]] = []
        self._over, self._thread = threading.Event(), threading.Thread(target=self._look, args=(ax.app(pid),), daemon=True)
        self._thread.start()

    def _look(self, program: Any) -> None:
        while not self._over.wait(0.003):
            begun = time.monotonic()
            try:
                el = ax.get(program, "AXFocusedUIElement")
                d = ax.several(el, ("AXRole", "AXValue", "AXSelectedTextRange")) if el is not None else {}
                now: Any = d.get("AXRole"), str(d.get("AXValue"))[:80], d.get("AXSelectedTextRange")
            except (ax.NoAnswer, ax.NotAllowed) as e:
                now = type(e).__name__
            if not self.seen or self.seen[-1][2] != now:
                self.seen.append((begun, time.monotonic(), now))

    def end(self) -> list[tuple[float, float, Any]]:
        self._over.set()
        self._thread.join()
        return self.seen


class Browser:
    def __init__(self, core: Core, name: str, port: int):
        self.core, self.name, self.port, self.n = core, name, port, 1000
        first = f"http://127.0.0.1:{port}/save"
        more = ["--args", "--no-first-run", "--no-default-browser-check", "--user-data-dir=/tmp/chrome-addresses", first] if "Chrome" in name else [first]
        subprocess.Popen(["open", "-a", name, *more], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(90):
            time.sleep(1)
            core.new_gen()
            try:
                r = core.look(save=str(OUT / f"{name.split()[-1]}.jpg"))
            except WireError:                           # a machine that has just started
                continue
            if r["active"] and r["active"]["app"] == name and ("Address book" in r["active"]["title"] or "Thank you" in r["active"]["title"]):
                break
        else:
            raise RuntimeError(f"{name} does not show the page: {r['active']}")
        time.sleep(3)
        found = NSRunningApplication.runningApplicationsWithBundleIdentifier_(IDS[name])
        self.pid = found[0].processIdentifier()

    def step(self, verb: str, text: str, settle: bool = True) -> None:
        self.core.act(verb, text=text)
        if settle:
            self.core.call("settle", gen=self.core.gen, after=verb)

    def tree(self) -> None:
        """What there is to see of the proposals."""
        self.core.new_gen()
        self.core.look()
        self.step("key", "cmd+l")
        self.step("type", f"127.0.0.1:{self.port}/s")
        time.sleep(1.5)
        lines: list[str] = []

        def goes(el: Any, deep: int) -> None:
            d = ax.several(el, ("AXRole", "AXSubrole", "AXIdentifier", "AXTitle", "AXDescription", "AXValue", "AXSelected", "AXChildren"))
            if d.get("AXRole") in ("AXWebArea", "AXMenuBar") or len(lines) > 300 or deep > 9:
                return
            children = d.pop("AXChildren", [])
            lines.append("  " * deep + str({k[2:]: str(v)[:60] for k, v in d.items()}))
            for c in children:
                goes(c, deep + 1)
        try:
            program = ax.app(self.pid)
            goes(program, 0)
            el = ax.get(program, "AXFocusedUIElement")
            from HIServices import AXUIElementCopyAttributeNames
            names = AXUIElementCopyAttributeNames(el, None)[1]
            lines += ["FIELD"] + [f"{n}: {str(ax.get(el, n))[:150]}" for n in names]
        except (ax.NoAnswer, ax.NotAllowed) as e:
            lines.append(repr(e))
        (OUT / f"tree-{self.name.split()[-1]}.txt").write_text("\n".join(lines), "utf-8")
        self.core.look(save=str(OUT / f"proposals-{self.name.split()[-1]}.jpg"))
        for _ in range(2):
            self.step("key", "escape")

    def goes(self, path: str, pause: float | None, watched: bool = False, opened: bool = False, line: bool = False, short: bool = False, delete: bool = False) -> dict:
        """pause: seconds between the last letter and Enter; None: what the core does."""
        self.core.new_gen()
        self.core.look()
        if opened:                                      # another program was in front
            self.step("open", "Finder")
            self.core.look()
            self.step("open", self.name)
        path = path[:-1] if short else path             # /send?123 after /send?1234
        text = f"127.0.0.1:{self.port}{path}"
        looks = Looks(self.pid) if watched else None
        self.step("key", "cmd+l")
        begun = time.monotonic()
        refused = ""
        try:
            self.step("type", text + "\n" * line, settle=pause is None)
        except WireError as e:
            refused = str(e)
        typed = time.monotonic()
        if delete:
            self.step("key", "Delete", settle=False)
        time.sleep(max(0, typed + (pause or 0) - time.monotonic()))
        enter = time.monotonic()
        if not line:
            self.core.act("key", text="enter")
        done = time.monotonic()
        got = waits("GET", begun if line else enter, 5)
        out = {"wanted": path, "got": got, "type_ms": round(1000 * (typed - begun)), "enter_ms": round(1000 * (done - enter)), "refused": refused}
        if looks:
            time.sleep(0.1)
            seen = looks.end()
            shown = next((t for t, _, now in seen if t > begun and now[1].removeprefix("http://") == text), None)
            out |= {"shown_ms": shown and round(1000 * (shown - typed)), "seen": [[round(1000 * (t - typed)), round(1000 * (u - t)), now] for t, u, now in seen],
                    "enter_at": round(1000 * (enter - typed))}
        return out

    def back(self) -> bool:
        """To the page behind the form, whatever happened."""
        for _ in range(4):
            self.n += 1
            since = time.monotonic()
            self.core.new_gen()
            for verb, text in (("key", "cmd+l"), ("type", f"127.0.0.1:{self.port}/save?{self.n}"), ("key", "enter")):
                self.core.act(verb, text=text)
                time.sleep(0.35)
            if waits("POST", since, 4):
                return True
            time.sleep(1)
        return False


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    times, only = int(sys.argv[1]) if len(sys.argv) > 1 else 30, sys.argv[2:]
    print(platform.mac_ver()[0], flush=True)
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Page)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    core = Core()
    core.cast("awake", on=True)
    for name in only or IDS:
        faulthandler.dump_traceback_later(1500, exit=True)
        until = time.monotonic() + float(os.environ.get("KHUBIN_MINUTES", "18")) * 60 / max(1, len(only or IDS))
        b = Browser(core, name, server.server_address[1])
        ways: list[tuple[str, dict]] = [("as the core does it", dict(pause=None)), ("as the core does it, watched", dict(pause=None, watched=True)),
                                        ("0 ms", dict(pause=0.0)), ("a new line at the end", dict(pause=0.0, line=True)),
                                        ("another program was in front", dict(pause=None, opened=True)),
                                        *[(f"{ms} ms", dict(pause=ms / 1000)) for ms in (250, 300)],
                                        ("a longer one is known", dict(pause=0.0, short=True)), ("a longer one is known, delete", dict(pause=0.3, short=True, delete=True))]
        b.back()
        b.tree()
        got: dict[tuple[str, str], list[dict]] = {}
        for i in range(times):
            if time.monotonic() > until:
                break
            busy = i % 2 == 1
            burners = [multiprocessing.get_context("spawn").Process(target=spin, daemon=True) for _ in range(3)] if busy else []
            for p in burners:
                p.start()
            time.sleep(1 if busy else 0)
            for way, how in random.sample(ways, len(ways)):
                try:
                    if not waits("POST", came[-1][0] if came else 0, 1.5) and not b.back():
                        core.look(save=str(OUT / f"lost-{name.split()[-1]}-{i}.jpg"))
                        say(browser=name, way=way, round=i, lost=True, last=came[-3:])
                        continue
                    time.sleep(random.uniform(0.2, 0.5))
                    b.n += 1
                    r = b.goes(f"/send?{b.n}", **how)
                except (WireError, TimeoutError) as e:
                    say(browser=name, way=way, round=i, error=repr(e))
                    continue
                got.setdefault((way, "busy" if busy else "quiet"), []).append(r)
                if r["got"] != r["wanted"]:
                    core.look(save=str(OUT / f"wrong-{name.split()[-1]}-{r['wanted'][6:]}.jpg"))
                    say(browser=name, way=way, busy=busy, WRONG=True, **r)
                elif i < 2 and "seen" in r:
                    say(browser=name, way=way, busy=busy, **r)
            for p in burners:
                p.terminate()
        for (way, load), all_ in sorted(got.items()):
            wrong = [r["got"] for r in all_ if r["got"] != r["wanted"]]
            shown = sorted(r["shown_ms"] for r in all_ if r.get("shown_ms") is not None)
            say(browser=name, way=way, load=load, times=len(all_), wrong=len(wrong), instead=wrong[:12], type_ms=sorted(r["type_ms"] for r in all_)[len(all_) // 2],
                **({"shown_ms": [shown[0], shown[len(shown) // 2], shown[int(len(shown) * 0.95)], shown[-1]], "never_shown": len(all_) - len(shown)} if shown else {}))
        core.refusal(lambda: core.act("key", text="cmd+q"))
        time.sleep(2)
    core.close()
    faulthandler.cancel_dump_traceback_later()
    os._exit(0)


if __name__ == "__main__":
    main()
