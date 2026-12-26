"""A line to a running Khubin: its control socket (docs/DESIGN.md), with a time limit on everything.

    c = Control(desk.dir / "run/khubin/control.sock")
    c.call("submit", text="เปิดเครื่องคิดเลข")
    while event := c.next_event(5): print(event.name, event.p)
"""
from __future__ import annotations

import queue
import socket
import struct
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from khubin.wire import Conn, WireError


@dataclass
class Event:
    name: str
    p: dict = field(default_factory=dict)
    t: float = field(default_factory=time.time)


GONE = "gone"               # name of the last event: the connection has ended


class Control:
    """Raises WireError with code "timeout" or "gone" instead of ever waiting without a limit."""

    def __init__(self, path: Path, timeout: float = 4.0):
        self.timeout = timeout
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.settimeout(timeout)
        try:
            self._sock.connect(str(path))
        except OSError as e:
            self._sock.close()
            raise WireError(GONE, f"nobody answers at {path}: {e}") from None
        # From here on one thread reads and may wait for hours; a program that stopped reading must not block a writer.
        self._sock.settimeout(None)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("ll", int(timeout), 0))
        self._conn = Conn(self._sock.makefile("rb"), self._sock.makefile("wb", buffering=0))
        self._events: queue.Queue[Event] = queue.Queue()
        self._answers: dict[int, queue.Queue] = {}
        self._lock = threading.Lock()
        self._n = 0
        self.open = True
        threading.Thread(target=self._read, name="control-read", daemon=True).start()

    def _read(self) -> None:
        try:
            for m, _ in self._conn.messages():
                if "e" in m:
                    self._events.put(Event(m["e"], m.get("p") or {}))
                elif waiting := self._answers.get(m.get("id")):
                    waiting.put(m)
        except (OSError, ValueError):
            pass                                    # closed, or no longer the protocol: the same as gone
        self.open = False
        self._events.put(Event(GONE))
        for waiting in list(self._answers.values()):
            waiting.put(None)

    def call(self, method: str, *, timeout: float | None = None, **p: object) -> dict:
        with self._lock:
            self._n += 1
            n = self._n
        waiting = self._answers[n] = queue.Queue()
        try:
            if not self.open:
                raise WireError(GONE, "the connection has ended")
            try:
                self._conn.send({"id": n, "m": method, "p": p})
            except OSError as e:
                raise WireError("timeout", f"{method} could not be sent: {e}") from None
            try:
                m = waiting.get(timeout=timeout or self.timeout)
            except queue.Empty:
                raise WireError("timeout", f"{method} was not answered within {timeout or self.timeout:g} s") from None
            if m is None:
                raise WireError(GONE, f"it ended before answering {method}")
            if not m.get("ok"):
                raise WireError(m.get("err", "error"), m.get("msg", ""))
            return m.get("r") or {}
        finally:
            self._answers.pop(n, None)

    def next_event(self, timeout: float) -> Event | None:
        """The next thing `watch` tells, or None when nothing came in time."""
        try:
            return self._events.get(timeout=max(0.0, timeout))
        except queue.Empty:
            return None

    def close(self) -> None:
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._sock.close()
