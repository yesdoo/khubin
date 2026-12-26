"""Messages between Tandem's processes.

Tandem runs as one core process plus helpers (driver, ui, ears). They talk over
stdin/stdout: one JSON object per line. When the object has a "bin" number, that
many raw bytes follow the line (a picture or a piece of sound).

    request   {"id": 7, "m": "look", "p": {...}}
    answer    {"id": 7, "ok": true, "r": {...}}
              {"id": 7, "ok": false, "err": "stale", "msg": "..."}
    event     {"e": "takeover", "p": {...}}          no answer expected, either way

A helper prints its log to stderr; stdout belongs to this protocol.
"""
from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import threading
from typing import Any, BinaryIO, Callable, Iterator

MAX_LINE = 32 * 1024 * 1024
MAX_BIN = 64 * 1024 * 1024
LAST_WORDS = 3.0                # seconds a helper may live on after it has closed its output


class WireError(Exception):
    """An answer with ok=false. `code` is short and stable; the text is for people."""

    def __init__(self, code: str, message: str = "", details: dict | None = None):
        super().__init__(message or code)
        self.code = code
        self.details = details or {}


class Reply(dict):
    """The "r" object of an answer, with any raw bytes in `.data`."""

    data: bytes | None = None


def encode(obj: dict, data: bytes | memoryview | None = None) -> bytes:
    if data is not None:
        obj = {**obj, "bin": len(data)}
    line = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
    return line + bytes(data) if data is not None else line


# ------------------------------------------------------------------ helper side (threads)


class Conn:
    """The helper's end of the pipe. `send` may be called from any thread."""

    def __init__(self, rfile: BinaryIO | None = None, wfile: BinaryIO | None = None):
        if wfile is None:
            # Keep a private copy of stdout for the protocol, then point stdout at stderr,
            # so that a stray print() in any library can never corrupt the stream.
            wfile = os.fdopen(os.dup(sys.stdout.fileno()), "wb", buffering=0)
            os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        self._r = rfile if rfile is not None else sys.stdin.buffer
        self._w = wfile
        self._lock = threading.Lock()

    def send(self, obj: dict, data: bytes | None = None) -> None:
        buf = memoryview(encode(obj, data))
        with self._lock:
            try:
                while buf:
                    n = self._w.write(buf)
                    buf = buf[n if n is not None else len(buf):]
                self._w.flush()
            except (BrokenPipeError, ValueError):
                pass  # the core is gone; the reader sees end-of-file and we leave

    def event(self, name: str, data: bytes | None = None, /, **p: Any) -> None:
        self.send({"e": name, "p": p}, data)

    def answer(self, id_: int, r: dict | None = None, data: bytes | None = None) -> None:
        self.send({"id": id_, "ok": True, "r": r or {}}, data)

    def fail(self, id_: int, code: str, msg: str = "", details: dict | None = None) -> None:
        out: dict = {"id": id_, "ok": False, "err": code, "msg": msg}
        if details:
            out["details"] = details
        self.send(out)

    def messages(self) -> Iterator[tuple[dict, bytes | None]]:
        """Yield (message, bytes) until the core closes the pipe."""
        while True:
            line = self._r.readline(MAX_LINE)
            if not line:
                return
            if not line.strip():
                continue
            obj = json.loads(line)
            data = None
            n = obj.get("bin")
            if n:
                if n > MAX_BIN:
                    raise ValueError("message too large")
                data = self._r.read(n)
                if data is None or len(data) < n:
                    return
            yield obj, data


# ------------------------------------------------------------------ core side (asyncio)


class Child:
    """A helper process as seen by the core.

        ears = Child("ears", [sys.executable, "-m", "tandem.ears"], on_event=self.on_ears)
        await ears.start()
        r = await ears.call("hello")
        ears.cast("listen", on=True)
    """

    def __init__(self, name: str, argv: list[str], *, env: dict | None = None,
                 on_event: Callable[[str, dict, bytes | None], None] | None = None,
                 on_exit: Callable[[int | None], None] | None = None,
                 on_log: Callable[[str], None] | None = None):
        self.name, self.argv, self.env = name, argv, env
        self.on_event, self.on_exit, self.on_log = on_event, on_exit, on_log
        self.proc: asyncio.subprocess.Process | None = None
        self._next = 0
        self._waiting: dict[int, asyncio.Future] = {}
        self._tasks: list[asyncio.Task] = []
        self._stopping = False

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def start(self) -> None:
        self._stopping = False
        self.proc = await asyncio.create_subprocess_exec(
            *self.argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env=self.env, limit=MAX_LINE, start_new_session=True)
        if self._stopping:                      # stopped while it was being started
            self.kill()
            raise WireError("gone", f"{self.name} was stopped")
        self._tasks = [asyncio.create_task(self._read(), name=f"{self.name}-read"),
                       asyncio.create_task(self._read_log(), name=f"{self.name}-log")]

    def _write(self, buf: bytes) -> None:
        if not self.alive or self.proc.stdin.is_closing():
            raise WireError("gone", f"{self.name} is not running")
        self.proc.stdin.write(buf)

    def cast(self, event: str, data: bytes | None = None, /, **p: Any) -> bool:
        """Send without waiting. False when the helper is not running."""
        try:
            self._write(encode({"e": event, "p": p}, data))
            return True
        except WireError:
            return False

    async def call(self, method: str, data: bytes | None = None, *, timeout: float = 10.0, **p: Any) -> Reply:
        """Send and wait for the answer. Raises WireError, with code "timeout" or "gone" for a dead line."""
        self._next += 1
        id_ = self._next
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._waiting[id_] = fut
        try:
            self._write(encode({"id": id_, "m": method, "p": p}, data))
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise WireError("timeout", f"{self.name}.{method} did not answer within {timeout:g} s") from None
        finally:
            self._waiting.pop(id_, None)

    async def _read(self) -> None:
        out = self.proc.stdout
        try:
            while line := await out.readline():
                if not line.strip():
                    continue
                obj = json.loads(line)
                data = await out.readexactly(obj["bin"]) if obj.get("bin") else None
                if "e" in obj:
                    if self.on_event:
                        try:
                            self.on_event(obj["e"], obj.get("p") or {}, data)
                        except Exception:  # one bad handler must not stop the stream
                            import traceback
                            self._log("handler failed: " + traceback.format_exc())
                    continue
                fut = self._waiting.get(obj.get("id"))
                if fut and not fut.done():
                    if obj.get("ok"):
                        r = Reply(obj.get("r") or {})
                        r.data = data
                        fut.set_result(r)
                    else:
                        fut.set_exception(WireError(obj.get("err", "error"), obj.get("msg", ""), obj.get("details")))
        except Exception as e:                  # whoever cannot be understood any more is ended, or nobody would start it again
            self._log(f"broken stream: {e!r}")
            self.kill()
        try:
            code = await asyncio.wait_for(self.proc.wait(), LAST_WORDS)
        except asyncio.TimeoutError:            # it says nothing any more, but it stays
            self.kill()
            code = await self.proc.wait()
        self._nobody_answers()
        if self.on_exit and not self._stopping:
            self.on_exit(code)

    def _nobody_answers(self) -> None:
        for fut in list(self._waiting.values()):
            if not fut.done():
                fut.set_exception(WireError("gone", f"{self.name} stopped"))

    async def _read_log(self) -> None:
        while line := await self.proc.stderr.readline():
            self._log(line.decode(errors="replace").rstrip())

    def _log(self, text: str) -> None:
        if self.on_log:
            self.on_log(text)
        else:
            print(f"[{self.name}] {text}", file=sys.stderr, flush=True)

    def kill(self) -> None:
        if self.alive:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    async def stop(self, grace: float = 1.5) -> None:
        """Close the pipe, give the helper a moment to leave, then make it leave."""
        self._stopping = True
        if self.alive:
            try:
                self.proc.stdin.close()
            except Exception:
                pass
            try:
                await asyncio.wait_for(self.proc.wait(), grace)
            except asyncio.TimeoutError:
                self.kill()
                await self.proc.wait()
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._nobody_answers()
