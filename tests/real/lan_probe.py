"""Put into the app, for an experiment only: does what a file says, and writes down what came of it."""
from __future__ import annotations

import asyncio
import ctypes as C
import errno
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any


def tcp(host: str, port: int, wait: float | None = 6) -> dict[str, Any]:
    """wait None: a connection that blocks, as in C."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(wait)
    try:
        s.connect((host, port))
        s.settimeout(5)
        try:
            s.sendall(b"GET /v1/models HTTP/1.0\r\n\r\n")
            said = "connected, " + repr(s.recv(15))
        except OSError as e:
            said = f"connected, then {e!r}"
        return {"said": said}
    except OSError as e:
        return {"said": f"{type(e).__name__} {e.errno} {errno.errorcode.get(e.errno or 0, '')}: {e}"}
    finally:
        s.close()


def hold(host: str, port: int, seconds: float) -> dict[str, Any]:
    """An open connection, used once a second: what becomes of it when the person changes their mind?"""
    s, t, seen = socket.create_connection((host, port), 6), time.perf_counter(), []
    s.settimeout(2)
    while time.perf_counter() - t < seconds:
        try:
            s.sendall(b"GET /stay HTTP/1.1\r\n\r\n")
            seen.append("ok" if s.recv(200) else "closed")
        except OSError as e:
            seen.append(f"{type(e).__name__} {e.errno}")
        if seen[-1] != "ok":
            break
        time.sleep(0.5)
    s.close()
    return {"said": f"{len(seen)} times, at last {seen[-1]} after {time.perf_counter() - t:.1f} s"}


def udp(host: str, port: int = 9) -> dict[str, Any]:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((host, port))
        return {"said": f"connected as {s.getsockname()[0]}"}
    except OSError as e:
        return {"said": f"{type(e).__name__} {e.errno} {errno.errorcode.get(e.errno or 0, '')}"}
    finally:
        s.close()


def name(host: str) -> dict[str, Any]:
    try:
        return {"said": sorted({a[4][0] for a in socket.getaddrinfo(host, 8000, type=socket.SOCK_STREAM)})}
    except OSError as e:
        return {"said": f"{type(e).__name__} {e.errno}: {e}"}


def http(address: str) -> dict[str, Any]:
    """What aiohttp raises."""
    import aiohttp

    async def get() -> dict[str, Any]:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20, sock_connect=6)) as session:
            async with session.get(address + "/models") as r:
                return {"said": f"{r.status} {(await r.text())[:60]}"}
    try:
        return asyncio.run(get())
    except Exception as e:
        inner = getattr(e, "os_error", None)
        return {"said": f"{type(e).__name__}: {e}", "errno": getattr(e, "errno", None), "inner": f"{type(inner).__name__} {getattr(inner, 'errno', None)}" if inner else ""}


def words(address: str) -> dict[str, Any]:
    """What a person reads today."""
    from khubin.core.ways.openai_protocol import ServiceError, check, service_for
    try:
        return {"said": asyncio.run(check(service_for(address), ""))}
    except ServiceError as e:
        return {"said": str(e), "code": e.code, "about": e.about, "says": e.says, "fix": e.fix}


def connect(address: str) -> dict[str, Any]:
    """What the settings do with an address."""
    from khubin.core.ways.openai_protocol import ServiceError, check, service_for
    from khubin.core.ways.way import once_allowed
    told: list[str] = []

    async def go() -> Any:
        return await once_allowed(lambda: check(service_for(address), ""), lambda step: told.append(step.says[1]))
    try:
        return {"said": asyncio.run(go()), "told": len(told), "last": told[-1:]}
    except ServiceError as e:
        return {"said": str(e), "about": e.about, "says": e.says, "fix": e.fix, "told": len(told)}


# ---------------------------------------------------------------- Apple's Network framework, through C


class _About(C.Structure):
    _fields_ = [("reserved", C.c_ulong), ("size", C.c_ulong)]


class _Block(C.Structure):
    _fields_ = [("isa", C.c_void_p), ("flags", C.c_int), ("reserved", C.c_int), ("invoke", C.c_void_p), ("about", C.POINTER(_About))]


_kept: list[Any] = []


def block(kind: Any, f: Any) -> Any:
    about, call = _About(0, C.sizeof(_Block)), kind(f)
    isa = C.addressof(C.c_void_p.in_dll(C.CDLL(None), "_NSConcreteGlobalBlock"))
    b = _Block(isa, 1 << 28, 0, C.cast(call, C.c_void_p).value, C.pointer(about))
    _kept.extend((about, call, b))
    return C.byref(b)


STATES = ("invalid", "waiting", "preparing", "ready", "failed", "cancelled")
REASONS = ("not available", "cellular denied", "wifi denied", "local network denied", "vpn inactive")


def nw(host: str, port: int, wait: float = 4) -> dict[str, Any]:
    n, d = C.CDLL("/System/Library/Frameworks/Network.framework/Network"), C.CDLL(None)
    for f in (n.nw_endpoint_create_host, n.nw_parameters_create_secure_tcp, n.nw_connection_create, n.nw_connection_copy_current_path, d.dispatch_queue_create):
        f.restype = C.c_void_p
    n.nw_endpoint_create_host.argtypes = [C.c_char_p, C.c_char_p]
    n.nw_parameters_create_secure_tcp.argtypes = [C.c_void_p, C.c_void_p]
    n.nw_connection_create.argtypes = [C.c_void_p, C.c_void_p]
    n.nw_connection_set_queue.argtypes = [C.c_void_p, C.c_void_p]
    n.nw_connection_set_state_changed_handler.argtypes = [C.c_void_p, C.c_void_p]
    for f in (n.nw_connection_start, n.nw_connection_cancel, n.nw_connection_copy_current_path, n.nw_path_get_unsatisfied_reason, n.nw_path_get_status, n.nw_error_get_error_code):
        f.argtypes = [C.c_void_p]
    d.dispatch_queue_create.argtypes = [C.c_char_p, C.c_void_p]
    off = C.c_void_p.in_dll(n, "_nw_parameters_configure_protocol_disable").value
    plain = C.c_void_p.in_dll(n, "_nw_parameters_configure_protocol_default_configuration").value
    c = n.nw_connection_create(n.nw_endpoint_create_host(host.encode(), str(port).encode()), n.nw_parameters_create_secure_tcp(off, plain))
    seen, done, t = [], threading.Event(), time.perf_counter()

    def changed(_block: Any, state: int, error: Any) -> None:
        path = n.nw_connection_copy_current_path(c)
        reason = n.nw_path_get_unsatisfied_reason(path) if path else -1
        seen.append(f"{(time.perf_counter() - t) * 1000:.0f} ms {STATES[state]}" + (f", error {n.nw_error_get_error_code(error)}" if error else "")
                    + (f", path {n.nw_path_get_status(path)}: {REASONS[reason]}" if path and state == 1 else ""))
        if state in (3, 4, 5):
            done.set()
    n.nw_connection_set_queue(c, d.dispatch_queue_create(b"probe", None))
    n.nw_connection_set_state_changed_handler(c, block(C.CFUNCTYPE(None, C.c_void_p, C.c_int, C.c_void_p), changed))
    n.nw_connection_start(c)
    done.wait(wait)
    n.nw_connection_cancel(c)
    time.sleep(0.2)
    return {"said": list(seen)}


DOES = {"tcp": tcp, "hold": hold, "udp": udp, "name": name, "http": http, "words": words, "connect": connect, "nw": nw}


def one(folder: Path, file: Path) -> None:
    q = json.loads(file.read_text())
    at, t = time.time(), time.perf_counter()
    try:
        said = DOES[q["do"]](*q["with"])
    except Exception as e:
        said = {"said": f"PROBE {type(e).__name__}: {e}"}
    out = folder / file.name.replace("ask", "said")
    out.with_suffix(".part").write_text(json.dumps({**q, **said, "ms": round((time.perf_counter() - t) * 1000, 1), "at": at}, ensure_ascii=False))
    out.with_suffix(".part").rename(out)


def main() -> None:
    folder, seen = Path(sys.argv[1]), set()
    (folder / "pid").write_text(str(os.getpid()))
    end = time.monotonic() + 1100
    while time.monotonic() < end and not (folder / "quit").exists():
        for file in sorted(folder.glob("ask-*.json")):
            if file.name not in seen:
                seen.add(file.name)
                threading.Thread(target=one, args=(folder, file), daemon=True).start()
        time.sleep(0.02)
    os._exit(0)


if __name__ == "__main__":
    main()
