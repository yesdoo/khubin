"""Another person of the same computer tries to give Khubin orders, and to wait in its place for ours. Makes an account for that on Windows, so it is
only for a machine that is thrown away; on a Mac and on Linux it is "nobody".

    KHUBIN_REAL_DESKTOP=yes python -m tests.real.another_person
"""
from __future__ import annotations

import asyncio
import base64
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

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


def powershell(script: str) -> str:
    code = base64.b64encode(script.encode("utf-16-le")).decode()
    return subprocess.run(["powershell", "-NoProfile", "-EncodedCommand", code], capture_output=True, text=True, timeout=90).stdout.strip()


def as_stranger(script: str, password: str, folder: Path) -> str:
    said = folder / f"said-{secrets.token_hex(3)}.txt"
    code = base64.b64encode(script.encode("utf-16-le")).decode()
    powershell(f"""$p = ConvertTo-SecureString '{password}' -AsPlainText -Force
        $c = New-Object Management.Automation.PSCredential('{NAME}', $p)
        Start-Process powershell -Credential $c -WorkingDirectory C:\\ -ArgumentList '-NoProfile','-EncodedCommand','{code}' -RedirectStandardOutput '{said}' -WindowStyle Hidden -Wait""")
    return said.read_text("utf-8", "replace").strip() if said.exists() else "nothing"


async def windows() -> None:
    from khubin.host import win
    password = "Aa1!" + secrets.token_hex(5)          # with more than 14 letters `net user` asks whether that is meant
    subprocess.run(["net", "user", NAME, password, "/add"], capture_output=True, check=True, timeout=30)
    folder, name = Path(tempfile.mkdtemp()), win.pipe().rpartition("\\")[2]
    knock = f"""try {{ $p = New-Object IO.Pipes.NamedPipeClientStream('.', '{name}', 'IDENTITY', [IO.Pipes.PipeOptions]::None); $p.Connect(3000)
        "in as $env:USERNAME" }} catch {{ "$env:USERNAME out: " + $_.Exception.InnerException.GetType().Name }}"""
    try:
        server = await host.serve(echo, 65536)
        for way in ("InOut", "In", "Out"):
            told = await asyncio.to_thread(as_stranger, knock.replace("IDENTITY", way), password, folder)
            says(f"another person cannot open the pipe ({way})", "Unauthorized" in told and NAME in told, told)
        line = await asyncio.to_thread(host.connect, 5)
        await asyncio.to_thread(line.write, b"me\n")
        says("and we can", await asyncio.to_thread(line.readline) == b"me\n")
        line.close()
        server.close()
        await asyncio.sleep(0.5)
        # And now they are first, with a pipe of our name that lets everybody in.
        squat = f"""$s = New-Object IO.Pipes.PipeSecurity
            $s.AddAccessRule((New-Object IO.Pipes.PipeAccessRule('Everyone', 'FullControl', 'Allow')))
            $p = New-Object IO.Pipes.NamedPipeServerStream('{name}', 'InOut', 1, 'Byte', 'None', 4096, 4096, $s)
            $p.WaitForConnection(); $b = New-Object byte[] 100; $n = $p.Read($b, 0, 100); "heard $n bytes" """
        theirs = asyncio.create_task(asyncio.to_thread(as_stranger, squat, password, folder))
        for _ in range(40):
            await asyncio.sleep(0.5)
            if name in os.listdir("\\\\.\\pipe\\"):
                break
        try:
            line = await asyncio.to_thread(host.connect, 5)
            line.write(b"a request of mine\n")
            says("a pipe of theirs gets nothing", False)
        except OSError as e:
            says("a pipe of theirs gets nothing", "another person" in str(e), e)
        says("they heard nothing", "heard 0" in (told := await asyncio.wait_for(theirs, 60)), told)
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
