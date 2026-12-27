"""The whole driver process on a real desktop, as the core uses it: hello, look, act, and the person in between."""
from __future__ import annotations

import ctypes as C
import http.server
import os
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from khubin.wire import WireError

from .core import Driver
from .desk import Helper, Report, lone_pid, run, until

THAI = "The quick brown fox. สวัสดีครับ วันนี้อากาศดีมาก ก็เลยอยากไปกินน้ำแข็งไสที่ร้านเดิม — 25 °C, 100 % 😀👍🏽 aaaabbbb 1122 (( \"quotes\" 'and' `ticks`"
LONG = THAI + "\nบรรทัดที่สอง: second line\n" + "ทดสอบ abc 123 " * 12


@contextmanager
def driver(r: Report, name: str = "") -> Iterator[Driver]:
    d = Driver(r.folder / f"{r.name}{name}.log")
    try:
        yield d
    finally:
        r.note("the driver has left with", d.end())


@contextmanager
def helper(module: str, *args: str) -> Iterator[Helper]:
    h = Helper(f"tests.real.win.{module}", *args)
    try:
        h.wait(lambda m: True, 20)
        yield h
    finally:
        h.end()


def refused(do: Callable[[], Any]) -> str:
    try:
        do()
        return ""
    except WireError as e:
        return e.code


def in_front(d: Driver, window: int) -> bool:
    """Its window has the keyboard. The runner may have started it from behind, and on a fresh machine Start or the search may be open."""
    from khubin.driver.win import forward, system, windows
    for _ in range(5):
        if until(lambda: windows.active() == window, 0.5):
            return True
        system.leave_overview()
        time.sleep(0.3)
        forward.activate(window)
    print(f"      in front is {windows.class_of(windows.front())} {windows.title_of(windows.front())!r}", flush=True)
    return False


def _near(a: tuple[int, int], b: tuple[int, int]) -> bool:
    """A pixel of a picture has its middle between two of the screen."""
    return max(abs(a[0] - b[0]), abs(a[1] - b[1])) <= 1


def middle(place: list[int]) -> tuple[int, int]:
    return place[0] + place[2] // 2, place[1] + place[3] // 2


# ------------------------------------------------------------------ hello and look


def hello(r: Report) -> None:
    begun = time.monotonic()
    with driver(r) as d:
        h = d.call("hello")
        r("hello", h["screen"][0] > 100, {**h, "seconds": round(time.monotonic() - begun, 2)})
        r("allowed", d.call("allowed") == {"screen": True, "control": True})
        w = d.call("where")
        r("where", [w["w"], w["h"]] == h["screen"] and w["id"] == 0, w)
        d.new()
        for i in range(6):
            p = d.look(elements=i == 5)
            r.note("look", {**p.r["ms"], "size": p.r["size"], "bytes": len(p.data)})
        (r.folder / "look.jpg").write_bytes(p.data)
        r("a picture of the desktop", p.pixels.std() > 5, {"active": p.r["active"], "windows": p.r["windows"], "elements": len(p.r["elements"])})
        r("shortcut", d.call("hotkey", open="super+shift+j") == {})
        with helper("person") as person:
            person.ask(do="keys", keys=["Super_L", "Shift_L", "J"])
            r("the shortcut opens", d.heard("hotkey") == {"name": "open"})
        r("a shortcut that is taken", refused(lambda: d.call("hotkey", open="super+l")) == "taken")
        d.call("hotkey", open="ctrl+alt+j")
        r("our own shortcut is not pressed by us", refused(lambda: d.act("key", text="ctrl+alt+j")) == "own_window")


def ours(r: Report) -> None:
    """The AI does not see our bar, but what it has drawn; the phone sees both; clicks go through both."""
    with driver(r) as d, helper("window", "Below the bar", "700x420+300+0") as w, helper("ui") as ui:
        d.call("hello")
        d.shows(ui)
        d.new()
        in_front(d, w.said[0]["window"])
        ui.ask(drawings=True)
        time.sleep(1)
        took = []
        for i in range(8):
            begun = time.monotonic()
            p = d.look()
            took.append(round((time.monotonic() - begun) * 1000))
            if i in (0, 7):
                (r.folder / f"ours{i}.jpg").write_bytes(p.data)
                r(f"look {i}: no bar, the ring is there", (c := p.both())["bar"] < 0.0005 and c["ring"] > 0.005, c)
        r.note("a look with both on the screen, ms", took)
        z = d.answer(d.begin("zoom", frame=p.r["frame"], rect=[300, 0, 420, 550]))
        from .core import Picture
        small = Picture({**p.r, **z[0]}, z[1])
        r("zoom: nothing of ours", max(small.both().values()) < 0.0005, small.both())
        d.call("stream", on=True, fps=10, max=[1920, 1080], q=80)
        r("the phone gets a picture", until(lambda: d.frames, 5))
        time.sleep(0.5)
        if d.frames:
            (r.folder / "phone.jpg").write_bytes(d.frames[0])
            seen = Picture(p.r, d.frames[0])
            r("the phone sees bar and drawings", min(seen.both().values()) > 0.005, seen.both())
        d.call("stream", on=False)
        # a button that lies below the bar
        r("windows: ours are not told", all("Test." not in x["title"] for x in p.r["windows"]), [x["title"] for x in p.r["windows"]])
        x, y = p.at(420, 40)
        for i in range(5):
            r(f"a click through the bar ({i})", not refused(lambda: d.act("click", d.look().r["frame"], x=x, y=y)))
        r("the bar was not pressed", not [m for m in ui.said if "clicked" in m], [m for m in ui.said if "clicked" in m])
        r("the bar takes the mouse again", until(lambda: _top(420, 40) == ui.said[0]["bar"], 2))
        a = middle(w.said[0]["parts"]["area"])
        d.act("double", d.look().r["frame"], **dict(zip("xy", p.at(*a))))
        r("a double click below the drawings", until(lambda: [m for m in w.said if "Double" in m.get("event", "")]))


def _top(x: int, y: int) -> int:
    from khubin.driver.win import windows
    return windows.top_at(x, y)


# ------------------------------------------------------------------ act


def mouse(r: Report) -> None:
    with driver(r) as d, helper("window", "Target", "640x360+120+140") as w:
        d.call("hello")
        d.new()
        parts = w.said[0]["parts"]
        r("in front", in_front(d, w.said[0]["window"]))
        d.settle("open", True)
        for name in ("Save", "Send", "Delete") * 3:
            p = d.look()
            begun = time.monotonic()
            d.act("click", p.r["frame"], **dict(zip("xy", p.at(*middle(parts[name])))))
            took = round((time.monotonic() - begun) * 1000)
            s = d.settle("click")
            r(f"click on {name}", until(lambda: [m for m in w.said if m.get("pressed") == name]), {"ms": took, "settle": s})
            w.said.clear()
        p = d.look()
        area = dict(zip("xy", p.at(*middle(parts["area"]))))
        d.act("aim", p.r["frame"], **area)
        d.act("click", p.r["frame"], aimed=True, **area)
        r("aimed and clicked", until(lambda: [m for m in w.said if m.get("event") == "<ButtonPress>" and m["button"] == 1]))
        for verb, button in (("double", 1), ("right", 3), ("middle", 2)):
            time.sleep(0.7)
            w.said.clear()
            d.act(verb, d.look().r["frame"], **area)
            event = "<Double-Button-1>" if verb == "double" else "<ButtonPress>"
            r(verb, until(lambda: [m for m in w.said if m.get("event") == event and m["button"] == button]), w.said[-3:])
        exact = [m for m in w.said if m.get("event") == "<ButtonPress>"][-1]
        r("the click hits its place", _near((exact["x"], exact["y"]), middle(parts["area"])), exact)
        w.said.clear()
        p, a = d.look(), parts["area"]
        x, y = p.at(a[0] + 20, a[1] + 20)
        x2, y2 = p.at(a[0] + 200, a[1] + 180)
        d.act("drag", p.r["frame"], x=x, y=y, x2=x2, y2=y2)
        up = until(lambda: [m for m in w.said if m.get("event") == "<ButtonRelease>" and m["button"] == 1])
        r("drag", up and _near((up[0]["x"], up[0]["y"]), (a[0] + 200, a[1] + 180)) and len([m for m in w.said if "Motion" in m.get("event", "")]) > 5, up)
        turned = _wheel()
        for direction, name, sign in (("down", "wheel", -1), ("up", "wheel", 1)) * 3:
            time.sleep(0.3)
            w.said.clear()
            d.act("scroll", d.look().r["frame"], direction=direction, n=3, **area)
            came = until(lambda: sum(m.get(name, 0) for m in w.said) == sign * 360, 1)
            r(f"scroll {direction}", came or sum(turned) == sign * 360, {"the program": [m for m in w.said if name in m], "Windows": turned[:]})
            turned.clear()
        d.act("key", text="ctrl+shift+a")
        r("a combination", until(lambda: [m for m in w.said if m.get("key") == "A" and m["state"] & 5 == 5]), w.said[-3:])
        w.said.clear()
        d.act("click", d.look().r["frame"], mods=["ctrl"], **area)
        p = d.look()
        w.ask(swap=True)
        time.sleep(0.5)
        code = refused(lambda: d.act("click", p.r["frame"], **dict(zip("xy", p.at(*middle(parts["Save"]))))))
        r("another button stands there now: stale", code == "stale" and not [m for m in w.said if "pressed" in m], code)
        r("outside of the picture", refused(lambda: d.act("click", p.r["frame"], x=5000, y=20)) == "off_screen")
        r("nobody took over", not [e for e in d.events if e[1] in ("takeover", "person")], d.events[-3:])


def _wheel() -> list[int]:
    """What Windows itself hands out of the wheel, before any program has added it up."""
    from khubin.driver.win.api import FUNC, HANDLE, MSG, PTR, user32
    seen: list[int] = []

    def hear() -> None:
        u, kind = C.WinDLL("user32"), FUNC(C.c_ssize_t, C.c_int, C.c_size_t, C.c_ssize_t)
        u.SetWindowsHookExW.argtypes, u.SetWindowsHookExW.restype = [C.c_int, kind, HANDLE, C.c_uint32], HANDLE
        u.CallNextHookEx.argtypes, u.CallNextHookEx.restype = [HANDLE, C.c_int, C.c_size_t, C.c_ssize_t], C.c_ssize_t

        @kind
        def each(code: int, what: int, at: int) -> int:
            if code >= 0 and what == 0x20A:
                seen.append(C.c_int16(C.c_uint32.from_address(at + 8).value >> 16).value)
            return u.CallNextHookEx(None, code, what, at)
        u.SetWindowsHookExW(14, each, None, 0)
        while user32.GetMessageW(C.byref(MSG()), PTR(), 0, 0) > 0:
            pass
    threading.Thread(target=hear, daemon=True).start()
    time.sleep(0.3)
    return seen


def person(r: Report) -> None:
    """Somebody else's hand stops the AI, whatever it does; our own never does."""
    with driver(r) as d, helper("window", "Text", "640x360+120+140", "text") as w, helper("person") as p:
        d.call("hello")
        in_front(d, w.said[0]["window"])
        for what in ("move", "button", "wheel", "key", "escape"):
            in_front(d, w.said[0]["window"])            # on a fresh machine something else may come up at any time
            d.new()
            time.sleep(0.4)
            n = d.begin("act", gen=d.gen, frame=None, speed="slow", a={"verb": "type", "text": "x" * 400, "n": 1, "mods": []})
            time.sleep(0.6)
            before = time.monotonic()
            p.said.clear()
            p.ask(do=what)
            sent = p.wait(lambda m: m.get("did") == what)["at"]
            try:
                d.answer(n, 5)
                code = ""
            except WireError as e:
                code = e.code
            d.heard("takeover", 2, before)
            told = next((at for at, e, _ in d.events if e == "takeover" and at > before), None)
            r(f"{what} stops the typing", code == "person" and told, {"code": code, "ms until the core knows": told and round((told - sent) * 1000, 1)})
            d.rest()
            time.sleep(0.3)
        d.new()
        time.sleep(0.4)
        since = time.monotonic()
        p.ask(do="tremble")
        time.sleep(0.4)
        r("a tremor is no takeover", not d.heard("takeover", 0.5, since))
        d.rest()
        p.ask(do="escape")
        p.ask(do="escape")
        r("Esc Esc", d.heard("esc2", 2, since) is not None)
        d.cast("watch", clicks=True, changes=False)
        d.look()
        time.sleep(0.3)
        p.ask(do="click", at=[300, 300])
        r("their click", d.heard("person_click", 2), d.heard("person_click", 0))
        before = d.call("focused").get("typed")
        p.ask(do="key")
        r("their keys are counted", until(lambda: d.call("focused").get("typed") != before, 2), {"before": before})


def late(r: Report) -> None:
    """The Enter that has sent the request, heard only after the request has begun: what counts is the time that Windows writes on it."""
    from khubin.driver.own import Own
    from khubin.driver.person import Person
    from khubin.driver.stop import Stop
    from khubin.driver.win import watch as W
    from khubin.driver.win.screen import Screen
    told, heard, own, stop, happened = [], [], Own(), Stop(), W.happened
    p = Person(Screen(), stop, own, 1.0, lambda what, **about: told.append(what))
    w = W.Watch(p, own, lambda: None)
    w.start()
    W.happened = lambda stamp: heard.append(happened(stamp)) or heard[-1]
    generation = 0
    with helper("person") as hand:
        for name, before, busy in (("pressed before the beginning", True, 0.3), ("pressed after it", False, 0.3), ("nobody is late", False, 0.0)):
            stopped, early = 0, []
            for _ in range(12):
                generation += 1
                p.arm(False)
                stop.newer(generation)
                until(lambda: w.sees(), 3)
                time.sleep(0.05)
                told.clear(), heard.clear(), hand.said.clear()
                if not before:
                    p.arm(True)
                    time.sleep(0.05)
                w._inside(lambda: time.sleep(busy))
                time.sleep(0.02)
                hand.ask(do="key")
                at = hand.wait(lambda m: m.get("did") == "key")["at"]
                if before:
                    time.sleep(0.004)
                    p.arm(True)
                until(lambda: len(heard) > 1, 2)
                time.sleep(0.05)
                stopped += "takeover" in told
                early.append(round(1000 * (at - heard[0])))
            r(name, stopped == (0 if before else 12), {"stopped": f"{stopped} of 12", "so many ms too early was the time on it": sorted(early)})
    w.end()


# ------------------------------------------------------------------ text


def _box(window: int) -> Callable[[], str]:
    """What stands in the text box of Windows that has the keyboard there."""
    from khubin.driver.win import windows
    from khubin.driver.win.api import ULONG_PTR, user32
    def read() -> str:
        box = windows.focus() or window
        text, got = C.create_unicode_buffer(100_000), ULONG_PTR()
        user32.SendMessageTimeoutW(box, 0x0D, 100_000, C.addressof(text), 2, 3000, C.byref(got))
        return text.value.replace("\r\n", "\n").replace("\r", "\n")
    return read


def _wrong(got: str, sent: str) -> str:
    n = next((i for i, (a, b) in enumerate(zip(got, sent)) if a != b), min(len(got), len(sent)))
    return "" if got == sent else f"{len(got)} of {len(sent)}, right up to {n}: {got[n:n + 30]!r} instead of {sent[n:n + 30]!r}"


def _types(r: Report, d: Driver, name: str, read: Callable[[], str], rounds: int = 2, text: str = LONG, clear: str = "ctrl+a") -> None:
    for speed in ("normal", "fast") * rounds:
        d.act("key", text=clear)
        d.act("key", text="delete")
        until(lambda: read().strip() == "", 3)
        begun, code = time.monotonic(), ""
        try:
            d.act("type", text=text, speed=speed)
        except WireError as e:
            code = f"{e.code}: {e}"
        took = time.monotonic() - begun
        got = until(lambda: read() if read() == text else "", 4) or read()
        r(f"{name}, {speed}", got == text and not code, {"seconds": round(took, 2), "characters": len(text), "wrong": _wrong(got, text), "code": code})


def notepad(r: Report) -> None:
    """The new one garbles characters without a key; the clipboard is borrowed and given back."""
    from khubin.driver.win import windows
    before = set(windows.clients())
    subprocess.run(["clip"], input="what was there before".encode("utf-16-le"), check=False)
    with driver(r) as d:
        d.call("hello")
        subprocess.Popen(["notepad.exe"])
        window = until(lambda: next((h for h in windows.clients() if h not in before and "Notepad" in windows.class_of(h)), 0), 40)
        r("its window", window and in_front(d, window), windows.class_of(window))
        if not window:
            return
        time.sleep(2)
        d.new()
        read = _box(window)
        r.note("its text box", windows.class_of(windows.focus()))
        for i in range(4):
            _types(r, d, f"Notepad {i}", read)
        d.act("key", text="ctrl+end")
        d.act("type", text=" และต่อท้าย 😀")
        r("written on behind", until(lambda: read() == LONG + " และต่อท้าย 😀", 3), _wrong(read(), LONG + " และต่อท้าย 😀"))
        (r.folder / "notepad.jpg").write_bytes(d.look().data)
        now = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard"], capture_output=True, text=True, timeout=30).stdout.strip()
        r("the clipboard is as it was", now == "what was there before", now[:60])
        r("no takeover", not [e for e in d.events if e[1] == "takeover"])
        d.act("key", text="ctrl+a")
        d.act("key", text="delete")
        end(window)


def after_pasting(r: Report) -> None:
    """The first text in a new Notepad, and at once Ctrl+A, Delete: the text has been doubled there."""
    from khubin.driver.win import boxes, windows
    with driver(r) as d:
        d.call("hello")
        d.new()
        for i in range(4):
            before = set(windows.clients())
            subprocess.Popen(["notepad.exe"])
            window = until(lambda: next((h for h in windows.clients() if h not in before and "Notepad" in windows.class_of(h)), 0), 40)
            r("in front", in_front(d, window))
            time.sleep((0.2, 1, 3, 6)[i])
            in_front(d, window)                         # on windows-11-arm a terminal comes up by itself some time after the start
            box, seen = windows.focus(), []
            there = _box(window)()                      # Notepad remembers what has not been saved: once the text of the check before stood there again
            d.act("type", text=LONG)
            (r.folder / f"after_pasting{i}.jpg").write_bytes(d.look().data)
            where, box = [windows.class_of(box), windows.class_of(windows.focus())], windows.focus()
            read = _box(window)
            r(f"round {i}: all there", until(lambda: read() == LONG + there, 3), [*where, _wrong(read(), LONG + there), there[:40]])
            for key in ("ctrl+a", "delete"):
                begun = time.monotonic()
                d.act("key", text=key)
                was = None
                while time.monotonic() - begun < 1.0:
                    now = (windows.class_of(windows.focus()), tuple(boxes.caret(box) or ()), len(read()))
                    if now != was:
                        seen.append((key, round((time.monotonic() - begun) * 1000), *now))
                    was = now
                    time.sleep(0.005)
            r(f"round {i}: empty", read().strip() == "", seen)
            end(window)
            time.sleep(1)


def end(window: int) -> None:
    subprocess.run(["taskkill", "/F", "/PID", str(lone_pid(window))], capture_output=True, timeout=20)


class Page(http.server.BaseHTTPRequestHandler):
    text = ""

    def do_GET(self) -> None:
        self._say(b"""<!doctype html><meta charset=utf-8><title>Typing here</title>
            <textarea autofocus style="position:fixed;inset:0;width:100%;height:100%;font:16px sans-serif" spellcheck=false></textarea>
            <script>const t = document.querySelector("textarea"); let s; setInterval(() => t.focus(), 300);
            setInterval(() => { if (s !== t.value) { s = t.value; fetch("/", {method: "POST", body: s}) } }, 60)</script>""")

    def do_POST(self) -> None:
        type(self).text = self.rfile.read(int(self.headers["Content-Length"])).decode()
        self._say(b"")

    def _say(self, body: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a: Any) -> None: ...


def _browser(r: Report, name: str, places: list[str], *options: str) -> None:
    from khubin.driver.win import windows
    program = next((p for p in places if os.path.exists(p)), "")
    if not program:
        r.note(f"{name} is not here", places)
        return
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    before, profile = set(windows.clients()), tempfile.mkdtemp()
    Path(profile, "user.js").write_text("".join(f'user_pref("{k}", false);\n' for k in (            # Firefox: no pages of its own before ours
        "browser.aboutwelcome.enabled", "browser.preonboarding.enabled", "datareporting.policy.dataSubmissionEnabled", "browser.shell.checkDefaultBrowser")))
    p = subprocess.Popen([program, *(o.format(profile) for o in options), f"http://127.0.0.1:{server.server_port}/"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with driver(r) as d:
        d.call("hello")
        window = until(lambda: next((h for h in windows.clients() if h not in before and "Typing here" in windows.title_of(h)), 0), 60)
        r("its window", window, [windows.title_of(h) for h in windows.clients()])
        in_front(d, window)
        time.sleep(2)
        d.new()
        picture = d.look()
        (r.folder / f"{r.name}.jpg").write_bytes(picture.data)
        r("what it is called", True, picture.r["active"])
        _types(r, d, name, lambda: Page.text, 3)
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, timeout=20)


FILES = [os.environ.get(v, r"C:\Program Files") for v in ("ProgramFiles", "ProgramFiles(x86)")]
QUIET = ("--user-data-dir={}", "--no-first-run", "--no-default-browser-check", "--disable-sync", "--new-window")


def chrome(r: Report) -> None:
    _browser(r, "Chrome", [rf"{f}\Google\Chrome\Application\chrome.exe" for f in FILES], *QUIET)


def edge(r: Report) -> None:
    _browser(r, "Edge", [rf"{f}\Microsoft\Edge\Application\msedge.exe" for f in FILES], *QUIET)


def firefox(r: Report) -> None:
    _browser(r, "Firefox", [rf"{f}\Mozilla Firefox\firefox.exe" for f in FILES], "-no-remote", "-profile", "{}")


def tk(r: Report) -> None:
    """An old fashioned program that nobody has tried: it gets its characters slowly."""
    with driver(r) as d, helper("window", "Text", "640x360+120+140", "text") as w:
        d.call("hello")
        in_front(d, w.said[0]["window"])
        d.new()
        _types(r, d, "Tk", lambda: next((m["text"] for m in reversed(w.said) if "text" in m), ""), 1)


def console(r: Report) -> None:
    """A console of our own, whichever terminal Windows shows it in. It writes down what its program has read."""
    from khubin.driver.win import windows
    out, before = Path(tempfile.mkdtemp()) / "read.txt", set(windows.clients())
    code = f"import sys\nsys.stdin.reconfigure(encoding='utf-8')\nfor line in sys.stdin: open({str(out)!r}, 'a', encoding='utf-8').write(line)"
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", code], creationflags=0x10)
    with driver(r) as d:
        d.call("hello")
        kinds = ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS")
        window = until(lambda: next((h for h in windows.clients() if h not in before and windows.class_of(h) in kinds), 0), 25)
        r("its window", window, windows.class_of(window))
        in_front(d, window)
        time.sleep(1.5)
        d.new()
        for speed in ("normal", "fast"):
            line = f"{speed}: hello สวัสดีครับ 123 \"quotes\" and-dashes"
            d.act("type", text=line + "\n", speed=speed)
            r(speed, until(lambda: out.exists() and line in out.read_text("utf-8"), 4), out.read_text("utf-8")[-200:] if out.exists() else "nothing")
        r.note("focused", d.call("focused"))
        (r.folder / "console.jpg").write_bytes(d.look().data)
    p.kill()


# ------------------------------------------------------------------ starting, closing, walls


def programs(r: Report) -> None:
    from khubin.driver.win import forward, windows
    with driver(r) as d:
        d.call("hello")
        d.new()
        p = d.look()
        r.note("programs called notepad", d.call("apps", query="notepad"))
        begun = time.monotonic()
        d.act("open", p.r["frame"], text="notepad")
        s = d.settle("open")
        r("Notepad is started, and its window waited for", s["settled"] and until(lambda: "Notepad" in windows.class_of(windows.active()), 5),
          {"seconds": round(time.monotonic() - begun, 2), "settle": s, "front": windows.title_of(windows.active())})
        window = windows.active()
        p = d.look(elements=True)
        (r.folder / "programs.jpg").write_bytes(p.data)
        r("what it is called", p.r["active"] and "Notepad" in p.r["active"]["app"], p.r["active"])
        r.note("elements", p.r["elements"][:12])
        d.act("key", text="alt+f4")
        d.settle("key", True)
        r("closed again", not windows.is_shown(window), windows.title_of(windows.active()))
        w = next(h for h in windows.clients())
        d.act("key", text="super")
        time.sleep(1.5)
        r("Start is open", windows.class_of(windows.front()) == "Windows.UI.Core.CoreWindow", windows.class_of(windows.front()))
        r("a window can be brought forward all the same", forward.activate(w), windows.class_of(windows.front()))
        time.sleep(1)
        d.act("key", text="super")
        time.sleep(1.5)
        r.note("Start is open", {"front": windows.class_of(windows.front()), "active": windows.active(), "focused": d.call("focused")})
        d.act("key", text="escape")
        time.sleep(0.5)
        r("Start is closed again", windows.class_of(windows.front()) != "Windows.UI.Core.CoreWindow", windows.class_of(windows.front()))


def monitors(r: Report) -> None:
    """Another resolution while the driver runs, and back."""
    class Mode(C.Structure):
        _fields_ = [("head", C.c_ubyte * 64), ("version", C.c_uint16 * 4), ("dmFields", C.c_uint32), ("place", C.c_int32 * 4), ("rest", C.c_int16 * 5),
                    ("form", C.c_uint16 * 32), ("log", C.c_uint16), ("bits", C.c_uint32), ("w", C.c_uint32), ("h", C.c_uint32), ("more", C.c_uint32 * 10)]
    assert C.sizeof(Mode) == 220

    def change(w: int, h: int) -> int:
        m = Mode(dmFields=0x180000, w=w, h=h)
        m.version[2] = C.sizeof(Mode)
        return C.windll.user32.ChangeDisplaySettingsW(C.byref(m), 0)
    with driver(r) as d:
        d.call("hello")
        d.new()
        w, h = d.look().r["size"]
        try:
            r.note("change", change(800, 600))
            time.sleep(0.2)
            begun = time.monotonic()
            p = until(lambda: q if (q := d.look()).r["size"] == [800, 600] else None, 6)
            r("a picture of the new size", p is not None, {"seconds": round(time.monotonic() - begun, 2)})
        finally:
            r.note("back", change(w, h))
        time.sleep(0.3)
        r("and of the old one", until(lambda: d.look().r["size"] == [w, h], 6))


def nobody_watches(r: Report) -> None:
    """The process that watches the person is ended: nothing is pressed until there is another one."""
    with driver(r) as d, helper("window", "Text", "640x360+120+140", "text") as w:
        d.call("hello")
        in_front(d, w.said[0]["window"])
        d.new()
        d.act("type", text="before ")
        ask = "Get-CimInstance Win32_Process | ? { $_.Name -match '^python' -and $_.CommandLine -match 'win.lookout' } | % { $_.ProcessId }"
        told = subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True).stdout.split()
        r("one watches", len(told) == 1, told)
        for pid in told:
            subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True)
        code = refused(lambda: d.act("type", text="unseen"))
        r("blind", code == "blind" or not code, code or "the next one was there already")
        r("another one comes", until(lambda: not refused(lambda: d.act("type", text="after")), 12))


CHECKS = {
    "hello": (hello, 60), "ours": (ours, 90), "mouse": (mouse, 120), "person": (person, 90), "late": (late, 90), "notepad": (notepad, 120), "after_pasting": (after_pasting, 120),
    "tk": (tk, 90), "edge": (edge, 150), "chrome": (chrome, 150), "firefox": (firefox, 150), "console": (console, 90), "programs": (programs, 90),
    "monitors": (monitors, 60), "nobody_watches": (nobody_watches, 60)}

if __name__ == "__main__":
    raise SystemExit(run("tests.real.win.driver", CHECKS))
