"""python -m khubin.host.mac_check [FILE]: is this Khubin for the Mac whole, and what does macOS let it do?

Prints JSON, or writes it into the file: what `open` starts has no terminal. It asks the person for nothing and touches nothing. Ends with 1
when something is wrong. tests/real/mac_app.sh runs it in the finished app on every macOS that we support."""
from __future__ import annotations

import asyncio
import ctypes
import importlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from .. import __version__, host
from ..wire import Child, Conn, WireError

# All that others have written and that comes along. One that cannot be loaded has a signature or a library path that does not fit.
PACKAGES = ("ssl", "ctypes", "sqlite3", "numpy", "onnxruntime", "cryptography.hazmat.bindings._rust", "aiohttp", "truststore", "backports.zstd", "PIL.Image", "PIL.ImageFont",
            "objc", "AppKit", "Quartz", "WebKit", "ApplicationServices", "ScreenCaptureKit", "CoreMedia", "dispatch", "AVFoundation",
            "ServiceManagement", "UserNotifications", "UniformTypeIdentifiers", "PyObjCTools.AppHelper")


def attempt(what: Callable[[], Any]) -> Any:
    try:
        return what()
    except Exception as e:                      # one part that is missing must not hide what the others say
        return f"FAILED {type(e).__name__}: {e}"


def load(name: str) -> int:
    t = time.perf_counter()
    importlib.import_module(name)
    return round((time.perf_counter() - t) * 1000)


def callback() -> bool:
    """C calls Python. This fails if it takes memory that can be both written and run, which the hardened runtime forbids."""
    order = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int))(lambda a, b: a[0] - b[0])
    numbers = (ctypes.c_int * 5)(5, 3, 1, 4, 2)
    ctypes.CDLL(None).qsort(numbers, 5, ctypes.sizeof(ctypes.c_int), order)
    return list(numbers) == [1, 2, 3, 4, 5]


def certificates() -> int:
    """How many authorities Python itself trusts, out of a file of macOS. The AIs are reached through truststore, which asks macOS."""
    import ssl
    if not (n := ssl.create_default_context().cert_store_stats()["x509_ca"]):
        raise LookupError(f"none in {ssl.get_default_verify_paths().openssl_cafile}")
    return n


def bundle() -> str | None:
    from Foundation import NSBundle
    return NSBundle.mainBundle().bundleIdentifier()


def allowed() -> dict[str, bool]:
    """What macOS would allow right now. None of these shows a question."""
    import AVFoundation
    import Quartz
    from ApplicationServices import AXIsProcessTrusted
    return {"control": bool(AXIsProcessTrusted()), "screen": bool(Quartz.CGPreflightScreenCaptureAccess()),
            "listen": bool(Quartz.CGPreflightListenEventAccess()), "post": bool(Quartz.CGPreflightPostEventAccess()),
            "microphone": AVFoundation.AVCaptureDevice.authorizationStatusForMediaType_(AVFoundation.AVMediaTypeAudio) == 3}


# ---------------------------------------------------------------- the helpers


def answers_for(pid: int) -> int:
    """The process whose permissions macOS looks at when this one wants something. The call stands in no document of Apple's."""
    ask = ctypes.CDLL(None).responsibility_get_pid_responsible_for_pid
    ask.argtypes, ask.restype = (ctypes.c_int,), ctypes.c_int
    return ask(pid)


def check_program(pid: int) -> None:
    """It has to be this same program, and the app responsible for it: otherwise macOS would ask for its permissions separately."""
    name = ctypes.create_string_buffer(4096)
    ctypes.CDLL(None).proc_pidpath(ctypes.c_int(pid), name, ctypes.c_uint32(len(name)))
    if os.fsdecode(name.value) != os.path.realpath(sys.executable):
        raise ValueError(f"it runs in {os.fsdecode(name.value)}")
    if answers_for(pid) != answers_for(os.getpid()):
        raise ValueError(f"process {answers_for(pid)} is responsible for it, for us {answers_for(os.getpid())}")


def below(pid: int) -> dict[int, str]:
    """What this process has started, with its command line."""
    rows = [line.split(None, 2) for line in subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True).stdout.splitlines()]
    return {int(p): command.partition(" -m ")[2] or command for p, parent, command in rows if int(parent) == pid}


async def helper(*words: str) -> dict[str, Any]:
    """Started as the core starts it. Whether it finds all that it needs, such as the models, is not our question, but its words are reported."""
    log: list[str] = []
    first = asyncio.get_running_loop().create_future()
    child = Child(words[0], [host.python(), "-m", *words], on_log=log.append, on_event=lambda name, _p, _data: first.done() or first.set_result(name))
    t = time.perf_counter()
    await child.start()
    try:
        check_program(child.proc.pid)
        hello = asyncio.create_task(child.call("hello", timeout=30))            # the ui answers no questions, it says that it is ready
        await asyncio.wait({hello, first}, return_when=asyncio.FIRST_COMPLETED)
        out: dict[str, Any] = {"ms": round((time.perf_counter() - t) * 1000)}
        if hello.done():
            try:
                out["hello"] = dict(hello.result())
            except WireError as e:
                out["cannot"] = f"{e.code}: {e} | " + " | ".join(log[-3:])
        else:
            out["event"] = first.result()
        if child.alive:                         # the driver starts two more: the reader of buttons and the watch over the person
            await asyncio.sleep(2)
            for pid, command in below(child.proc.pid).items():
                check_program(pid)
                out.setdefault("starts", []).append(command)
        return out
    finally:
        await child.stop()


def helpers() -> dict[str, Any]:
    kinds = {"probe": ("khubin.host.mac_check", "--helper"), "ears": ("khubin.ears",), "ui": ("khubin.ui",),
             "eyes": ("khubin.core.eyes_worker", str(host.models_dir() / "eyes")), "driver": ("khubin.driver",)}
    with tempfile.TemporaryDirectory() as home:                                 # they must not meet the settings of the person
        os.environ["KHUBIN_HOME"] = home
        try:
            return {name: attempt(lambda: asyncio.run(helper(*words))) for name, words in kinds.items()}
        finally:
            del os.environ["KHUBIN_HOME"]


def answer_as_helper() -> None:
    conn = Conn()
    for m, _ in conn.messages():
        conn.answer(m["id"], {"bundle": bundle(), "allowed": allowed()})


def report() -> dict[str, Any]:
    return {"version": __version__, "macos": platform.mac_ver()[0], "machine": platform.machine(), "program": sys.executable, "parent": os.getppid(),
            "bundle": attempt(bundle), "away": attempt(host.away), "packages": {name: attempt(lambda: load(name)) for name in PACKAGES},
            "callback": attempt(callback), "certificates": attempt(certificates), "allowed": attempt(allowed), "helpers": helpers(),
            "reports_off": os.environ.get("ORT_DISABLE_TELEMETRY") == "1"}


def main() -> int:
    if sys.argv[1:] == ["--helper"]:
        answer_as_helper()
        return 0
    text = json.dumps(report(), indent=1, ensure_ascii=False)
    if len(sys.argv) > 1:
        file = Path(sys.argv[1])
        part = file.with_suffix(".part")
        part.write_text(text, "utf-8")
        part.rename(file)                       # whoever waits for the file finds it whole
    else:
        print(text)
    return 1 if "FAILED" in text else 0


if __name__ == "__main__":
    raise SystemExit(main())
