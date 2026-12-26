"""The first run on a real Windows. It asks the real one everything that the tests on Linux could only assume.

    python tools/fetch_loader.py tandem_win
    python tools/probe.py probe                 (needs pillow and psutil, and the folder of the project in TANDEM)

It opens a window that stands for the program the person works in, starts the ui as the core does, presses real buttons, types real
keys and looks at the real screen. For about a minute nobody may touch mouse and keyboard. Each finding is one line: PASS, FAIL, or
NOTE for what is only measured. The folder gets report.json and pictures. It ends with 0 even when something failed, because the
findings are what we want.
"""
from __future__ import annotations

import ctypes as C
import json
import os
import platform
import subprocess
import sys
import sysconfig
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), *filter(None, [os.environ.get("TANDEM")])]

import psutil  # noqa: E402
from PIL import ImageGrab  # noqa: E402

from tandem_win import com, front, glass, main, pixels  # noqa: E402
from tandem_win import win32 as w  # noqa: E402
from tandem_win.com import POINT, RECT  # noqa: E402
from tandem_win.loop import Loop, Rect, Window, monitor, prepare  # noqa: E402
from tandem_win.webview2 import CLEAR, Page, Runtime  # noqa: E402

EXTRA = """
user32    PeekMessageW b phuuu
user32    EnumDisplayDevicesW b supu
user32    GetWindowRgnBox i hp
user32    GetWindowTextW i hpi
user32    GetTopWindow h h
user32    SetWindowDisplayAffinity b hu
dwmapi    DwmEnableBlurBehindWindow i hp
"""
w.load(EXTRA)
PM_REMOVE, INPUT_KEYBOARD, KEY_UP, KEY_UNICODE, SW_MINIMIZE = 1, 1, 2, 4, 6
MOVE, LEFT_DOWN, LEFT_UP, ABSOLUTE = 0x1, 0x2, 0x4, 0x8000
INK, ORANGE, PALE, BLUE = (0x12, 0x15, 0x1C), (0xFF, 0x7A, 0x1A), (246, 246, 248), (40, 90, 160)
VK_RETURN, WM_CHAR = 0x0D, 0x102

findings: list[dict] = []
out = Path(sys.argv[1] if len(sys.argv) > 1 else "probe")


def found(kind: str, what: str, detail: Any = "") -> None:
    findings.append({"kind": kind, "what": what, "detail": detail})
    print(f"{kind:4}  {what}{'' if detail == '' else f'   [{detail}]'}", flush=True)


def check(what: str, good: Any, detail: Any = "") -> bool:
    found("PASS" if good else "FAIL", what, detail)
    return bool(good)


# ---------------------------------------------------------------- the desk


class BLURBEHIND(C.Structure):
    _fields_ = [("dwFlags", C.c_uint32), ("fEnable", C.c_int32), ("hRgnBlur", C.c_void_p), ("fTransitionOnMaximized", C.c_int32)]


class DISPLAY_DEVICEW(C.Structure):                                                                                  # noqa: N801
    _fields_ = [("cb", C.c_uint32), ("DeviceName", C.c_wchar * 32), ("DeviceString", C.c_wchar * 128), ("StateFlags", C.c_uint32), ("DeviceID", C.c_wchar * 128),
                ("DeviceKey", C.c_wchar * 128)]


class Program(Window):
    """What the person works in: pale on the left, blue stripes on the right. It writes down what it is given."""

    def __init__(self, area: Rect):
        super().__init__("The program", w.WS_POPUP, w.WS_EX_APPWINDOW)
        self.clicks: list[tuple[int, int]] = []
        self.text = ""
        self._brushes = [w.CreateSolidBrush(b << 16 | g << 8 | r) for r, g, b in (PALE, BLUE)]
        self.move(area)
        w.ShowWindow(self.hwnd, w.SW_SHOWNORMAL)

    def on_message(self, message: int, wide: int, long: int) -> int | None:
        if message == w.WM_ERASEBKGND:
            _x, _y, width, height = self.rect()
            w.FillRect(wide, C.byref(RECT(0, 0, width, height)), self._brushes[0])
            for y in range(0, height, 40):
                w.FillRect(wide, C.byref(RECT(width // 2, y, width, y + 20)), self._brushes[1])
            return 1
        if message == w.WM_LBUTTONDOWN:
            self.clicks.append((w.signed_low(long), w.signed_high(long)))
        elif message == WM_CHAR:
            self.text += chr(wide)
        return None


def pump(seconds: float, until: Callable[[], Any] = lambda: False) -> Any:
    """Let our own window live for so long, or until something is true. Returns that."""
    m, end = w.MSG(), time.perf_counter() + seconds
    while True:
        while w.PeekMessageW(C.byref(m), None, 0, 0, PM_REMOVE):
            w.TranslateMessage(C.byref(m))
            w.DispatchMessageW(C.byref(m))
        if (answer := until()) or time.perf_counter() > end:
            return answer
        time.sleep(0.002)


def mouse(x: int, y: int, *buttons: int) -> None:
    """Move there, and then the buttons, all in one go, as the AI's hand does it."""
    m = monitor().whole
    events = [w.INPUT(type=w.INPUT_MOUSE) for _ in range(1 + len(buttons))]
    events[0].mi.dx, events[0].mi.dy = (x * 65536 + 32768) // m.w, (y * 65536 + 32768) // m.h
    for e, flags in zip(events, (MOVE | ABSOLUTE, *buttons)):
        e.mi.dwFlags = flags
    w.SendInput(len(events), (w.INPUT * len(events))(*events), C.sizeof(w.INPUT))


def click(x: int, y: int) -> None:
    mouse(x, y, LEFT_DOWN, LEFT_UP)


def write(text: str) -> None:
    units = memoryview(text.encode("utf-16-le")).cast("H")
    events = [w.INPUT(type=INPUT_KEYBOARD) for _ in range(2 * len(units))]
    for i, e in enumerate(events):
        e.ki.wScan, e.ki.dwFlags = units[i // 2], KEY_UNICODE | (KEY_UP if i % 2 else 0)
    w.SendInput(len(events), (w.INPUT * len(events))(*events), C.sizeof(w.INPUT))


def press(key: int) -> None:
    events = [w.INPUT(type=INPUT_KEYBOARD) for _ in range(2)]
    for e, flags in zip(events, (0, KEY_UP)):
        e.ki.wVk, e.ki.dwFlags = key, flags
    w.SendInput(2, (w.INPUT * 2)(*events), C.sizeof(w.INPUT))


def colour(x: int, y: int) -> pixels.Colour:
    return (pixels.look(Rect(x, y, 1, 1)) or [(-1, -1, -1)])[0]


def shape_of(hwnd: int) -> Rect:
    """Around everything that is left of a window that was cut into shape, on the screen."""
    box, whole = RECT(), RECT()
    w.GetWindowRgnBox(hwnd, C.byref(box))
    w.GetWindowRect(hwnd, C.byref(whole))
    return Rect(whole.left + box.left, whole.top + box.top, box.right - box.left, box.bottom - box.top)


def under(x: int, y: int) -> int:
    return w.GetAncestor(w.WindowFromPoint(POINT(x, y)), w.GA_ROOT) or 0


def picture(name: str) -> None:
    ImageGrab.grab(include_layered_windows=True).save(out / f"{name}.png")              # the glass is one of them


# ---------------------------------------------------------------- the ui, as the core sees it


class Ui:
    def __init__(self) -> None:
        self.start = time.perf_counter()
        self.process = subprocess.Popen([sys.executable, "-m", "tandem_win.main"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=ROOT,
                                        env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path[:2]), "PYTHONIOENCODING": "utf-8"})
        self.heard: list[tuple[float, dict]] = []
        self.log: list[str] = []
        self._n = 0
        for stream, take in ((self.process.stdout, lambda line: self.heard.append((time.perf_counter(), json.loads(line)))),
                             (self.process.stderr, lambda line: self.log.append(line.decode(errors="replace").rstrip()))):
            threading.Thread(target=lambda s=stream, t=take: [t(line) for line in s], daemon=True).start()

    def say(self, m: dict) -> None:
        self.process.stdin.write(json.dumps(m, ensure_ascii=False).encode() + b"\n")                                 # type: ignore[union-attr]
        self.process.stdin.flush()                                                                                   # type: ignore[union-attr]

    def tell(self, name: str, /, **p: Any) -> None:
        self.say({"e": name, "p": p})

    def ask(self, name: str, /, **p: Any) -> tuple[dict | None, float]:
        """The answer to a request, and after how many ms it came."""
        self._n, start = self._n + 1, time.perf_counter()
        self.say({"id": self._n, "m": name, "p": p})
        answer = pump(15, lambda n=self._n: next((m for _t, m in list(self.heard) if m.get("id") == n), None))
        return (answer["r"] if answer and answer.get("ok") else None), round((time.perf_counter() - start) * 1000, 1)

    def wait(self, name: str, seconds: float = 5) -> dict | None:
        """The next event of this name, which is then used up."""
        def look() -> dict | None:
            for i, (_t, m) in enumerate(self.heard):
                if m.get("e") == name:
                    del self.heard[: i + 1]
                    return {"at": _t, **m["p"]}
            return None
        return pump(seconds, look)

    def family(self) -> list[psutil.Process]:
        try:
            return psutil.Process(self.process.pid).children(recursive=True)
        except psutil.NoSuchProcess:
            return []


# ---------------------------------------------------------------- the questions


def facts() -> None:
    v = sys.getwindowsversion()                                                                                      # type: ignore[attr-defined]
    m = monitor()
    adapters, d, i = [], DISPLAY_DEVICEW(cb=C.sizeof(DISPLAY_DEVICEW)), 0
    while w.EnumDisplayDevicesW(None, i, C.byref(d), 0):
        adapters.append(d.DeviceString)
        i += 1
    found("NOTE", "this computer", {"windows": f"{v.major}.{v.minor}.{v.build}", "server": v.product_type != 1, "machine": platform.machine(), "python": f"{platform.python_version()} for {sysconfig.get_platform()}",
                                    "screen": m.whole[2:], "free": m.free[2:], "scale": m.scale, "graphics": sorted(set(adapters)), "cores": os.cpu_count()})


def clear_the_desk() -> None:
    """On GitHub's machines a console of the runner lies on the screen and would take the clicks."""
    window, title = w.GetTopWindow(None), C.create_unicode_buffer(256)
    while window:
        w.GetWindowTextW(window, title, 256)
        if w.IsWindowVisible(window) and "hosted-compute-agent" in title.value:
            w.ShowWindow(window, SW_MINIMIZE)
        window = w.GetWindow(window, w.GW_HWNDNEXT)


def looking() -> None:
    """The glass proves itself by looking at the screen. Is that worth anything? It has to notice a sheet that really is opaque."""
    sample = glass.Sample()
    sheet = Window("An opaque sheet", w.WS_POPUP, w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE | w.WS_EX_LAYERED | w.WS_EX_TRANSPARENT, "TandemPanel")
    w.SetLayeredWindowAttributes(sheet.hwnd, 0, 255, w.LWA_ALPHA)
    sheet.move(glass.PROOF)
    sample.show(True)
    pump(0.25)
    check("two colours in the corner can be read from the screen", sample.in_sight(), pixels.look(glass.BELOW, 2, 1))
    w.ShowWindow(sheet.hwnd, w.SW_SHOWNOACTIVATE)
    sheet.raise_()
    pump(0.25)
    check("an opaque layered sheet over them is noticed", not sample.in_sight(), pixels.look(glass.BELOW, 2, 1))
    for window in (sheet, sample):
        w.ShowWindow(window.hwnd, w.SW_HIDE)


def out_of_the_picture(hwnd: int) -> dict:
    """WDA_EXCLUDEFROMCAPTURE on a window with a web page in it: is it gone from pictures, how soon, and does it come back?"""
    def orange() -> bool:
        return any(pixels.alike(c, ORANGE, 40) for c in pixels.look(Rect(230, 380, 160, 120), 80, 60))
    times = {}
    for step, affinity, wanted in (("gone after ms", 0x11, False), ("back after ms", 0, True)):
        start, taken = time.perf_counter(), w.SetWindowDisplayAffinity(hwnd, affinity)
        good = taken and pump(1, lambda: orange() == wanted)
        times[step] = round((time.perf_counter() - start) * 1000, 1) if good else f"never (error {w.last_error()})" if not taken else "never"
    return times


def recipes(loop: Loop, runtime: Runtime, program: Program) -> None:
    """Which kinds of window are see-through with a WebView2 inside, and which let a click through where nothing is painted?"""
    only, through = w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE, w.WS_EX_LAYERED | w.WS_EX_TRANSPARENT
    for name, ex, old in (("no redirection bitmap (the bar)", w.WS_EX_NOREDIRECTIONBITMAP, False), ("the same, layered and transparent (the glass)", w.WS_EX_NOREDIRECTIONBITMAP | through, False),
                          ("DwmEnableBlurBehindWindow with an empty region (as Tauri did it)", 0, True), ("nothing special", 0, False)):
        window, ready, start = Window("Tandem", w.WS_POPUP, only | ex), [], time.perf_counter()
        area = Rect(100, 300, 400, 300)
        before = colour(130, 330)
        if ex & w.WS_EX_LAYERED:
            w.SetLayeredWindowAttributes(window.hwnd, 0, 255, w.LWA_ALPHA)
        if old:
            empty = w.CreateRectRgn(0, 0, -1, -1)
            w.DwmEnableBlurBehindWindow(window.hwnd, C.byref(BLURBEHIND(3, 1, empty, 0)))
            w.DeleteObject(empty)
        page = Page("draw", runtime, window.hwnd, lambda e, _p, r=ready: r.append(e), lambda: None, loop.call, colour=CLEAR, exact=True)
        window.move(area, on_top=True)
        page.resize(area.w, area.h, 1.0)
        page.show(True)
        w.ShowWindow(window.hwnd, w.SW_SHOWNOACTIVATE)
        page.send("words", words={}, language="en")
        page.send("mark", ops=[{"op": "box", "x": 150, "y": 100, "w": 120, "h": 80, "label": ""}], mouse=None)
        there = pump(15, lambda: "ready" in ready)
        painted = pump(4, lambda: any(pixels.alike(c, ORANGE, 40) for c in pixels.look(Rect(230, 380, 160, 120), 80, 60)))
        pump(0.3)
        clear = pixels.alike(colour(130, 330), before)
        found("NOTE", f"recipe: {name}", {"page ready after ms": round((time.perf_counter() - start) * 1000) if there else None, "painted": bool(painted), "see-through": clear,
                                          "a clear place is": "the program's" if under(130, 330) == program.hwnd else "ours", "keyboard": "the program's" if front.in_front() == program.hwnd else "gone",
                                          "left out of a picture": out_of_the_picture(window.hwnd) if painted else None})
        page.close()
        w.ShowWindow(window.hwnd, w.SW_HIDE)
        pump(0.2)


def the_ui(program: Program) -> None:
    k = monitor().scale
    ui = Ui()
    ids, _ms = ui.ask("hello")
    if not check("the ui answers hello", ids, "" if ids else "\n".join(ui.log[-12:])):
        return
    ready = ui.wait("ready", 30)
    if not check("the bar's page is ready", ready, "\n".join(ui.log[-12:]) if not ready else f"{(ready['at'] - ui.start) * 1000:.0f} ms after the start"):
        return
    ui.tell("settings", values={"language": "en", "hotkey": "ctrl+alt+j", "position": "center"}, options={"mics": []}, open=False)
    ui.tell("mic", on=False, available=True)
    pump(1.2)
    found("NOTE", "the glass", next((line for line in ui.log if "see-through" in line), "proved to be see-through"))

    # ---- it is there, and only where it shows something
    asked = time.perf_counter()
    ui.tell("show", focus=False)
    pump(3, lambda: w.IsWindowVisible(ids["bar"]) and shape_of(ids["bar"]).w > 50)
    pump(0.4)
    c = shape_of(ids["bar"])                                        # with the ring of 3 css px
    middle = c.x + c.w // 2, c.y + c.h // 2
    seen = pump(3, lambda: pixels.alike(colour(middle[0], c.y + round(8 * k)), INK))
    check("the bar can be seen", seen, {"ms": round((time.perf_counter() - asked) * 1000), "capsule": c, "colour": colour(middle[0], c.y + round(8 * k))})
    check("the edge of the bar is see-through", pixels.alike(colour(c.x + 1, c.y + 1), PALE) or pixels.alike(colour(c.x + 1, c.y + 1), BLUE), colour(c.x + 1, c.y + 1))
    picture("bar")
    check("opening it did not take the keyboard", front.in_front() == program.hwnd)
    window = RECT()
    w.GetWindowRect(ids["bar"], C.byref(window))
    for name, (x, y) in {"beside the capsule": (window.left + round(40 * k), middle[1]), "below it": (middle[0], c.y + c.h + round(30 * k)), "in its corner": (c.x + 1, c.y + 1)}.items():
        program.clicks.clear()
        click(x, y)
        check(f"a click {name} reaches the program", pump(1, lambda: program.clicks), (x, y))

    # ---- a button takes no keyboard
    program.text = ""
    click(c.x + c.w - round((3 + 6 + 26 + 4 + 16) * k), middle[1])
    check("a click on the microphone button arrives", ui.wait("mic", 2))
    write("a")
    pump(1, lambda: program.text)
    check("and the program keeps the keyboard", front.in_front() == program.hwnd and program.text == "a", {"typed": program.text})
    ui.tell("mic", on=False, available=True)
    pump(0.5)

    # ---- the text field takes it, and gives it back
    asked = time.perf_counter()
    click(middle[0] - round(40 * k), middle[1])
    got = pump(3, lambda: front.in_front() == ids["bar"])
    check("a click on the text field brings the keyboard", got, {"ms": round((time.perf_counter() - asked) * 1000), "log": [line for line in ui.log if "way" in line or "keyboard" in line]})
    pump(0.4)
    write("เปิด Chrome หาร้านกาแฟ")
    pump(0.6)
    picture("typing")
    press(VK_RETURN)
    said = ui.wait("submit", 3)
    check("Thai text arrives as it was typed", said and said["text"] == "เปิด Chrome หาร้านกาแฟ", said and said["text"])
    check("afterwards the program has the keyboard again", pump(2, lambda: front.in_front() == program.hwnd))
    program.text = ""
    write("b")
    check("and gets what is typed", pump(1, lambda: program.text == "b"), program.text)

    # ---- a question
    ui.tell("state", state="confirm", text="", sub="")
    ui.tell("confirm", id="c1", title="Send this?", detail="Button Send", note="", kind="send", seconds=None, offer_all=False)
    pump(1.2)
    picture("card")
    r = shape_of(ids["bar"])
    click(r.x + round((3 + 309) * k), r.y + r.h - round((3 + 16 + 20) * k))
    yes = ui.wait("answer", 2)
    check("a click on yes arrives, and the program keeps the keyboard", yes and yes["yes"] is True and front.in_front() == program.hwnd, yes)
    ui.tell("close_card", id="c1")
    ui.tell("state", state="idle", text="", sub="")
    pump(0.8)

    # ---- dragging
    c = shape_of(ids["bar"])
    x, y = c.x + round(60 * k), c.y + c.h // 2
    mouse(x, y, LEFT_DOWN)
    for step in range(1, 21):
        mouse(x - step * x // 21, y)
        pump(0.02)
    mouse(round(20 * k), y, LEFT_UP)
    moved = ui.wait("set", 2)
    w.GetWindowRect(ids["bar"], C.byref(window))
    check("the bar can be dragged to the left end", moved and moved.get("value") == "left" and window.left <= 1, {"event": moved, "left": window.left})
    ui.tell("settings", values={"language": "en", "hotkey": "ctrl+alt+j", "position": "center"}, options={"mics": []}, open=False)
    pump(0.5)

    # ---- what the driver asks of the bar
    c = shape_of(ids["bar"])
    at = c.x + round(60 * k), c.y + c.h // 2
    done, ms = ui.ask("aside", on=True)
    program.clicks.clear()
    click(*at)
    check("aside lets a click of the AI through the bar", done is not None and pump(1, lambda: program.clicks), {"answer after ms": ms})
    pump(0.2)
    now = colour(middle[0], c.y + round(8 * k)), colour(c.x + 1, c.y + 1)
    check("and the bar looks as before, with a see-through edge", pixels.alike(now[0], INK) and (pixels.alike(now[1], PALE) or pixels.alike(now[1], BLUE)), now)
    ui.ask("aside", on=False)
    check("then it takes the mouse again", under(*at) == ids["bar"])
    click(middle[0] - round(40 * k), middle[1])
    pump(2, lambda: front.in_front() == ids["bar"])
    done, ms = ui.ask("give_back")
    check("give_back has given the keyboard back when it answers", done == {"had": True} and front.in_front() == program.hwnd, {"answer after ms": ms})

    # ---- the drawings
    grid = monitor().whole
    before = pixels.look(grid, 48, 27)
    ui.tell("mark", ops=[{"op": "circle", "x": 300, "y": 500, "r": 70, "label": "here"}])
    ring = Rect(round(220 * k), round(420 * k), round(160 * k), round(160 * k))
    drawn = pump(3, lambda: sum(pixels.alike(p, ORANGE, 40) for p in pixels.look(ring, 80, 80)) > 60)
    pump(0.6)
    after = pixels.look(grid, 48, 27)
    changed = sum(not pixels.alike(a, b) for a, b in zip(before, after)) / max(1, len(after))
    check("a circle is drawn, and the rest of the screen stays in sight", drawn and changed < 0.1, {"changed": f"{changed:.1%}"})
    picture("glass")
    program.clicks.clear()
    click(round(300 * k), round(500 * k))
    check("a click inside the circle reaches the program", pump(1, lambda: program.clicks))
    check("the taskbar is still in front of the program", under(grid.w // 2, grid.h - 4) != program.hwnd or monitor().free.h == grid.h)
    x_ = shape_of(ids["catcher"])
    if check("the small x takes the mouse", w.IsWindowVisible(ids["catcher"]) and under(x_.x + x_.w // 2, x_.y + x_.h // 2) == ids["catcher"], x_):
        click(x_.x + x_.w // 2, x_.y + x_.h // 2)
        check("and removes the drawing", pump(2, lambda: not w.IsWindowVisible(ids["overlay"])))
    check("nothing of this took the keyboard", front.in_front() == program.hwnd)

    # ---- the settings
    ui.tell("settings", values={"language": "en", "hotkey": "ctrl+alt+j", "position": "center"}, options={"mics": []}, open=True)
    check("the settings come to the front", pump(4, lambda: front.in_front() == ids["settings"]))
    pump(1.5)
    picture("settings")
    w.PostMessageW(ids["settings"], w.WM_CLOSE, 0, 0)
    check("and go again", pump(2, lambda: not w.IsWindowVisible(ids["settings"])) and pump(2, lambda: front.in_front() == program.hwnd))

    # ---- what it costs
    cost("the bar stands still", ui)
    ui.tell("mark", ops=[{"op": "circle", "x": 300, "y": 500, "r": 70, "label": "here"}])
    pump(1.5)
    cost("the bar and a drawing stand still", ui)
    ui.tell("state", state="acting", text="", sub="")
    pump(0.6)
    cost("the arrowheads sway, as while the AI works", ui)
    ui.tell("unmark")
    ui.tell("state", state="idle", text="", sub="")
    pump(0.5)

    # ---- when it dies
    for p in ui.family():
        if "--type=renderer" in " ".join(p.cmdline()):
            p.kill()
    pump(0.5)
    check("the page comes back after its process was killed", pump(8, lambda: pixels.alike(colour(middle[0], shape_of(ids["bar"]).y + round(8 * k)), INK)) and ui.process.poll() is None, ui.log[-4:])
    browser = next((p for p in ui.family() if p.name().lower() == "msedgewebview2.exe" and "--type=" not in " ".join(p.cmdline())), None)
    if browser:
        browser.kill()
        check("the ui leaves when the browser has gone, so that the core starts it again", pump(6, lambda: ui.process.poll() is not None), ui.process.poll())
    found("NOTE", "log of the ui", ui.log[-40:])


def cost(what: str, ui: Ui) -> None:
    def used(p: psutil.Process) -> float | None:
        try:
            return sum(p.cpu_times()[:2])
        except psutil.Error:                # it has just ended
            return None
    before = {p: used(p) for p in (psutil.Process(ui.process.pid), *ui.family())}
    pump(5)
    rows: dict[str, list[tuple[int, float]]] = {}
    for p, then in before.items():
        if then is None or (now := used(p)) is None:
            continue
        kind = "python" if p.pid == ui.process.pid else next((part[7:] for part in " ".join(p.cmdline()).split() if part.startswith("--type=")), "browser")
        rows.setdefault(kind, []).append((round(p.memory_info().private / 1e6), round((now - then) / 5 * 100, 1)))
    each = [r for rs in rows.values() for r in rs]
    found("NOTE", what, {"MB private": sum(r[0] for r in each), "percent of a core": round(sum(r[1] for r in each), 1), "each (MB, %)": rows})


def leaving() -> None:
    ui = Ui()
    ready = ui.wait("ready", 30)
    found("NOTE", "a second start takes ms", round((ready["at"] - ui.start) * 1000) if ready else ui.log[-6:])
    family, start = ui.family(), time.perf_counter()
    ui.process.stdin.close()                                                                                         # type: ignore[union-attr]
    check("the ui leaves when the core has gone", pump(4, lambda: ui.process.poll() is not None), round((time.perf_counter() - start) * 1000))
    left = pump(8, lambda: not [p for p in family if p.is_running()])
    check("and leaves nothing behind", left, [] if left else [p.name() for p in family if p.is_running()])


def everything() -> None:
    out.mkdir(parents=True, exist_ok=True)
    prepare()
    com.free = w.CoTaskMemFree
    facts()
    clear_the_desk()
    loop, m = Loop(), monitor()
    program = Program(m.free)
    front.to_front(program.hwnd)
    pump(0.5)
    if not check("this session has a real desktop", front.in_front() == program.hwnd and pixels.alike(colour(60, m.free.h - 60), PALE), colour(60, m.free.h - 60)):
        return
    runtime = Runtime(main.load(ROOT / "tandem_win" / "WebView2Loader.dll"), out.resolve() / "data", ROOT / "web")
    os.environ["TANDEM_WEB"] = str(ROOT / "web")
    if not check("a WebView2 runtime is installed", runtime.version(), runtime.version()):
        return
    for part in (looking, lambda: recipes(loop, runtime, program), lambda: the_ui(program), leaving):
        try:
            part()
        except Exception:                   # one broken question must not hide the others
            found("FAIL", "the probe itself", traceback.format_exc())
        front.to_front(program.hwnd)
        pump(0.3)


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")                                                                         # type: ignore[union-attr]
    try:
        everything()
    finally:
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.json").write_text(json.dumps(findings, ensure_ascii=False, indent=1, default=str), "utf-8")
        failed = [f["what"] for f in findings if f["kind"] == "FAIL"]
        print(f"\n{sum(f['kind'] == 'PASS' for f in findings)} passed, {len(failed)} failed" + "".join(f"\n  - {x}" for x in failed), flush=True)
    os._exit(0)
