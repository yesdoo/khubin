"""Another person of the same computer tries to give Khubin orders, and to wait in its place for ours. Makes an account for that on Windows, so it is
only for a machine that is thrown away; on a Mac and on Linux it is "nobody".

    KHUBIN_REAL_DESKTOP=yes python -m tests.real.another_person
"""
from __future__ import annotations

import asyncio
import contextlib
import ctypes as C
import os
import secrets
import subprocess
import sys
from typing import Iterator

from khubin import host

NAME = "khubinstranger"
bad = 0


def says(what: str, good: bool, more: object = "") -> None:
    global bad
    bad += not good
    print(f"{'ok  ' if good else 'FAIL'} {what}   {more}", flush=True)


async def echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    writer.write(await reader.readline())
    await writer.drain()
    writer.close()


# ------------------------------------------------------------------ Windows


@contextlib.contextmanager
def as_stranger(password: str) -> Iterator[None]:
    """This thread is the other person for a while: Windows asks nobody else than whose name it carries when it opens something."""
    a, k = C.WinDLL("advapi32", use_last_error=True), C.WinDLL("kernel32", use_last_error=True)
    token = C.c_void_p()
    if not a.LogonUserW(NAME, ".", password, 2, 0, C.byref(token)) or not a.ImpersonateLoggedOnUser(token):         # LOGON32_LOGON_INTERACTIVE
        raise C.WinError(C.get_last_error())
    try:
        yield
    finally:
        a.RevertToSelf()
        k.CloseHandle(token)


async def windows() -> None:
    from khubin.host import win, win_pipe
    password = "Aa1!" + secrets.token_hex(5)            # with more than 14 letters `net user` asks whether that is meant
    subprocess.run(["net", "user", NAME, password, "/add"], capture_output=True, check=True, timeout=30)
    k = C.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.argtypes, k.CreateFileW.restype = [C.c_wchar_p, C.c_uint32, C.c_uint32, C.c_void_p, C.c_uint32, C.c_uint32, C.c_void_p], C.c_void_p
    k.CreateNamedPipeW.argtypes, k.CreateNamedPipeW.restype = [C.c_wchar_p, *[C.c_uint32] * 6, C.c_void_p], C.c_void_p
    k.PeekNamedPipe.argtypes = [C.c_void_p, C.c_void_p, C.c_uint32, C.c_void_p, C.c_void_p, C.c_void_p]
    nothing = C.c_void_p(-1).value

    def knock(access: int) -> str:
        with as_stranger(password):
            handle = k.CreateFileW(win.pipe(), access, 0, None, 3, 0, None)
            return "in" if handle != nothing else str(C.get_last_error())
    try:
        with as_stranger(password):
            who, size = C.create_unicode_buffer(256), C.c_uint32(256)
            C.WinDLL("advapi32").GetUserNameW(who, C.byref(size))
        says("we can be somebody else", who.value == NAME, who.value)
        server = await host.serve(echo, 65536)
        for name, access in (("read and write", 0xC0000000), ("read", 0x80000000), ("write", 0x40000000), ("change who may", 0x00040000)):
            says(f"another person cannot open the pipe to {name}", (told := await asyncio.to_thread(knock, access)) == "5", f"error {told}, 5 is: access denied")
        line = await asyncio.to_thread(host.connect, 5)
        await asyncio.to_thread(line.write, b"me\n")
        says("and we can", await asyncio.to_thread(line.readline) == b"me\n")
        line.close()
        server.close()
        await asyncio.sleep(0.5)

        # And now they are first, with a pipe of our name that lets everybody in.
        all_, a = C.c_void_p(), C.WinDLL("advapi32")
        a.ConvertStringSecurityDescriptorToSecurityDescriptorW(C.c_wchar_p("D:(A;;GA;;;WD)"), 1, C.byref(all_), None)
        may = win_pipe.SECURITY_ATTRIBUTES(C.sizeof(win_pipe.SECURITY_ATTRIBUTES), all_, False)
        with as_stranger(password):
            theirs = k.CreateNamedPipeW(win.pipe(), 3, 0, 1, 4096, 4096, 0, C.byref(may))
        says("their pipe is there", theirs != nothing, C.get_last_error())
        try:
            line = await asyncio.to_thread(host.connect, 5)
            line.write(b"a request of mine\n")
            says("a pipe of theirs gets nothing", False)
        except OSError as e:
            says("a pipe of theirs gets nothing", "another person" in str(e), e)
        waiting = C.c_uint32()
        k.PeekNamedPipe(theirs, None, 0, None, C.byref(waiting), None)
        says("they heard nothing", waiting.value == 0, waiting.value)
        try:
            await host.serve(echo, 65536)
            says("and ours does not open beside it", False)
        except (host.AlreadyRunning, OSError) as e:
            says("and ours does not open beside it", True, repr(e))
    finally:
        subprocess.run(["net", "user", NAME, "/delete"], capture_output=True, timeout=30)


# ------------------------------------------------------------------ macOS, Linux


async def unix() -> None:
    from khubin.host.unix import SOCKET
    path = host.runtime_dir() / SOCKET
    server = await host.serve(echo, 65536)
    knock = "import socket, sys\ns = socket.socket(socket.AF_UNIX)\ntry:\n s.connect(sys.argv[1]); print('in')\nexcept OSError as e: print(type(e).__name__)"
    p = await asyncio.create_subprocess_exec("sudo", "-n", "-u", "nobody", "/usr/bin/python3", "-I", "-c", knock, str(path), cwd="/", stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    told = (await p.communicate())[0].decode().strip()
    says("another person cannot open the socket", told == "PermissionError", told)
    server.close()


def main() -> int:
    if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
        print("only on a throw-away machine, with KHUBIN_REAL_DESKTOP=yes", file=sys.stderr)
        return 2
    asyncio.run(windows() if sys.platform == "win32" else unix())
    return bool(bad)


if __name__ == "__main__":
    raise SystemExit(main())
