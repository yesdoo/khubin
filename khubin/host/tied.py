"""Programs of others that we bring along, llama.cpp for instance: which of the ready-made ones fits this computer, and how it is started so
that it ends with us, whatever becomes of us. (host.spawn is for helpers of our own: those leave by themselves when we are gone.)"""
from __future__ import annotations

import asyncio
import contextlib
import ctypes
import logging
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import python, spawn

log = logging.getLogger("khubin")


def kind() -> tuple[str, str]:
    """("linux" | "mac" | "win", "x64" | "arm64")"""
    system = {"darwin": "mac", "win32": "win"}.get(sys.platform, "linux")
    machine = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(m := platform.machine().lower(), m)
    return system, "arm64" if system == "win" and _windows_on_arm() else machine       # our Python may be the one for x64, which Windows only imitates there


def program(name: str) -> str:
    return name + ".exe" if sys.platform == "win32" else name


def _apart(command: Sequence[str], env: Mapping[str, str]) -> tuple[Sequence[str], dict[str, str]]:
    """A Mac would lend them the permissions that the person has given to us: see mac_apart.py."""
    if sys.platform != "darwin":
        return command, dict(env)
    return [python(), "-m", "khubin.host.mac_apart", *command], {**env, "PYTHONPATH": str(Path(__file__).parents[2])}      # it does not start in our folder


async def once(command: Sequence[str], folder: Path, env: Mapping[str, str], seconds: float) -> str:
    """What it prints. Raises OSError when it cannot be started or does not end."""
    words, env = _apart(command, env)
    p = await asyncio.create_subprocess_exec(*words, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=folder, env=env, **spawn())
    try:
        return (await asyncio.wait_for(p.communicate(), seconds))[0].decode("utf-8", "replace")
    except asyncio.TimeoutError:
        raise OSError(f"{command[0]} does not end") from None
    finally:
        if p.returncode is None:
            p.kill()


class Tied:
    """A program that runs for us. `process.stderr` is what it says."""

    def __init__(self, process: asyncio.subprocess.Process, job: Any = None):
        self.process, self._job = process, job

    @classmethod
    async def start(cls, command: Sequence[str], folder: Path, env: Mapping[str, str]) -> Tied:
        """Raises OSError when the system does not let it start."""
        command, env = _apart(command, env)
        how: dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.PIPE, "cwd": folder, "env": env, "limit": 1 << 20, **spawn()}
        if sys.platform == "win32":
            p = await asyncio.create_subprocess_exec(*command, stdin=subprocess.DEVNULL, **how)
            return cls(p, _tie(p.pid))
        # A small shell stays beside it and ends it as soon as our end of the pipe closes, even when we were killed. It must not keep the
        # pipe for the messages open: then nobody would notice that the program itself has ended.
        beside = 'exec 3<&0; (cat <&3; kill -TERM $$) >/dev/null 2>&1 & exec "$@" </dev/null 3<&-'
        return cls(await asyncio.create_subprocess_exec("/bin/sh", "-c", beside, "sh", *command, stdin=subprocess.PIPE, **how))

    async def stop(self) -> None:
        p = self.process
        if p.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                p.terminate()                           # Windows ends it at once; it has nothing to save
            try:
                await asyncio.wait_for(p.wait(), 4)
            except asyncio.TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    p.kill()
                await p.wait()
        if p.stdin:
            p.stdin.close()                             # the small shell beside it may go too
        if self._job:
            with contextlib.suppress(AttributeError, OSError):
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._job))          # type: ignore[attr-defined]
            self._job = None


def _windows_on_arm() -> bool:
    here, there = ctypes.c_ushort(), ctypes.c_ushort()
    with contextlib.suppress(AttributeError, OSError):
        k = ctypes.windll.kernel32                      # type: ignore[attr-defined]
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.IsWow64Process2(ctypes.c_void_p(k.GetCurrentProcess()), ctypes.byref(here), ctypes.byref(there))
    return there.value == 0xAA64


def _tie(pid: int) -> Any:
    """Windows: a job that ends everything in it when its last handle closes, so also when we crash."""
    try:
        k = ctypes.windll.kernel32                      # type: ignore[attr-defined]
        k.CreateJobObjectW.restype = k.OpenProcess.restype = ctypes.c_void_p
        job = k.CreateJobObjectW(None, None)

        class Limits(ctypes.Structure):                 # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
            _fields_ = [("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32), ("sizes", ctypes.c_size_t * 2), ("active", ctypes.c_uint32),
                        ("affinity", ctypes.c_size_t), ("priority", ctypes.c_uint32 * 2), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]

        limits = Limits(flags=0x2000)                   # KILL_ON_JOB_CLOSE
        k.SetInformationJobObject(ctypes.c_void_p(job), 9, ctypes.byref(limits), ctypes.sizeof(limits))
        process = k.OpenProcess(0x0101, False, pid)     # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        k.AssignProcessToJobObject(ctypes.c_void_p(job), ctypes.c_void_p(process))
        k.CloseHandle(ctypes.c_void_p(process))
        return job
    except (AttributeError, OSError) as e:
        log.warning("a program is not tied to us: %s", e)
        return None
