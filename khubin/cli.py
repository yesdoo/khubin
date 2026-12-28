"""The `khubin` command."""
from __future__ import annotations

import argparse
import contextlib
import json
import sys

from . import __version__, host
from .host import NotRunning


class Line:
    """A plain connection to a running Khubin."""

    def __init__(self, timeout: float | None = 10):
        self.f = host.connect(timeout)
        self.n = 0

    def ask(self, method: str, **p) -> dict:
        self.n += 1
        self.f.write(json.dumps({"id": self.n, "m": method, "p": p}, ensure_ascii=False).encode() + b"\n")
        self.f.flush()
        while line := self.f.readline():
            m = json.loads(line)
            if m.get("id") == self.n:
                if not m["ok"]:
                    raise RuntimeError(m.get("msg") or m.get("err"))
                return m["r"]
        raise NotRunning

    def events(self):
        while line := self.f.readline():
            m = json.loads(line)
            if "e" in m:
                yield m["e"], m["p"]


def status() -> dict:
    """What the Khubin that runs says of itself, {} when none does."""
    try:
        return Line().ask("status")
    except (NotRunning, RuntimeError, OSError):
        return {}


def complain(key: str) -> str:
    """Say what is wrong, in the person's language."""
    from .core.settings import Settings
    from .core.texts import tr
    text = tr(Settings()["language"], key)
    print(text, file=sys.stderr)
    return text


COMMANDS = ("run", "background", "toggle", "show", "hide", "stop", "status", "watch", "quit", "doctor", "update", "report", "say")


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="khubin", description="Run your desktop by talking or typing.",
                                 epilog='Any other words are a request: khubin "open Chrome and look up the weather"')
    ap.add_argument("--version", action="version", version=f"Khubin {__version__}")
    ap.add_argument("words", nargs="*", metavar="command", help=" | ".join(COMMANDS))
    return ap


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    words = a.words or ["run"]
    if words[0] in COMMANDS and (len(words) == 1 or words[0] == "say"):
        cmd, rest = words[0], words[1:]
    else:
        cmd, rest = "say", words
    if cmd in ("run", "background"):
        return run(show=cmd == "run")
    if cmd == "doctor":
        from .doctor import main as doctor
        return doctor()
    if cmd == "report":
        from .report import main as report
        return report()
    try:
        line = Line()
        if cmd == "say":
            if not rest:
                complain("say_what")
                return 2
            line.ask("show", focus=False)
            line.ask("submit", text=" ".join(rest))
        elif cmd == "status":
            for k, v in line.ask("status").items():
                print(f"{k:8} {json.dumps(v, ensure_ascii=False)}")
        elif cmd == "update":
            if not line.ask("update")["possible"]:
                complain("update_not_here")
                return 1
        elif cmd == "watch":
            line.ask("watch")
            line.f.settimeout(None)
            for event, p in line.events():
                print(event, json.dumps(p, ensure_ascii=False), flush=True)
        else:
            line.ask(cmd)
    except NotRunning:
        complain("not_running")
        return 3
    except KeyboardInterrupt:
        return 130
    except (RuntimeError, OSError) as e:
        print(f"Khubin: {e}", file=sys.stderr)
        return 1
    return 0


def run(show: bool) -> int:
    """Start Khubin, or bring the bar of a running one to the screen. In the background it only waits for the shortcut."""
    try:
        running = Line()
        if show:
            running.ask("show")
        return 0
    except NotRunning:
        pass
    except OSError as e:                        # it hangs, or another person of this computer sits where ours should be
        text = complain("no_start")
        print(f"Khubin: {e}", file=sys.stderr)
        host.notify(text)
        return 1
    if why := host.trouble():
        text = complain(why)
        if why != "no_screen":                  # then nobody could see it either
            host.notify(text)
        return 2
    import asyncio
    try:
        from .core.app import App
        return asyncio.run(App().run(show))
    except Exception as e:                      # started from a menu there is no terminal, and nobody would ever hear of it
        import traceback
        with contextlib.suppress(Exception):
            host.state_dir().mkdir(parents=True, exist_ok=True)
            with open(host.state_dir() / "khubin.log", "a", encoding="utf-8") as f:
                traceback.print_exception(e, file=f)
        with contextlib.suppress(Exception):
            host.notify(complain("no_start"))
        raise
