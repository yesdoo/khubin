"""Whether everything that the installer has brought is there and works. build.py puts it into the package:

    khubin -m khubin.check                      in a terminal
    khubinw -m khubin.check --out FILE          in the program without a terminal

It needs no screen, no microphone, no models and no key. One line for each part; the exit code is the number of parts that failed."""
from __future__ import annotations

import asyncio
import base64
import ctypes
import importlib
import io
import os
import pkgutil
import platform
import sys
import time
import traceback
from ctypes import wintypes
from importlib.metadata import distributions, version
from importlib.util import find_spec
from pathlib import Path

import khubin
from khubin import host
from khubin.wire import Child, Conn, WireError

# A model that adds x to itself, made by hand: ir 10, opset 20, one node "Add", x and y float[2].
MODEL = base64.b64decode("CAo6NQoOCgF4CgF4EgF5IgNBZGQSAWdaDwoBeBIKCggIARIECgIIAmIPCgF5EgoKCAgBEgQKAggCQgQKABAU")
HERE = Path(khubin.__file__).parent
FOLDER = HERE.parents[1]                        # of khubinw.exe
OTHERS = ("linux", "mac")
NOT_YET = "not in this build"


def this_computer() -> str:
    return (f"{platform.platform()}, {platform.machine()}, Python {platform.python_version()} for {os.environ.get('PROCESSOR_ARCHITECTURE')}, "
            f"started by {Path(sys.executable).name}, utf8 {sys.flags.utf8_mode}, in {FOLDER}")


def packages() -> str:
    """Every package can be loaded, whether a part of this list uses it or not."""
    names = sorted({n for d in distributions(path=[str(FOLDER / "lib")]) for f in d.files or [] if (n := f.parts[0].removesuffix(".py")).isidentifier() and find_spec(n)})
    for name in names:
        importlib.import_module(name)
    return f"{len(names)}: {' '.join(names)}"


def our_modules() -> str:
    """Every file of Khubin that Windows uses: a module of Python that is not in its small edition would be noticed here."""
    done, waiting = 0, []
    for m in pkgutil.walk_packages([str(HERE)], "khubin.", onerror=lambda name: None):
        parts = m.name.split(".")
        if parts[-1] in ("__main__", "check") or any(p.startswith(OTHERS) or p in ("unix", "secret_service") for p in parts):
            continue
        try:
            importlib.import_module(m.name)
            done += 1
        except ModuleNotFoundError as e:        # a folder for Windows that is still being written
            if not (e.name or "").endswith(".win"):
                raise
            waiting.append(m.name)
    return f"{done}{f', {NOT_YET}: ' if waiting else ''}{' '.join(waiting)}"


def numpy() -> str:
    import numpy as np
    a = np.random.default_rng(1).random((200, 200))
    assert np.allclose(np.linalg.inv(a) @ a, np.eye(200), atol=1e-6)
    return np.__version__


def onnxruntime() -> str:
    import numpy as np
    import onnxruntime as ort
    ort.disable_telemetry_events()
    y, = ort.InferenceSession(MODEL, providers=["CPUExecutionProvider"]).run(None, {"x": np.array([1, 2], np.float32)})
    assert y.tolist() == [2, 4], y
    return ort.__version__


def runtime() -> str:
    """ONNX Runtime needs msvcp140.dll. Many computers have one in System32, so that a missing one of ours would not be noticed on those that
    test Khubin. An older one there would even crash us (the C++ library changed in Visual Studio 17.10)."""
    import onnxruntime  # noqa: F401
    kernel, path = ctypes.WinDLL("kernel32"), ctypes.create_unicode_buffer(32768)
    kernel.GetModuleHandleW.restype, kernel.GetModuleFileNameW.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_wchar_p, wintypes.DWORD]
    for name in ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll"):
        assert kernel.GetModuleFileNameW(kernel.GetModuleHandleW(name), path, 32768), f"{name} is not loaded"
        assert os.path.samefile(os.path.dirname(path.value), FOLDER), f"{name} comes from {path.value}"
    return "from our folder"


def pictures() -> str:
    import PIL
    from PIL import Image, ImageDraw

    from khubin.core.ways import look_test
    im, out = Image.new("RGB", (640, 360), "white"), io.BytesIO()
    ImageDraw.Draw(im).ellipse((10, 10, 90, 90), fill="red")
    im.resize((320, 180), Image.Resampling.BILINEAR).save(out, "JPEG", quality=80)
    assert Image.open(io.BytesIO(out.getvalue())).convert("RGB").getpixel((25, 25))[0] > 200
    look_test.draw()                                # has words on it, and without it no other service and no model of one's own can be connected
    return PIL.__version__


def screen_pictures() -> str:
    """Only whether the packages fit together: whether this Windows can do it is asked in the driver."""
    from winrt.windows.graphics.capture import Direct3D11CaptureFramePool, GraphicsCaptureSession  # noqa: F401
    from winrt.windows.graphics.capture.interop import create_for_monitor  # noqa: F401
    from winrt.windows.graphics.directx.direct3d11.interop import create_direct3d11_device_from_dxgi_device  # noqa: F401
    return version("winrt-runtime")


def cryptography() -> str:
    import cryptography
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.generate_private_key(ec.SECP256R1())
    key.public_key().verify(key.sign(b"x", ec.ECDSA(hashes.SHA256())), b"x", ec.ECDSA(hashes.SHA256()))
    return cryptography.__version__


def web() -> str:
    """The server for the phone's page and the client for the AI, over a real connection to ourselves; and Windows judges the certificates."""
    import ssl

    import aiohttp
    import truststore
    from aiohttp import web as w

    async def go() -> None:
        app = w.Application()
        app.router.add_get("/", lambda request: w.Response(text="ใช่"))
        runner = w.AppRunner(app)
        await runner.setup()
        site = w.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = runner.addresses[0][1]
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT))) as s, s.get(f"http://127.0.0.1:{port}/") as r:
            assert await r.text() == "ใช่"
        await runner.cleanup()

    asyncio.run(go())
    return aiohttp.__version__


def webview() -> str:
    """The part of Windows that shows our pages. Windows 11 has it; the installer brings it to a Windows 10 that lacks it."""
    loader, text = ctypes.WinDLL(str(HERE / "ui/win/WebView2Loader.dll")), ctypes.c_wchar_p()
    result = loader.GetAvailableCoreWebView2BrowserVersionString(None, ctypes.byref(text))
    assert result == 0 and text.value, f"WebView2 is not installed ({result & 0xFFFFFFFF:#x})"
    return text.value


def program() -> str:
    """The name for the taskbar, and real pixels on every screen: both come from khubinw.exe, not from Python."""
    shell, user = ctypes.WinDLL("shell32"), ctypes.WinDLL("user32")
    name = ctypes.c_wchar_p()
    assert shell.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(name)) == 0, "no AppUserModelID"
    user.GetThreadDpiAwarenessContext.restype = wintypes.HANDLE
    user.AreDpiAwarenessContextsEqual.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    assert user.AreDpiAwarenessContextsEqual(user.GetThreadDpiAwarenessContext(), ctypes.c_void_p(-4)), "not PerMonitorV2"
    assert Path(host.python()).samefile(FOLDER / "khubinw.exe"), f"helpers are started with {host.python()}"
    return f"{name.value}, {os.path.basename(host.python())}"


# ------------------------------------------------------------------ helpers, started as the core does it


async def _helper(module: str, *more: str, first: str = "hello") -> tuple[object, str]:
    """What it answers, or what it has said to the log instead."""
    log: list[str] = []
    came: asyncio.Future = asyncio.get_running_loop().create_future()
    c = Child(module, [host.python(), "-m", module, *more], on_log=log.append, on_event=lambda e, p, data: came.done() or came.set_result(e))
    await c.start()
    asked = asyncio.ensure_future(c.call(first, timeout=60))
    try:
        await asyncio.wait({came, asked}, return_when=asyncio.FIRST_COMPLETED, timeout=60)
        return (came.result() if came.done() else dict(asked.result())), "\n".join(log)
    except WireError as e:
        await asyncio.sleep(0.3)                # for its last words
        return None, "\n".join([str(e), *log])
    finally:
        asked.cancel()
        await c.stop(5)


def child() -> str:
    """Another process of ours: Thai arrives, it is the program without a terminal, and it has not got a black window."""
    began = time.perf_counter()
    said, log = asyncio.run(_helper("khubin.check", "child"))
    assert said == {"text": "สวัสดี", "terminal": 0, "program": "khubinw.exe"}, (said, log)
    return f"{(time.perf_counter() - began) * 1000:.0f} ms"


def answer() -> int:
    conn = Conn()
    for m, _ in conn.messages():
        conn.answer(m["id"], {"text": "สวัสดี", "terminal": ctypes.WinDLL("kernel32").GetConsoleWindow() or 0, "program": os.path.basename(sys.executable)})
    return 0


def helper(part: str) -> str:
    if part in ("driver", "ui") and not (HERE / part / "win/__init__.py").is_file():
        return NOT_YET
    said, log = asyncio.run(_helper(f"khubin.{part}"))
    assert said is not None, log
    return str(said)[:150]


def driver() -> str: return helper("driver")
def ears() -> str: return helper("ears")
def ui() -> str: return helper("ui")


def eyes() -> str:
    """Without its models, which are fetched later, it ends as soon as it has loaded all the rest and looks for them."""
    said, log = asyncio.run(_helper("khubin.core.eyes_worker", str(FOLDER / "no models")))
    assert "find.onnx" in log, (said, log)
    return "starts, and looks for its models"


PARTS = (this_computer, packages, our_modules, numpy, onnxruntime, runtime, pictures, screen_pictures, cryptography, web, webview, program, child, driver, ears, eyes, ui)


def main(argv: list[str]) -> int:
    if argv[:1] == ["child"]:
        return answer()
    if argv[:1] == ["sleep"]:                           # for the test of the installer: a process of ours that is in the way and does not listen
        time.sleep(float(argv[1]))
        return 0
    lines, failed = [], 0
    for part in PARTS:
        began = time.perf_counter()
        try:
            lines.append(f"ok      {part.__name__:16} {part()}  ({time.perf_counter() - began:.2f} s)")
        except Exception as e:
            failed += 1
            lines += [f"FAILED  {part.__name__:16} {type(e).__name__}: {e}", *("        " + line for line in traceback.format_exc().splitlines())]
    text = "\n".join(lines) + "\n"
    if argv[:1] == ["--out"]:
        Path(argv[1]).write_text(text, "utf-8")
    else:
        print(text, end="")
    return failed


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
