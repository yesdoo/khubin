"""What Linux and macOS have in common: the channel is a socket in a folder of our own, helpers lead a group of processes, and whoever wants
us to leave sends a signal."""
from __future__ import annotations

import os
import signal
import socket
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from . import AlreadyRunning, NotRunning

if TYPE_CHECKING:               # it takes 40 ms to load, and the `khubin` command, which only needs `Line`, would wait for it every time
    import asyncio

SOCKET = "control.sock"         # in runtime_dir(). The whole path may have at most 107 bytes, on a Mac 103
Handler = Callable[["asyncio.StreamReader", "asyncio.StreamWriter"], Awaitable[None]]


class Server:
    def __init__(self, server: asyncio.AbstractServer, path: Path):
        self._server, self._path = server, path

    def close(self) -> None:
        self._server.close()
        self._path.unlink(missing_ok=True)


def _nobody_else(folder: Path) -> None:
    """Without a folder for the session (XDG_RUNTIME_DIR) ours lies in /tmp, where another person may have made one of this name before us. Whoever owns
    the folder around it can put a socket of their own in the place of ours."""
    for place in (folder, folder.parent):
        s = os.stat(place)
        if s.st_uid not in (os.getuid(), 0) or s.st_mode & 0o002 and not s.st_mode & 0o1000:
            raise PermissionError(f"{place} belongs to another person of this computer, or lets everybody in")


async def serve(folder: Path, handler: Handler, limit: int) -> Server:
    import asyncio

    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    _nobody_else(folder)
    os.chmod(folder, 0o700)
    path = folder / SOCKET
    if path.exists():
        try:
            _, w = await asyncio.open_unix_connection(str(path))
            w.close()
            raise AlreadyRunning
        except (ConnectionRefusedError, FileNotFoundError):
            path.unlink(missing_ok=True)                # left behind by a crash
    old = os.umask(0o177)
    try:
        return Server(await asyncio.start_unix_server(handler, str(path), limit=limit), path)
    finally:
        os.umask(old)


class Line:
    """The channel, from the side of the `khubin` command."""

    def __init__(self, folder: Path, timeout: float | None):
        try:
            _nobody_else(folder)
        except FileNotFoundError as e:
            raise NotRunning from e
        self._s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._s.settimeout(timeout)
        try:
            self._s.connect(str(folder / SOCKET))
        except (FileNotFoundError, ConnectionRefusedError) as e:
            self._s.close()
            raise NotRunning from e
        f = self._f = self._s.makefile("rwb")
        self.read, self.readline, self.write, self.flush, self.settimeout = f.read, f.readline, f.write, f.flush, self._s.settimeout

    def close(self) -> None:
        self._f.close()
        self._s.close()


def on_end(loop: asyncio.AbstractEventLoop, f: Callable[[], Any]) -> None:
    for s in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(s, f)


def spawn() -> dict[str, Any]:
    return {"start_new_session": True}


def kill_tree(process: Any) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):       # a Mac says "not permitted" when nobody in the group is alive any more
        pass
