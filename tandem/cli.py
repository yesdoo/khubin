"""The `tandem` command."""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys

from . import __version__
from .paths import socket_path


class NotRunning(Exception):
    pass


class Line:
    """A plain connection to a running Tandem."""

    def __init__(self, timeout: float | None = 10):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.settimeout(timeout)
        try:
            self.s.connect(str(socket_path()))
        except (FileNotFoundError, ConnectionRefusedError) as e:
            raise NotRunning from e
        self.f = self.s.makefile("rb")
        self.n = 0

    def ask(self, method: str, **p) -> dict:
        self.n += 1
        self.s.sendall(json.dumps({"id": self.n, "m": method, "p": p}, ensure_ascii=False).encode() + b"\n")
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


def complain(key: str) -> str:
    """Say what is wrong, in the person's language."""
    from .core.settings import Settings
    from .core.texts import tr
    text = tr(Settings()["language"], key)
    print(text, file=sys.stderr)
    return text


COMMANDS = ("run", "background", "toggle", "show", "hide", "stop", "status", "watch", "quit", "doctor", "say")


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tandem", description="Run your Linux desktop by talking or typing.",
                                 epilog='Any other words are a request: tandem "open Chrome and look up the weather"')
    ap.add_argument("--version", action="version", version=f"Tandem {__version__}")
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
        elif cmd == "watch":
            line.ask("watch")
            line.s.settimeout(None)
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
        print(f"Tandem: {e}", file=sys.stderr)
        return 1
    return 0


def run(show: bool) -> int:
    """Start Tandem, or bring the bar of a running one to the screen. In the background it only waits for the shortcut."""
    try:
        running = Line()
        if show:
            running.ask("show")
        return 0
    except NotRunning:
        pass
    if not os.environ.get("DISPLAY"):
        complain("no_screen")
        return 2
    import asyncio

    from .core.app import App, tell_desktop
    if os.environ.get("XDG_SESSION_TYPE") == "wayland":     # there we would see and reach only some of the windows
        tell_desktop(complain("wayland"))
        return 2
    return asyncio.run(App().run(show))
