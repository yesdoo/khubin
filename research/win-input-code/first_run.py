"""The first run on a real Windows: measures what nobody could tell us on Linux.

    set PYTHONPATH=<folder of tandem>;<this folder>
    python first_run.py out.json                    all experiments that disturb nobody for long (some 3 minutes; the mouse moves!)
    python first_run.py out.json marks typing       only these
    python first_run.py out.json listen             20 seconds in which somebody uses touchpad, touch screen, pen, AnyDesk, a phone: what does it look like?
    python first_run.py out.json lock               locks the screen: on a machine that nobody needs afterwards

Every experiment is on its own; what fails is written down and the next one goes on. Made for GitHub's machines (see
checks/windows.yml), where it runs as administrator with UAC switched off; on a PC run it from an ordinary prompt.
"""
from __future__ import annotations

import binascii
import ctypes as C
import json
import os
import platform
import random
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

from tandem.driver import keys
from tandem.driver.stop import Refused, Stop
from win import api, clipboard, forward, process, reach, send, strokes
from win.api import DWORD, HANDLE, HWND, cursor, error, front, last_input, user32
from win.keyboard import Keyboard
from win.mouse import Mouse
from win.watch import Watcher

process.begin()
more = C.WinDLL("user32", use_last_error=True)
more.GetWindowTextW.argtypes = [HWND, C.c_wchar_p, C.c_int32]
more.GetClassNameW.argtypes = [HWND, C.c_wchar_p, C.c_int32]
more.SendMessageTimeoutW.argtypes = [HWND, DWORD, C.c_size_t, C.c_void_p, DWORD, DWORD, C.POINTER(C.c_size_t)]
ENUM = C.WINFUNCTYPE(C.c_int32, HWND, C.c_ssize_t)
more.EnumWindows.argtypes, more.EnumChildWindows.argtypes, more.IsWindowVisible.argtypes = [ENUM, C.c_ssize_t], [HWND, ENUM, C.c_ssize_t], [HWND]
more.CreateDesktopW.argtypes, more.CreateDesktopW.restype = [C.c_wchar_p, C.c_wchar_p, C.c_void_p, DWORD, DWORD, C.c_void_p], HANDLE
more.OpenInputDesktop.argtypes, more.OpenInputDesktop.restype = [DWORD, C.c_int32, DWORD], HANDLE
more.SwitchDesktop.argtypes, more.CloseDesktop.argtypes = [HANDLE], [HANDLE]

TEXT = ("The quick brown fox jumps over the lazy dog. สวัสดีครับ วันนี้อากาศดีมาก ก็เลยอยากไปกินน้ำแข็งไส ที่ร้านเดิม — 25 °C, 100 % 😀👍🏽 "
        "aaaabbbbcccc 1122334455 ((((  [[[[ \"quotes\" 'and' `ticks` ")
PAGE = """<!doctype html><meta charset=utf-8><title>R</title><textarea id=t style="width:95vw;height:90vh" autofocus></textarea><script>
const t = document.getElementById('t'), crc = s => { let c = -1; for (const b of new TextEncoder().encode(s)) { c ^= b; for (let i = 0; i < 8; i++) c = c >>> 1 ^ (c & 1 ? 0xEDB88320 : 0) } return (~c >>> 0) };
t.oninput = () => document.title = 'R ' + [...t.value].length + ' ' + crc(t.value); setInterval(() => t.focus(), 200)</script>"""
CONSOLE = "import sys; f = open(sys.argv[1], 'w', encoding='utf-8')\nfor line in sys.stdin: f.write(line); f.flush()"
WINDOW = """import sys, tkinter as tk
r = tk.Tk(); r.title(sys.argv[1]); r.geometry(sys.argv[2]); menu = tk.Menu(r); file = tk.Menu(menu, tearoff=0); file.add_command(label="Nothing")
menu.add_cascade(label="File", menu=file, underline=0); r.config(menu=menu); t = tk.Text(r); t.pack(fill="both", expand=1); t.focus_set()
def save():
    if len(sys.argv) > 3: open(sys.argv[3], "w", encoding="utf-8").write(t.get("1.0", "end-1c"))
    r.after(200, save)
save(); r.mainloop()"""
SWING = """import javax.swing.*; import java.nio.file.*;
public class Target { public static void main(String[] a) { SwingUtilities.invokeLater(() -> { var f = new JFrame("R swing"); var t = new JTextArea();
 t.setLineWrap(true); f.add(t); f.setSize(900, 600); f.setVisible(true); t.requestFocus();
 new Timer(200, e -> { try { Files.writeString(Path.of(a[0]), t.getText()); } catch (Exception x) {} }).start(); }); } }"""


class Own:                      # no windows of our own in here
    windows: set[int] = set()

    def bring_forward(self, x: int, y: int) -> None: ...

    def aside(self, x: int, y: int) -> Any:
        import contextlib
        return contextlib.nullcontext()


class Tools:
    def __init__(self) -> None:
        self.sender, self.stop, self.told = send.Sender(), Stop(), []
        self.watch()
        self.keyboard = Keyboard(self.sender, self.stop, lambda: self.watcher.modifier_at)
        self.mouse = Mouse(self.sender, self.stop, self.keyboard, Own())
        self.exact = process.Exact()

    def watch(self, clock: bool = False) -> None:
        self.watcher = Watcher(self.sender, self.stop, Own(), 1.0, lambda event, **p: self.told.append((time.perf_counter_ns(), event, p)),
                               lambda what: self.told.append((time.perf_counter_ns(), "changed", what)), clock)
        self.watcher.start()
        self.watcher.ready.wait(5)

    def blind(self) -> None:
        """Raw input goes to one window of a process only, the last that asked: two watchers at a time would be one."""
        self.watcher.end()
        self.watcher.join(5)

    def new(self) -> int:
        """A new piece of work, with the watcher on. Nobody is at these machines: a takeover in here is a false alarm."""
        self.stop.newer(self.stop.generation + 1)
        self.watcher.arm(True).result(2)
        return self.stop.generation


# ------------------------------------------------------------------ windows of others


def title(w: int) -> str:
    text = C.create_unicode_buffer(600)
    more.GetWindowTextW(w, text, 600)
    return text.value


def kind(w: int) -> str:
    text = C.create_unicode_buffer(200)
    more.GetClassNameW(w, text, 200)
    return text.value


def pid_of(w: int) -> int:
    pid = DWORD()
    user32.GetWindowThreadProcessId(w, C.byref(pid))
    return pid.value


def all_windows() -> list[int]:
    found: list[int] = []
    more.EnumWindows(ENUM(lambda w, _: found.append(w) or 1 if more.IsWindowVisible(w) and title(w) else 1), 0)
    return found


def children(w: int) -> list[int]:
    found: list[int] = []
    more.EnumChildWindows(w, ENUM(lambda c, _: found.append(c) or 1), 0)
    return found


def start(command: list[str], right: Callable[[int], bool], seconds: float = 25, **how: Any) -> int:
    before = set(all_windows())
    subprocess.Popen(command, **how)
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if w := next((w for w in all_windows() if w not in before and right(w)), 0):
            time.sleep(1.0)
            return w
        time.sleep(0.1)
    raise TimeoutError(f"no window came for {command[0]}; there are {[title(w) for w in all_windows()][:20]}")


def text_of(control: int) -> str:
    text, got = C.create_unicode_buffer(200_000), C.c_size_t()
    more.SendMessageTimeoutW(control, 0x0D, 200_000, C.cast(text, C.c_void_p), 2, 2000, C.byref(got))            # WM_GETTEXT
    return text.value.replace("\r\n", "\n").replace("\r", "\n")


def own(name: str, place: str = "700x500+100+100", *more_: str) -> int:
    return start([sys.executable, "-c", WINDOW, name, place, *more_], lambda w: title(w) == name)


def end(*windows: int) -> None:
    """By the process of the window: on Windows 11 notepad.exe only passes the wish on to another one."""
    for w in windows:
        if pid := pid_of(w):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)


# ------------------------------------------------------------------ the experiments


def basics(t: Tools) -> Any:
    v = sys.getwindowsversion()                                     # type: ignore[attr-defined]
    blocked, routing = C.c_int32(-1), DWORD(9)
    user32.SystemParametersInfoW(0x1026, 0, C.byref(blocked), 0)    # SPI_GETBLOCKSENDINPUTRESETS
    user32.SystemParametersInfoW(api.SPI_GETMOUSEWHEELROUTING, 0, C.byref(routing), 0)
    return {"windows": f"{v.major}.{v.minor}.{v.build} type {v.product_type}", "machine": platform.machine(), "python": sys.version, "watcher": t.watcher.failure or "ok",
            "level": hex(reach.Reach().ours), "screen": reach.Lock().state() or "ours", "desk": [user32.GetSystemMetrics(i) for i in (76, 77, 78, 79)],
            "monitors": user32.GetSystemMetrics(80), "mouse there": user32.GetSystemMetrics(19), "remote session": user32.GetSystemMetrics(0x1000), "cursor": cursor(),
            "layouts": [hex(h) for h in strokes.layouts()], "wheel routing": routing.value, "injected input does not reset the screen saver": blocked.value,
            "monotonic": time.get_clock_info("monotonic").implementation, "front": [title(front()), kind(front())]}


def rounding(t: Tools) -> Any:
    """Does every pixel get hit, and how does Windows compute the way back?"""
    left, top, width, height = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
    missed, first = [], cursor()
    places = [(left, top), (left + width - 1, top + height - 1), *((left + random.randrange(width), top + random.randrange(height)) for _ in range(400))]
    waits = []
    for x, y in places:
        t.sender.send(send.moved(x, y))
        began = time.perf_counter()
        while (at := cursor()) != (x, y) and time.perf_counter() - began < 0.05:
            pass
        waits.append(time.perf_counter() - began)
        if at != (x, y):
            missed.append(((x, y), at))
    formulas = {"n*w>>16": lambda n: n * width >> 16, "round(n*(w-1)/65535)": lambda n: (2 * n * (width - 1) + 65535) // 131070, "n*w//65535": lambda n: min(width - 1, n * width // 65535)}
    first_, *others = formulas.values()
    telling = [n for f in others for n in [n for n in random.sample(range(65536), 65536) if first_(n) != f(n)][:80]]
    votes = dict.fromkeys(formulas, 0)
    for n in telling:
        t.sender.send(send.mouse(0xC001, 0, n, send.middle(height // 2, height)))
        time.sleep(0.004)
        for name, f in formulas.items():
            votes[name] += (cursor() or (0, 0))[0] - left == f(n)
    if first:
        t.sender.send(send.moved(*first))
    return {"places": len(places), "missed": missed[:10], "misses": len(missed), "slowest ms": round(max(waits) * 1000, 2), "formula votes": votes, "of": len(telling)}


class Dump(Watcher):
    """Writes down what raw input says, instead of judging it."""

    def _open(self) -> None:
        self.seen: list[dict] = []
        self.armed = True
        super()._open()

    def _mouse(self, m: api.RAWMOUSE, injected: bool) -> None:
        self.seen.append({"at": time.perf_counter_ns(), "mouse": m.usFlags, "x": m.lLastX, "y": m.lLastY, "buttons": m.usButtonFlags, "data": m.usButtonData, "extra": hex(m.ulExtraInformation),
                          "no device": injected})

    def _key(self, k: api.RAWKEYBOARD, injected: bool) -> None:
        self.seen.append({"at": time.perf_counter_ns(), "vk": hex(k.VKey), "scan": hex(k.MakeCode), "flags": k.Flags, "extra": hex(k.ExtraInformation), "no device": injected})


OTHER = """import sys, time, ctypes as C
from win import send, api, strokes
send.MARK = 0
s = send.Sender()
time.sleep(0.5)
for what in sys.argv[1:]:
    before = time.perf_counter_ns()
    {"move": lambda: s.send(send.mouse(1, 0, 40, 0)), "button": lambda: s.send(send.mouse(0x20), send.mouse(0x40)), "wheel": lambda: s.send(send.mouse(0x800, 120)),
     "key": lambda: s.send(send.key(strokes.NAMED["F24"], True), send.key(strokes.NAMED["F24"], False)), "packet": lambda: s.send(*send.character("x")),
     "combo": lambda: s.send(*(send.key(strokes.NAMED[n], p) for p in (True, False) for n in ("Control_L", "Alt_L", "Shift_L", "F11")))}[what]()
    print(what, before, api.last_input(), flush=True)
    time.sleep(0.4)
"""


def somebody_else(*what: str) -> list[tuple[str, int, int]]:
    """Another process, without our mark: that is how a remote desktop comes in."""
    out = subprocess.run([sys.executable, "-c", OTHER, *what], capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise RuntimeError(out.stderr[-1500:])
    return [(a, int(b), int(c)) for a, b, c in (line.split() for line in out.stdout.splitlines())]


def marks(t: Tools) -> Any:
    """Is our mark on every kind of event in raw input? Do characters without a key show up there, or on the clock?"""
    t.blind()
    d = Dump(t.sender, t.stop, Own(), 1.0, lambda *a, **k: None, lambda w: None)
    d.start()
    d.ready.wait(5)
    result: dict[str, Any] = {}
    here = cursor() or (100, 100)
    ours = {"move": [send.moved(here[0] + 5, here[1])], "middle button": [send.mouse(0x20), send.mouse(0x40)], "wheel": [send.mouse(0x800, 120)], "horizontal": [send.mouse(0x1000, 120)],
            "key": [send.key(send.Stroke(0x87, 0x76), True), send.key(send.Stroke(0x87, 0x76), False)], "left ctrl": [send.key(send.Stroke(0xA2, 0x1D), p) for p in (True, False)],
            "altgr": [send.key(send.Stroke(0xA5, 0xE038), p) for p in (True, False)], "character": send.character("ก"), "nothing": [send.mouse(0)]}
    for name, events in ours.items():
        d.seen.clear()
        before, tick = time.perf_counter_ns(), last_input()
        t.sender.send(*events)
        time.sleep(0.15)
        result[name] = {"seen": [{**s, "at": f"{(s['at'] - before) / 1e6:.2f} ms"} for s in d.seen], "the clock moved": last_input() != tick}
    d.seen.clear()
    other = somebody_else("move", "button", "wheel", "key", "packet")
    result["somebody else"] = {"sent": [a for a, *_ in other], "seen": [{k: v for k, v in s.items() if k != "at"} for s in d.seen], "clock after each": [c for *_, c in other]}
    d.end()
    d.join(5)
    t.watch()
    return result


def comes_back(t: Tools) -> Any:
    """How long until our own press is back at the watcher, also while Python has other work to do? Does the mouse that goes nowhere
    show up?"""
    here, out = cursor() or (200, 200), {}
    f24 = send.Stroke(0x87, 0x76)
    kinds: dict[str, Callable[[], Any]] = {"key": lambda: t.sender.send(send.key(f24, True), send.key(f24, False)), "wheel": lambda: t.sender.send(send.mouse(0x800, 120), send.mouse(0x800, -120)),
                                           "a pixel aside and back": t.sender.probe, "to where it is": lambda: t.sender.send(send.moved(*here))}
    busy = threading.Event()
    sys.setswitchinterval(0.001)                                    # as the driver does it
    for load in (0, 3):
        busy.set()
        for _ in range(load):
            threading.Thread(target=lambda: [sum(range(500)) for _ in iter(busy.is_set, False)], daemon=True).start()
        for name, act in kinds.items():
            t.new()
            took = []
            for _ in range(40):
                began = time.perf_counter()
                try:
                    act()
                    t.sender.seen()
                except Refused as e:
                    took.append(e.code)
                    break
                took.append((time.perf_counter() - began) * 1000)
                time.sleep(0.005)
            out[f"{name}{', three threads compute' if load else ''}"] = took[-1] if isinstance(took[-1], str) else f"{sorted(took)[20]:.2f} ms, at worst {max(took):.2f}"
        busy.clear()
    t.watcher.arm(False).result(2)
    try:
        t.sender.probe()
        out["when nobody watches"] = "NOT NOTICED"
    except Refused as e:
        out["when nobody watches"] = e.code
    return out


def takeover(t: Tools) -> Any:
    """How long from the other process' event until our hands are stopped? A character without a key ("packet") can only be noticed
    with the clock. May we rely on it, or does it take our own work for somebody else's?"""
    out: dict[str, Any] = {}
    for clock in (False, True):
        t.blind()
        t.watch(clock)
        for what in ("move", "button", "wheel", "key", "packet"):
            t.new()
            t.told.clear()
            (_, sent, _), = somebody_else(what)
            time.sleep(0.3)
            hit = next(((at - sent) / 1e6 for at, event, _ in t.told if event == "takeover"), None)
            out[f"{what}{', with the clock' if clock else ''}"] = f"{hit:.2f} ms" if hit is not None else "not noticed"
        g, wrong = t.new(), 0
        for _ in range(40):
            try:
                t.mouse.go(300 + random.randrange(200), 300, "fast", g)
                t.keyboard.press(keys.Combo((), "F24"), g)
                t.sender.nudge()
                t.stop.wait(random.uniform(0, 0.25), g)
            except Refused:
                wrong, g = wrong + 1, t.new()
        out[f"false alarms in 40 pieces of our own work{', with the clock' if clock else ''}"] = wrong
    t.blind()
    t.watch()
    return out


def waits(t: Tools) -> Any:
    bell, out = threading.Condition(), {}
    for exact in (False, True):
        t.exact.set(exact)
        for wish in (0.002, 0.012, 0.022):
            took = []
            for _ in range(30):
                began = time.perf_counter()
                with bell:
                    bell.wait(wish)
                took.append(time.perf_counter() - began)
            out[f"{'exact' if exact else 'as it is'} {wish * 1000:g} ms"] = f"{sorted(took)[15] * 1000:.1f} ms, at worst {max(took) * 1000:.1f}"
    t.exact.set(False)
    return out


def hotkeys(t: Tools) -> Any:
    """Which combinations has somebody taken already?"""
    names = {**{chr(c): c for c in (*range(0x41, 0x5B), *range(0x30, 0x3A))}, **{f"F{n}": 0x6F + n for n in range(1, 25)}, "Space": 0x20, "Enter": 0x0D, "Tab": 9, "Esc": 0x1B, "Ins": 0x2D,
             "Home": 0x24, "End": 0x23, "Pause": 0x13, "PrtSc": 0x2C, "Up": 0x26, "`": 0xC0, "-": 0xBD, "=": 0xBB, ",": 0xBC, ".": 0xBE, "/": 0xBF, ";": 0xBA, "'": 0xDE, "[": 0xDB, "]": 0xDD, "\\": 0xDC}
    out: dict[str, Any] = {}
    for mods in range(1, 16):
        label = "+".join(n for bit, n in ((8, "Win"), (2, "Ctrl"), (1, "Alt"), (4, "Shift")) if mods & bit)
        taken, odd = [], {}
        for name, vk in names.items():
            if user32.RegisterHotKey(None, 77, mods | api.MOD_NOREPEAT, vk):
                user32.UnregisterHotKey(None, 77)
            elif error() == api.ERROR_HOTKEY_ALREADY_REGISTERED:
                taken.append(name)
            else:
                odd[name] = error()
        out[label] = {"taken": " ".join(taken), **({"other errors": odd} if odd else {})}
    return out


def typing(t: Tools) -> Any:
    """What arrives of a text in real programs, at each speed and in one single call."""
    folder, out = Path(tempfile.mkdtemp()), {}
    (folder / "page.html").write_text(PAGE, "utf-8")
    (folder / "Target.java").write_text(SWING, "utf-8")
    address = (folder / "page.html").as_uri()

    def crc(s: str) -> str:
        return f"R {len(s)} {binascii.crc32(s.encode())}"

    def editor(w: int) -> Callable[[str], str]:
        box = next((c for c in children(w) if kind(c) in ("Edit", "RichEditD2DPT")), 0)
        return lambda sent: "" if text_of(box) == sent else repr(text_of(box)[:300])

    def page(w: int) -> Callable[[str], str]:
        return lambda sent: "" if title(w).startswith(crc(sent)) else f"{title(w)[:60]} instead of {crc(sent)}"

    def file(path: Path) -> Callable[[int], Callable[[str], str]]:
        return lambda w: lambda sent: "" if path.exists() and path.read_text("utf-8", "replace").strip() == sent.strip() else repr(path.read_text("utf-8", "replace")[:300] if path.exists() else "nothing")

    x86, x64 = os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")
    programs: dict[str, tuple[list[str], Callable, Callable, dict]] = {
        "notepad": (["notepad.exe"], lambda w: "notepad" in kind(w).lower(), editor, {}),
        "edge": ([x86 + r"\Microsoft\Edge\Application\msedge.exe", "--no-first-run", f"--user-data-dir={folder / 'edge'}", "--new-window", address], lambda w: title(w).startswith("R"), page, {}),
        "chrome": ([x64 + r"\Google\Chrome\Application\chrome.exe", "--no-first-run", f"--user-data-dir={folder / 'chrome'}", "--new-window", address], lambda w: title(w).startswith("R"), page, {}),
        "firefox": ([x64 + r"\Mozilla Firefox\firefox.exe", "-no-remote", "-profile", str(folder), address], lambda w: title(w).startswith("R"), page, {}),
        "console": ([sys.executable, "-X", "utf8", "-c", CONSOLE, str(folder / "console.txt")], lambda w: "Console" in kind(w) or "CASCADIA" in kind(w), file(folder / "console.txt"),
                    {"creationflags": 0x10}),
        "tk": ([sys.executable, "-c", WINDOW, "R tk", "900x600+50+50", str(folder / "tk.txt")], lambda w: title(w) == "R tk", file(folder / "tk.txt"), {}),
        "swing": (["java", str(folder / "Target.java"), str(folder / "swing.txt")], lambda w: title(w) == "R swing", file(folder / "swing.txt"), {}),
    }
    for name, (command, right, reader, how) in programs.items():
        try:
            w = start(command, right, **how)
        except Exception as e:
            out[name] = f"did not start: {e}"
            continue
        try:
            read, result = reader(w), {"class": kind(w)}
            if not forward.activate(w, t.sender, 2.0):
                raise RuntimeError(f"it does not come forward; {title(front())!r} is there")
            for speed in ("normal", "fast", "in one call"):
                sent = (TEXT * 6).strip() if name != "console" else TEXT.strip()          # the line editor of a console takes a line of limited length
                began, g = time.perf_counter(), t.new()
                if speed == "in one call":
                    t.sender.send(*(e for ch in sent for e in send.character(ch)))
                else:
                    t.keyboard.type(sent, speed, g, w, lambda: None)
                seconds = time.perf_counter() - began
                if name == "console":
                    t.keyboard.press(keys.parse("enter")[0], g)
                time.sleep(2.0)
                wrong = read(sent)
                result[speed] = f"{len(sent)} characters in {seconds:.2f} s: " + ("all there" if not wrong else f"DIFFERENT {wrong}")
                if name == "console":
                    (folder / "console.txt").exists() and open(folder / "console.txt", "w").close()
                else:
                    t.keyboard.press(keys.parse("ctrl+a")[0], g)
                    t.keyboard.press(keys.parse("delete")[0], g)
                    time.sleep(0.5)
            out[name] = result
        except Exception as e:
            out[name] = f"failed: {e!r}"
        finally:
            end(w)
    return out


def foreground(t: Tools) -> Any:
    """How often does a window come forward: just asked, after our empty event, and with a menu open?"""
    a, b = own("one", "600x400+50+50"), own("two", "600x400+300+200")
    out: dict[str, Any] = {}
    try:
        def tries(bring: Callable[[int], Any], n: int = 20) -> str:
            good, slowest = 0, 0.0
            for i in range(n):
                w = (a, b)[i % 2]
                time.sleep(0.05)
                somebody_clicked()
                began = time.perf_counter()
                bring(w)
                while front() != w and time.perf_counter() - began < 0.5:
                    time.sleep(0.002)
                good += front() == w
                slowest = max(slowest, time.perf_counter() - began)
            return f"{good} of {n}, slowest {slowest * 1000:.0f} ms"

        def somebody_clicked() -> None:
            """The person uses the program in front: from then on Windows guards it."""
            subprocess.run([sys.executable, "-c", OTHER.replace("time.sleep(0.5)", "").replace("time.sleep(0.4)", ""), "key"], capture_output=True)

        out["only asked"] = tries(user32.SetForegroundWindow, 6)
        out["after our empty event"] = tries(lambda w: (t.sender.nudge(), user32.SetForegroundWindow(w)))
        out["activate()"] = tries(lambda w: forward.activate(w, t.sender))
        forward.activate(a, t.sender)
        t.keyboard.press(keys.parse("alt+f")[0], t.new())
        time.sleep(0.5)
        out["menu open"] = {"noticed": forward._menu_open(), "came": forward.activate(b, t.sender)}
    finally:
        end(a, b)
    return out


def desktop(t: Tools) -> Any:
    """What a UAC prompt looks like from here, played with a second desktop of our own: another one has the screen for a second."""
    t.told.clear()
    old = more.OpenInputDesktop(0, False, 0x0100)                    # DESKTOP_SWITCHDESKTOP: the way back must be sure before we go
    other = more.CreateDesktopW("TandemTest", None, None, 0, 0x10000000, None) if old else None
    if not other:
        return f"no second desktop (error {error()})"
    out: dict[str, Any] = {}
    try:
        out["switched"] = more.SwitchDesktop(other)
        time.sleep(0.5)
        out["we have the input"] = reach.on_input_desktop()
        out["the cursor is told"] = cursor()
        try:
            t.sender.send(send.moved(10, 10))
            out["SendInput"] = "taken"
        except Refused as e:
            out["SendInput"] = f"{e.code}: {e}"
    finally:
        out["and back"] = more.SwitchDesktop(old)
        time.sleep(0.5)
        more.CloseDesktop(other)
    out["we have the input again"], out["told"] = reach.on_input_desktop(), [w for _, e, w in t.told if e == "changed"]
    return out


def rights(t: Tools) -> Any:
    """What a window that runs as administrator does to us. Needs a prompt with high rights (as on GitHub): starts itself again with
    ordinary ones."""
    if reach.Reach().ours < 0x3000:
        return "needs to be started as administrator"
    w, folder = own("high rights"), Path(tempfile.mkdtemp())
    answer, script, said = folder / "answer.json", folder / "low.cmd", []
    script.write_text(f'@echo off\nset PYTHONUTF8=1\nset PYTHONPATH={os.pathsep.join(p for p in sys.path if p)}\n"{sys.executable}" "{Path(__file__).resolve()}" "{answer}" low {w}\n', "utf-8")
    try:
        for machine in ([], ["/machine:amd64" if platform.machine() == "AMD64" else "/machine:arm64"]):          # Windows 11 may want to be told
            forward.activate(w, t.sender)
            done = subprocess.run(["runas", "/trustlevel:0x20000", *machine, str(script)], capture_output=True, text=True, errors="replace", timeout=30)
            said.append((done.stdout + done.stderr).strip()[-300:])
            until = time.monotonic() + 30
            while not answer.exists() and time.monotonic() < until:
                somebody_else("combo", "move", "button", "key")         # from a process with high rights, as the person's own keys would come
            if answer.exists():
                time.sleep(0.5)
                return json.loads(answer.read_text("utf-8"))
        return {"could not start with ordinary rights": said}
    finally:
        end(w)


def low(t: Tools, high: int) -> Any:
    """The part of `rights` that runs with ordinary rights, while the window `high` has more and is in front."""
    r, before = reach.Reach(), cursor()
    out: dict[str, Any] = {"our level": hex(r.ours), "its level as we see it": hex(reach.level_of(pid_of(high))), "in front": front() == high, "beyond our reach": r.beyond(high)}
    wrong = t.watcher.set_hotkey("ctrl+alt+shift+f11")
    t.new()
    t.told.clear()
    tick, until = last_input(), time.monotonic() + 8
    while time.monotonic() < until and front() == high:
        time.sleep(0.1)
    out["while somebody uses it"] = {"we are told": [(e, p) for _, e, p in t.told], "the clock moved": last_input() != tick, "still in front": front() == high}
    for name, events in {"move": [send.moved(before[0] + 60 if before else 60, 60)], "key": [send.key(send.Stroke(0x87, 0x76), True), send.key(send.Stroke(0x87, 0x76), False)]}.items():
        tick = last_input()
        try:
            t.sender.send(*events)
            out[name] = {"SendInput": "taken", "the clock moved": last_input() != tick, "cursor": [before, cursor()]}
            t.sender.seen()
            out[name]["it came back"] = True
        except Refused as e:
            out.setdefault(name, {})["refused"] = f"{e.code}: {e}"
    out["our shortcut could be registered"] = wrong or "yes"
    out["another window can be brought forward"] = [bool(user32.SetForegroundWindow(w)) and (time.sleep(0.3) or front() == w) for w in all_windows() if pid_of(w) != pid_of(high)][:3]
    out["GetLastInputInfo"], out["GetAsyncKeyState(ctrl)"] = last_input(), user32.GetAsyncKeyState(0x11)
    return out


def paste(t: Tools) -> Any:
    """The clipboard: does the text arrive, does the old content come back, does it stay out of the history?"""
    w = start(["notepad.exe"], lambda w: "notepad" in kind(w).lower())
    try:
        forward.activate(w, t.sender)
        window = t.watcher.window
        clipboard._put(window, [(api.CF_UNICODETEXT, "เดิม\0".encode("utf-16-le"))])
        began = time.perf_counter()
        with clipboard.lent(TEXT + "\nสอง", window):
            t.keyboard.press(keys.parse("ctrl+v")[0], t.new())
        took = time.perf_counter() - began
        box = next((c for c in children(w) if kind(c) in ("Edit", "RichEditD2DPT")), 0)
        return {"arrived": text_of(box) == TEXT + "\nสอง", "seconds": round(took, 2), "given back": dict(clipboard._save(window)).get(13, b"").decode("utf-16-le")}
    finally:
        end(w)


def awake(t: Tools) -> Any:
    a = forward.Awake()
    a.set(True)
    shown = subprocess.run(["powercfg", "/requests"], capture_output=True, text=True).stdout
    a.set(False)
    return {"listed": "Tandem is working for you" in shown, "powercfg": shown[:1500]}


LISTEN = 20                         # seconds


def listen(t: Tools) -> Any:
    """Only when asked for. Which signs does the input of a person carry that comes by touchpad, touch screen, pen or a remote desktop?
    Which keys they press is not written down."""
    t.blind()
    d = Dump(t.sender, t.stop, Own(), 1.0, lambda *a, **k: None, lambda w: None)
    d.start()
    d.ready.wait(5)
    print(f"Use it now, for {LISTEN} seconds: move, click, turn the wheel, type.", flush=True)
    alone, tick, seen, until = 0, last_input(), 0, time.monotonic() + LISTEN
    while time.monotonic() < until:
        time.sleep(0.05)
        now, n = last_input(), len(d.seen)
        alone += now != tick and n == seen                  # touch in a browser, perhaps, or text that has no keys
        tick, seen = now, n
    kinds: dict[str, int] = {}
    for s in d.seen:
        what = "key" if "vk" in s else "button" if s["buttons"] & 0x3FF else "wheel" if s["buttons"] else "move, told as a place" if s["mouse"] & 1 else "move, told as a way"
        sign = f"{what} | {'no device' if s['no device'] else 'a device'} | extra {s['extra']}"
        kinds[sign] = kinds.get(sign, 0) + 1
    d.end()
    d.join(5)
    t.watch()
    return {"seen": kinds, "times that only the clock moved": alone, "remote session": user32.GetSystemMetrics(0x1000)}


def lock(t: Tools) -> Any:
    """Last of all, and only when asked for: nobody can unlock it on GitHub's machines."""
    state, out = reach.Lock(), {}
    t.told.clear()
    out["asked"] = more.LockWorkStation()
    for _ in range(3):
        time.sleep(2)
        state.ask_again()
        try:
            t.sender.send(send.moved(20, 20))
            took = "taken"
        except Refused as e:
            took = str(e)
        out[f"after {2 * (_ + 1)} s"] = {"state": state.state(), "input desktop": reach.on_input_desktop(), "SendInput": took, "cursor": cursor(), "front": [title(front()), kind(front())]}
    out["told"] = [w for _, e, w in t.told if e == "changed"]
    return out


ALL = {f.__name__: f for f in (basics, waits, rounding, marks, comes_back, takeover, hotkeys, foreground, typing, paste, desktop, awake, rights)}


def main() -> None:
    out, wanted = Path(sys.argv[1]), sys.argv[2:]
    tools, results = Tools(), {}
    if wanted[:1] == ["low"]:
        out.write_text(json.dumps(low(tools, int(wanted[1])), ensure_ascii=False, indent=1), "utf-8")
        tools.blind()
        return
    for name in wanted or ALL:
        began = time.perf_counter()
        try:
            results[name] = {**ALL, "lock": lock, "listen": listen}[name](tools)
        except BaseException:
            results[name] = {"failed": traceback.format_exc()[-2500:]}
        print(f"\n===== {name} ({time.perf_counter() - began:.1f} s)\n{json.dumps(results[name], ensure_ascii=False, indent=1, default=str)}", flush=True)
        out.write_text(json.dumps(results, ensure_ascii=False, indent=1, default=str), "utf-8")       # after each one: the next may end us
    tools.blind()


if __name__ == "__main__":
    main()
