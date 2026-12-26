"""The first run on a real Windows: measures what is only believed so far.

    python first_run/probe.py [folder] [--modes] [--lock]

For about a minute there is a red window with green ones on it in the corner of the screen; please do not cover it. Takes pictures of them in
all ways and writes result.json and some pictures into the folder (first-run). --modes also changes the resolution and turns the monitor for some
seconds, --lock locks the screen at the end: for machines at which nobody sits.

In the results "program" means red, so the green window was left out; "bar" means that it is there; "black" that there is a hole.
"""
from __future__ import annotations

import ctypes as C
import json
import os
import platform
import subprocess
import sys
import threading
import time
import traceback
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Callable

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]

import numpy as np  # noqa: E402
from magnifier import Magnifier  # noqa: E402
from more_win32 import CDS_FULLSCREEN, CURRENT_MODE, DM_HEIGHT, DM_ORIENTATION, DM_WIDTH, DevMode  # noqa: E402
from stage import BAR_H, BAR_W, HEIGHT, KINDS, LEFT, TOP, WIDTH, place  # noqa: E402

from wincap import gpu, monitors  # noqa: E402
from wincap.com import U32  # noqa: E402
from wincap.curtain import Cord  # noqa: E402
from wincap.duplication import Duplication  # noqa: E402
from wincap.gdi import SRCCOPY, Gdi  # noqa: E402
from wincap.mirror import Locked, Lost, Mirror  # noqa: E402
from wincap.monitors import Monitor  # noqa: E402
from wincap.screen import Camera, Own, Screen  # noqa: E402
from wincap.session import Session  # noqa: E402
from wincap.win32 import W, text  # noqa: E402

COLOURS = {"program": (200, 48, 48), "bar": (48, 200, 48), "black": (0, 0, 0), "white": (255, 255, 255)}
PACKAGES = ["numpy", "winrt-runtime", "winrt-Windows.Graphics.Capture", "winrt-Windows.Graphics.Capture.Interop",
            "winrt-Windows.Graphics.DirectX.Direct3D11.Interop"]


class PlainGdi(Gdi):
    name = "gdi without CAPTUREBLT"
    how = SRCCOPY


WAYS: list[Any] = [Session, Duplication, Gdi, PlainGdi]
PACE = 1.0                          # the tests are in more of a hurry


# ------------------------------------------------------------------ small things


def ms_since(t: float) -> float:
    return (time.perf_counter() - t) * 1000


def stats(ms: list[float]) -> dict[str, float]:
    if not ms:
        return {"n": 0}
    values = {"mean": np.mean(ms), "p50": np.median(ms), "p95": np.percentile(ms, 95), "max": max(ms)}
    return {"n": len(ms), **{k: round(float(v), 2) for k, v in values.items()}}


def name_of(pixel: int) -> str:
    rgb = pixel >> 16 & 255, pixel >> 8 & 255, pixel & 255
    return next((n for n, c in COLOURS.items() if max(abs(a - b) for a, b in zip(rgb, c)) <= 8), f"#{pixel & 0xFFFFFF:06x}")


def at(pixels: np.ndarray, how: str) -> str:
    x, y, w, h = place(how)
    return name_of(int(pixels[y + h // 2, x + w // 2]))


def seen(pixels: np.ndarray) -> dict[str, str]:
    return {how: at(pixels, how) for how in KINDS}


def fresh(source: Any, mirror: Mirror) -> None:
    source.update(mirror) if source.leaves_out else source.now(mirror)              # Gdi.update keeps to 20 a second


def watch(source: Any, mirror: Mirror, seconds: float) -> list[float]:
    """Follow the screen for a while. Returns how long each look took that brought something new."""
    took, until = [], time.perf_counter() + seconds * PACE
    while (t := time.perf_counter()) < until:
        n = mirror.n
        fresh(source, mirror)
        if mirror.n != n:
            took.append(ms_since(t))
        time.sleep(0.001)
    return took


def begin(way: Any, monitor: Monitor) -> tuple[Any, Mirror]:
    source, mirror = way(monitor), Mirror(monitor.width, monitor.height)
    try:
        source.update(mirror)
    except BaseException:
        source.close()
        raise
    return source, mirror


class Stage:
    """The other process, with the windows."""

    def __init__(self) -> None:
        self.process = subprocess.Popen([sys.executable, str(Path(__file__).with_name("stage.py"))], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        hello = self.ask(hello=1)
        self.program, self.bars, self.unseen, self.curtain, self.said = (hello[k] for k in ("program", "bars", "unseen", "curtain", "said"))

    def ask(self, **command: Any) -> Any:
        assert self.process.stdin and self.process.stdout
        self.process.stdin.write(json.dumps(command) + "\n")
        self.process.stdin.flush()
        if not (line := self.process.stdout.readline()):
            raise RuntimeError(f"the windows are gone: {self.process.poll()}")
        return json.loads(line)

    def leave_out(self, on: bool, kinds: list[str] = KINDS) -> dict[str, Any]:
        """Ask Windows to leave these windows out of the pictures of everybody."""
        return {how: self.ask(window=how, affinity=0x11 if on else 0) for how in kinds}

    def close(self) -> None:
        assert self.process.stdin
        self.process.stdin.close()
        self.process.wait(5)


class Watcher(threading.Thread):
    """Somebody who looks at the screen with another program: in how many of the pictures is our bar missing?"""

    def __init__(self, monitor: Monitor):
        super().__init__(daemon=True)
        self.monitor, self.go_on, self.looks, self.missing = monitor, True, 0, 0

    def run(self) -> None:
        source, mirror = begin(Gdi, self.monitor)
        while self.go_on:
            source.now(mirror)
            self.looks, self.missing = self.looks + 1, self.missing + (at(mirror.pixels, "plain") != "bar")
            time.sleep(0.01)
        source.close()

    def result(self) -> str:
        self.go_on = False
        self.join(5)
        return f"{self.missing} of {self.looks}"


# ------------------------------------------------------------------ what is measured


def computer() -> dict[str, Any]:
    out: dict[str, Any] = {"processor": platform.machine(), "python": sys.version, "windows": str(sys.getwindowsversion()) if sys.platform == "win32" else ""}
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as key:
            for name in ("ProductName", "EditionID", "DisplayVersion", "CurrentBuild", "UBR"):
                try:
                    out[name] = winreg.QueryValueEx(key, name)[0]
                except OSError:
                    pass
    session = U32()
    W.ProcessIdToSessionId(W.GetCurrentProcessId(), C.byref(session))
    out |= {"real pixels": monitors.prepare(), "session": session.value, "remote desktop": monitors.is_remote(), "desktop is ours": monitors.desktop_is_ours()}
    out["packages"] = {}
    for p in PACKAGES:
        try:
            out["packages"][p] = version(p)
        except PackageNotFoundError:
            out["packages"][p] = None
    return out


def cards() -> list[dict[str, Any]]:
    out = []
    for p in gpu.outputs():
        d = gpu.AdapterDesc1()
        p.adapter.GetDesc1(C.byref(d))
        name = text(p.desc.DeviceName)
        out.append({"card": text(d.Description), "software": bool(d.Flags & gpu.SOFTWARE_ADAPTER), "monitor": name, "rotation": p.desc.Rotation,
                    "hdr": gpu.is_hdr(p.output), "white": monitors.white_level(name)})
    return out


def every_monitor(folder: Path) -> dict[str, Any]:
    """Does each way give each monitor in its full size?"""
    out: dict[str, Any] = {}
    for i, m in enumerate(monitors.monitors()):
        out[m.device] = {"monitor": m._asdict()}
        for way in WAYS[:3]:
            try:
                source, mirror = begin(way, m)
                source.close()
                save(mirror.pixels, folder / f"monitor{i}-{way.name}.png")
                out[m.device][way.name] = "all black" if not (mirror.pixels & 0xFFFFFF).any() else "ok"
            except Exception as e:
                out[m.device][way.name] = f"{type(e).__name__}: {e}"
    return out


def speed(way: Any, m: Monitor, stage: Stage) -> dict[str, Any]:
    t = time.perf_counter()
    source, mirror = begin(way, m)
    out: dict[str, Any] = {"size": f"{m.width}x{m.height}", "first picture ms": round(ms_since(t), 1)}
    try:
        time.sleep(0.3 * PACE)
        out["pictures in 1 s while nothing moves"] = len(watch(source, mirror, 1.0)) if way in (Session, Duplication) else "always"
        stage.ask(blink="program")
        out["a small place changes, ms"] = stats(watch(source, mirror, 1.5))
        if way in (Session, Duplication):
            whole, until = [], time.perf_counter() + 1.5 * PACE
            read = source._reader.read

            def timed(*a: Any) -> Any:                      # from the graphics card into numpy, without waiting for anything
                t = time.perf_counter()
                done = read(*a)
                whole.append(ms_since(t))
                return done
            source._reader.read = timed
            while time.perf_counter() < until:
                source._first = source._whole = True        # take nothing for known
                source.update(mirror)
                time.sleep(0.002)
            out["whole picture, ms"] = stats(whole)
    finally:
        stage.ask(blink="")
        source.close()
    return out


def left_out(way: Any, m: Monitor, stage: Stage, folder: Path) -> dict[str, Any]:
    """SetWindowDisplayAffinity against one way of taking pictures."""
    source, mirror = begin(way, m)
    out: dict[str, Any] = {}

    def look(name: str) -> None:
        watch(source, mirror, 0.4)
        out[name] = seen(mirror.pixels)
        save(mirror.pixels[TOP:TOP + HEIGHT, LEFT:LEFT + WIDTH], folder / f"{way.name}-{name}.png".replace(" ", "-"))
    try:
        look("ordinary")
        stage.leave_out(True)
        look("left out")
        for how in KINDS:
            stage.ask(window=how, show=False)
        watch(source, mirror, 0.2)
        for how in KINDS:
            stage.ask(window=how, show=True)
        look("hidden and shown again")
        stage.leave_out(True)
        look("asked once more")
    finally:
        stage.leave_out(False)
        try:
            look("ordinary again")
        finally:
            source.close()
    return out


def delays(way: Any, m: Monitor, stage: Stage) -> dict[str, Any]:
    """How long until a window that is to be left out has gone from the pictures, and until it is back."""
    source, mirror = begin(way, m)
    out: dict[str, list[float]] = {"the call": [], "gone": [], "back": []}
    never = 0
    try:
        for i in range(20):
            for on, name, colour in ((True, "gone", "program"), (False, "back", "bar")):
                t = time.perf_counter()
                stage.leave_out(on, ["plain"])
                out["the call"].append(ms_since(t))
                t = time.perf_counter()
                while at(mirror.pixels, "plain") != colour and ms_since(t) < 500:
                    fresh(source, mirror)
                if at(mirror.pixels, "plain") == colour:
                    out[name].append(ms_since(t))
                else:
                    never += 1
    finally:
        stage.leave_out(False, ["plain"])
        source.close()
    return {**{k: stats(v) for k, v in out.items()}, "never": never}


def the_list(m: Monitor, stage: Stage, folder: Path) -> dict[str, Any]:
    """The new way: a list of windows, here of another process, that are missing in the pictures of this one session only."""
    source, mirror = begin(Session, m)
    others, theirs = begin(Gdi, m)
    everything, times, wrong = tuple(stage.bars.values()), [], []
    try:
        for i in range(60):
            windows = () if i % 2 else everything
            t = time.perf_counter()
            source.leave_out(windows)
            source.wait(mirror)
            times.append(ms_since(t))
            if (now := seen(mirror.pixels)) != dict.fromkeys(KINDS, "program" if windows else "bar"):
                wrong.append(now)
        source.leave_out(everything[:2])
        source.wait(mirror)
        others.now(theirs)
        out: dict[str, Any] = {"a picture that is surely new, ms": stats(times), "wrong at once": wrong[:3], "wrong": f"{len(wrong)} of {len(times)}",
                               "with the first two on the list": seen(mirror.pixels), "others see": seen(theirs.pixels)}
        save(mirror.pixels, folder / "list.png")
        for on in (True, False):                                # a yellow frame around the monitor, and does it go away?
            source._session.is_border_required = on
            time.sleep(0.4 * PACE)
            others.now(theirs)
            edge = np.concatenate([theirs.pixels[1:4].ravel(), theirs.pixels[-4:-1].ravel()])
            colours, counts = np.unique(edge, return_counts=True)
            out["edge with border" if on else "edge without border"] = f"#{int(colours[counts.argmax()]) & 0xFFFFFF:06x} {counts.max() / edge.size:.0%}"
            out["border required reads back"] = source._session.is_border_required
            save(theirs.pixels, folder / f"border-{on}.png")
        return out
    finally:
        source.close()
        others.close()


def own_changes(way: Any, m: Monitor, stage: Stage) -> dict[str, Any]:
    """Does something that moves in a window that is left out still wake us?"""
    source, mirror = begin(way, m)
    out = {}
    try:
        for on in (False, True):
            if way is Session:
                source.leave_out((stage.bars["plain"],) if on else ())
                source.wait(mirror)
            else:
                stage.leave_out(on, ["plain"])
            stage.ask(blink="bar")
            watch(source, mirror, 0.3)
            out["left out" if on else "ordinary"] = f"{len(watch(source, mirror, 1.0))} pictures in 1 s"
            stage.ask(blink="")
    finally:
        stage.ask(blink="")
        stage.leave_out(False, ["plain"])
        source.close()
    return out


def as_the_program_does_it(way: Any, m: Monitor, stage: Stage, folder: Path) -> dict[str, Any]:
    """All of it together: 40 looks for the AI, with the bar in one window and a drawing in another."""
    s = Screen(m.handle)
    s.ways = [way]                                              # type: ignore[misc]
    s.own = Own(bars=(stage.bars["plain"],), drawings=stage.bars["layered_later"], shown=[place("plain")], drawn=[place("layered_later")],
                cord=Cord(stage.curtain))
    camera, watcher, looks, grabs, wrong = Camera(s), Watcher(m), [], [], []
    camera.grab()
    watcher.start()
    for i in range(40):
        t = time.perf_counter()
        for_the_ai, clean = camera.look()
        looks.append(ms_since(t))
        a, b = seen(for_the_ai), seen(clean)
        if (a["plain"], a["layered_later"], b["plain"], b["layered_later"]) != ("program", "bar", "program", "program"):
            wrong.append({"for the ai": a, "clean": b})
        for _ in range(3):
            time.sleep(0.03)
            t = time.perf_counter()
            camera.grab()
            grabs.append(ms_since(t))
    save(for_the_ai, folder / f"for-the-ai-{way.name}.png")
    save(clean, folder / f"clean-{way.name}.png")
    out = {"look ms": stats(looks), "grab ms": stats(grabs), "wrong": f"{len(wrong)} of 40", "examples": wrong[:2], "bar missing for others": watcher.result(),
           "way": s.way, "trouble": s.trouble}
    s.rest()
    return out


def magnifier(m: Monitor, stage: Stage, folder: Path) -> dict[str, Any]:
    glass = Magnifier(m)
    try:
        out: dict[str, Any] = {"nothing left out": seen(glass.picture([]))}
        out["left out"], times = seen(glass.picture(list(stage.bars.values()))), []
        for _ in range(20):
            t = time.perf_counter()
            picture = glass.picture([stage.bars["plain"]])
            times.append(ms_since(t))
        save(picture, folder / "magnifier.png")
        return {**out, "ms": stats(times), "what came": glass.header}
    finally:
        glass.close()


def print_window(m: Monitor, stage: Stage) -> dict[str, Any]:
    """The red window alone, as it paints itself, whatever lies on it."""
    room = Gdi(m)
    try:
        t = time.perf_counter()
        done = W.PrintWindow(stage.program, room._memory, 2)    # PW_RENDERFULLCONTENT
        W.GdiFlush()
        x, y, w, h = place("plain")
        return {"done": done, "ms": round(ms_since(t), 1), "behind the bar": name_of(int(room._pixels[y - TOP + h // 2, x - LEFT + w // 2]))}
    finally:
        room.close()


def what_the_calls_say(stage: Stage) -> dict[str, Any]:
    kinds = [*KINDS, *stage.unseen]
    out = {"while made": stage.said, "asked to be left out": stage.leave_out(True, kinds)}
    stage.leave_out(False, kinds)
    return out


def follow(camera: Camera, seconds: float) -> dict[str, Any]:
    """Look all the time while something happens to the monitor, and write down when it went how."""
    started, picture = time.perf_counter(), None
    story: list[tuple[int, str]] = []
    while ms_since(started) < seconds * 1000 * PACE:
        try:
            picture = camera.grab()
            now = f"{picture.shape[1]}x{picture.shape[0]} by {camera.screen.way}"
        except (Lost, Locked) as e:
            now = f"{type(e).__name__}: {e}"
        if not story or story[-1][1] != now:
            story.append((round(ms_since(started)), now))
        time.sleep(0.03)
    corner = seen(picture) if picture is not None and picture.shape[0] >= TOP + HEIGHT and picture.shape[1] >= LEFT + WIDTH else "too small"
    return {"story": story[:20], "at the end": corner}


def other_modes(m: Monitor, folder: Path) -> dict[str, Any]:
    now = DevMode(dmSize=C.sizeof(DevMode))
    W.EnumDisplaySettingsExW(m.device, CURRENT_MODE, C.byref(now), 0)
    i, mode = 0, DevMode(dmSize=C.sizeof(DevMode))
    sizes: set[tuple[int, int]] = set()
    while W.EnumDisplaySettingsExW(m.device, i, C.byref(mode), 0):
        sizes.add((mode.dmPelsWidth, mode.dmPelsHeight))
        i += 1
    here = now.dmPelsWidth, now.dmPelsHeight
    another = next((s for s in sorted(sizes) if s != here and s[0] >= 800 and s[1] >= 600), None)
    out: dict[str, Any] = {"now": here, "sizes": len(sizes)}
    s = Screen(m.handle)
    camera = Camera(s)
    camera.grab()

    def change(name: str, size: tuple[int, int] | None, turned: int) -> None:
        wish = DevMode(dmSize=C.sizeof(DevMode), dmFields=DM_WIDTH | DM_HEIGHT | DM_ORIENTATION, dmDisplayOrientation=turned)
        wish.dmPelsWidth, wish.dmPelsHeight = size or (0, 0)
        code = W.ChangeDisplaySettingsExW(m.device, C.byref(wish) if size else None, None, CDS_FULLSCREEN if size else 0, None)
        out[name] = {"answer": code, **follow(camera, 3.0)}
        save(camera._pixels, folder / f"mode-{name}.png".replace(" ", "-"))
    try:
        if another:
            change(f"{another[0]}x{another[1]}", another, 0)
        for turned in (1, 2, 3):
            change(f"turned {turned}", here if turned == 2 else here[::-1], turned)
    finally:
        change("as before", None, 0)
        s.rest()
    return out


def lock(m: Monitor) -> dict[str, Any]:
    camera = Camera(Screen(m.handle))
    camera.grab()
    done = W.LockWorkStation()
    return {"done": done, **follow(camera, 8.0), "desktop is ours": monitors.desktop_is_ours()}


# ------------------------------------------------------------------ all of it


def save(pixels: np.ndarray, path: Path) -> None:
    try:
        from PIL import Image
    except ImportError:
        return
    Image.fromarray(np.ascontiguousarray(pixels).view(np.uint8).reshape(*pixels.shape, 4)[..., 2::-1].copy()).save(path)


class Report:
    def __init__(self, folder: Path):
        self.folder = folder
        self.results: dict[str, Any] = {}
        folder.mkdir(parents=True, exist_ok=True)

    def add(self, name: str, work: Callable[..., Any], *args: Any) -> None:
        t = time.perf_counter()
        try:
            result = work(*args)
        except Exception as e:                      # the next one may work all the same
            result = {"FAILED": f"{type(e).__name__}: {e}", "where": traceback.format_exc().splitlines()[-6:]}
        self.results[name] = result
        print(f"\n== {name} ({ms_since(t) / 1000:.1f} s)\n{json.dumps(result, indent=1, default=str)}", flush=True)
        (self.folder / "result.json").write_text(json.dumps(self.results, indent=1, default=str), "utf-8")


def main() -> int:
    options = [a for a in sys.argv[1:] if a.startswith("--")]
    folder = Path(next((a for a in sys.argv[1:] if not a.startswith("--")), "first-run"))
    report = Report(folder)
    report.add("computer", computer)                # calls monitors.prepare(), which has to come before anything else
    report.add("cards", cards)
    report.add("every monitor", every_monitor, folder)
    stage, m = Stage(), monitors.monitors()[0]
    time.sleep(1)
    try:
        report.add("what the calls say", what_the_calls_say, stage)
        for way in WAYS:
            report.add(f"speed, {way.name}", speed, way, m, stage)
            report.add(f"left out, {way.name}", left_out, way, m, stage, folder)
        for way in WAYS[:3]:
            report.add(f"delays, {way.name}", delays, way, m, stage)
        report.add("the list", the_list, m, stage, folder)
        for way in WAYS[:2]:
            report.add(f"own changes, {way.name}", own_changes, way, m, stage)
        for way in WAYS[:3]:
            report.add(f"as the program does it, {way.name}", as_the_program_does_it, way, m, stage, folder)
        report.add("magnifier", magnifier, m, stage, folder)
        report.add("PrintWindow", print_window, m, stage)
        if "--modes" in options:
            report.add("other modes", other_modes, m, folder)
        if "--lock" in options:
            report.add("lock", lock, m)
    finally:
        stage.close()
    if page := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(page, "a", encoding="utf-8") as f:
            f.write(f"```json\n{json.dumps(report.results, indent=1, default=str)}\n```\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
