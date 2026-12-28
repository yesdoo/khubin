"""The finished download on a real Mac, used as a person uses it: the first start with all its pages, requests that are typed into the bar and carried out in real
programs, and what goes wrong. Nothing of Khubin is replaced. Only the AI is a stand-in on this computer, connected through the page "Another service".

    KHUBIN_REAL_DESKTOP=yes python -m tests.real.mac_use Khubin-mac.dmg OUT [--rest MINUTES] [names of parts ...]

The parts are the functions with @part, in their order; "first_start" is always needed. The person is this process: it posts into the stream of the hardware, finds
the buttons of our pages by accessibility, as a screen reader does, and hears with `khubin watch` what goes on. What nobody can do here is to click the switches of
System Settings, because that needs a password: mac_app.py writes them into the list of permissions. Pictures lie in OUT: look at them."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes" or sys.platform != "darwin":
    raise SystemExit("Only for a throw-away Mac: it takes the mouse and the keyboard, and writes into the list of permissions.")

import Quartz as Q  # noqa: E402
from AppKit import NSRunningApplication  # noqa: E402
from aiohttp import web  # noqa: E402
from PIL import Image  # noqa: E402

from khubin.core.first_words import WAYS, WORDS  # noqa: E402
from khubin.core.texts import TEXTS  # noqa: E402
from khubin.core.ways import look_test  # noqa: E402
from khubin.driver.mac import a11y_api as ax  # noqa: E402
from khubin.ui.words import MORE  # noqa: E402
from tests.real import mac_app as M  # noqa: E402
from tests.ways.fake_openai import Answer, StandIn, Trouble  # noqa: E402

HOME = Path.home()
LOG = HOME / "Library/Logs/Khubin/khubin.log"
SCREEN, CONTROL = ("ScreenCapture",), ("Accessibility", "PostEvent", "ListenEvent")
OURS = "io.github.yesdoo.khubin"
PARTS: list[Callable] = []
measured: dict[str, Any] = {}


def part(f: Callable) -> Callable:
    PARTS.append(f)
    return f


def until(true: Callable[[], Any], seconds: float = 10, pause: float = 0.05) -> Any:
    end = time.monotonic() + seconds
    while not (found := true()) and time.monotonic() < end:
        time.sleep(pause)
    return found


# ---------------------------------------------------------------- the AI


class Seen:
    """What the AI is shown with one question."""

    def __init__(self, text: str, picture: bytes):
        self.text, self.picture = text, picture
        self.front = (re.findall(r'^SCREEN: "((?:[^"\\]|\\.)*)" \((.*?)\) is in front', text, re.M) or [("", "")])[0]
        rows = re.findall(r'^(\S.*?) "((?:[^"\\]|\\.)*)"(.*?) (\d+) (\d+)$', text.partition("CONTROLS")[2], re.M)
        self.controls = [(role, name, state.strip(), int(x), int(y)) for role, name, state, x, y in rows]

    def at(self, name: str, role: str = "", exact: bool = True) -> str:
        """"x y" of a control. An AI that does not find it says so, and the request fails."""
        for r, n, _, x, y in self.controls:
            if role in r and (n.lower() == name.lower() if exact else name.lower() in n.lower()):
                return f"{x} {y}"
        raise LookupError(f"nothing is called {name!r} here ({self.front})")

    def has(self, name: str, role: str = "", exact: bool = False) -> bool:
        try:
            return bool(self.at(name, role, exact))
        except LookupError:
            return False


Play = Callable[[Seen, int], Any]


class AI:
    """A stand-in with a script for every request. A script gets what the AI sees and the number of the question, and returns lines."""

    def __init__(self) -> None:
        self.plays: dict[str, Play] = {}
        self.count: dict[str, int] = {}
        self.known: dict[str, Any] = {}
        self.log = open(M.out / "ai.txt", "a", buffering=1)
        self.asked_at: list[tuple[float, str]] = []
        self.loop = asyncio.new_event_loop()
        self.stand = StandIn(self.answer, key="", models=[{"id": m, "object": "model"} for m in ("stand-in", "stand-in-small")])
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.start()

    def do(self, work: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(work, self.loop).result(20)

    def start(self) -> None:
        port = int(self.stand.address.split(":")[2].split("/")[0]) if self.stand.address else 0
        self.do(self.stand.start(port))

    def gone(self) -> None:
        self.do(self.stand.stop())

    def answer(self, body: dict) -> Any:
        said = body["messages"][-1]["content"]
        parts = [{"type": "text", "text": said}] if isinstance(said, str) else said
        text = next((p["text"] for p in parts if p["type"] == "text"), "")
        pictures = [p["image_url"]["url"].partition(",")[2] for p in parts if p["type"] == "image_url"]
        if names := re.search(r"click (.*), in this order", text):
            return self.finds(names[1].split(", "), pictures[0])
        everything = "\n".join(m["content"] if isinstance(m["content"], str) else next(p["text"] for p in m["content"] if p["type"] == "text")
                               for m in body["messages"] if m["role"] == "user")
        asked = re.findall(r"^REQUEST \([^)]*\): (.*)$", everything, re.M)
        if not asked or not pictures:
            return "ok"
        if text in self.known:                          # the spare conversation asks the same when the first one is slow
            return self.known[text]
        now, self.asked_at = asked[-1], self.asked_at + [(time.monotonic(), asked[-1])]
        n = self.count[now] = self.count.get(now, 0) + 1
        picture = base64.b64decode(pictures[-1])
        name = re.sub(r"\W+", "-", now)[:30]
        (M.out / f"ai-{name}-{n}.jpg").write_bytes(picture)
        try:
            lines = self.plays[now](Seen(text, picture), n)
        except Exception as e:
            lines = f'fail "{type(e).__name__}: {str(e)[:150]}"'.replace("\n", " ")
        self.log.write(f"\n######## {now} | question {n}\n{text}\n---- answer\n{lines if isinstance(lines, str) else getattr(lines, 'text', lines)}\n")
        self.known[text] = lines
        return lines

    def note(self, what: str) -> None:
        """Nothing that fails the walk, but something to look at: it is said again at its end."""
        print(f"     NOTE {what}", flush=True)
        self.log.write(f"\nNOTE {what}\n")
        measured.setdefault("notes", []).append(what)

    @staticmethod
    def finds(names: list[str], picture: str) -> str:
        """The twelve buttons of the test: really read from the picture, with the letters that it was written in."""
        from PIL import ImageChops, ImageDraw, ImageFont, ImageStat
        im = Image.open(io.BytesIO(base64.b64decode(picture))).convert("L")
        w, h = look_test.BUTTON
        font, across = ImageFont.load_default(15), look_test.SIZE[0] / im.width
        marks, spots = im.point(lambda v: 255 if 110 < v < 170 else 0), []
        for y in range(80, im.height - 45):             # the upper edge of a button: a line of one grey as long as a button
            for x in range(50, im.width - 50 - w, 6):
                if not marks.getpixel((x + 10, y)) or any(abs(x - a) < w and abs(y - b) < h for a, b in spots):
                    continue
                left = x + 10
                while marks.getpixel((left - 1, y)):
                    left -= 1
                right = left
                while marks.getpixel((right + 1, y)):
                    right += 1
                if 85 < right - left < 125:
                    spots.append((round((left + right) / 2 - w / 2), y))
        out = []
        for name in names:
            face = Image.new("L", (w - 12, h - 8), 241)
            ImageDraw.Draw(face).text(((w - 12) / 2, (h - 8) / 2), name, fill=38, font=font, anchor="mm")
            def differs(spot: tuple[int, int]) -> float:
                return min(ImageStat.Stat(ImageChops.difference(face, im.crop((spot[0] + 6 + dx, spot[1] + 4 + dy, spot[0] + w - 6 + dx, spot[1] + h - 4 + dy)))).mean[0]
                           for dx in (-1, 0, 1) for dy in (-1, 0, 1))
            if spots:
                x, y = min(spots, key=differs)
                out.append(f'click {round((x + w / 2) * across)} {round((y + h / 2) * across)} "{name}"')
        return "\n".join([*out, "done"])


# ---------------------------------------------------------------- pages for the browsers

FORM = """<!doctype html><meta charset=utf-8><title>%s</title><body style="font:16px sans-serif;margin:30px">
<h1>%s</h1><form method=post action=/%s><p><label>Full name<br><input name=name size=40 aria-label="Full name"></label>
<p><label>Phone<br><input name=phone size=20 aria-label="Phone"></label>
<p><label><input type=checkbox name=news aria-label="Newsletter"> Newsletter</label>
<p><label>Message<br><textarea name=text cols=50 rows=3 aria-label="Message"></textarea></label><p><button>%s</button></form>"""


class Pages:
    """A form to be saved and one to be sent, and what came in."""

    def __init__(self, ai: AI):
        self.came: list[dict] = []
        self.port = 0
        ai.do(self._start())

    async def _start(self) -> None:
        app = web.Application()
        app.router.add_get("/{what}", self._get)
        app.router.add_post("/{what}", self._post)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]

    async def _get(self, request: web.Request) -> web.Response:
        what = request.match_info["what"]
        words = {"save": ("Address book", "New address", "save", "Save"), "send": ("Message", "Write to us", "send", "Send message")}.get(what)
        return web.Response(text=FORM % words, content_type="text/html") if words else web.Response(status=404)

    async def _post(self, request: web.Request) -> web.Response:
        self.came.append({"at": time.monotonic(), "what": request.match_info["what"], **dict(await request.post())})
        return web.Response(text="<!doctype html><title>Thank you</title><h1>Thank you, it has arrived</h1>", content_type="text/html")


# ---------------------------------------------------------------- the person

CODES = {"enter": 0x24, "esc": 0x35, "tab": 0x30, "j": 0x26, "a": 0x00, "w": 0x0D, "q": 0x0C, "backspace": 0x33}
FLAGS = {"cmd": (0x37, Q.kCGEventFlagMaskCommand), "ctrl": (0x3B, Q.kCGEventFlagMaskControl), "shift": (0x38, Q.kCGEventFlagMaskShift)}
SOURCE = Q.CGEventSourceCreate(Q.kCGEventSourceStateHIDSystemState)


def post(e: Any) -> None:
    Q.CGEventPost(Q.kCGHIDEventTap, e)


def mouse(kind: int, x: float, y: float, clicks: int = 0) -> None:
    e = Q.CGEventCreateMouseEvent(SOURCE, kind, (x, y), 0)
    if clicks:
        Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventClickState, clicks)
    post(e)


def go(x: float, y: float, steps: int = 8) -> None:
    p = Q.CGEventGetLocation(Q.CGEventCreate(None))
    for i in range(1, steps + 1):
        mouse(Q.kCGEventMouseMoved, p.x + (x - p.x) * i / steps, p.y + (y - p.y) * i / steps)
        time.sleep(0.012)


def click(x: float, y: float) -> None:
    go(x, y)
    time.sleep(0.08)
    mouse(Q.kCGEventLeftMouseDown, x, y, 1)
    time.sleep(0.05)
    mouse(Q.kCGEventLeftMouseUp, x, y, 1)
    time.sleep(0.2)


def key(name: str, *held: str) -> float:
    """-> when the key itself went down."""
    flags = 0
    for h in held:
        flags |= FLAGS[h][1]
        e = Q.CGEventCreateKeyboardEvent(SOURCE, FLAGS[h][0], True)
        Q.CGEventSetFlags(e, flags)
        post(e)
        time.sleep(0.03)
    at = time.monotonic()
    for down in (True, False):
        e = Q.CGEventCreateKeyboardEvent(SOURCE, CODES[name], down)
        Q.CGEventSetFlags(e, flags)
        post(e)
        time.sleep(0.03)
    for h in reversed(held):
        flags &= ~FLAGS[h][1]
        e = Q.CGEventCreateKeyboardEvent(SOURCE, FLAGS[h][0], False)
        Q.CGEventSetFlags(e, flags)
        post(e)
    return at


def write(text: str) -> None:
    for c in text:
        for down in (True, False):
            e = Q.CGEventCreateKeyboardEvent(SOURCE, 0, down)
            Q.CGEventSetFlags(e, 0)
            Q.CGEventKeyboardSetUnicodeString(e, len(c.encode("utf-16-le")) // 2, c)
            post(e)
        time.sleep(0.015)
    time.sleep(0.15)


# ---------------------------------------------------------------- what stands on our pages

ABOUT = ("AXRole", "AXTitle", "AXDescription", "AXValue", "AXPlaceholderValue", "AXPosition", "AXSize", "AXEnabled", "AXChildren")
BUTTONS = ("AXButton", "AXRadioButton", "AXPopUpButton", "AXMenuItem", "AXLink", "AXCheckBox")


def pid_of(module: str) -> int:
    """The process of a helper; "": of the core. 0: there is none."""
    for pid, words in M.processes().items():
        if words.split()[1:2] == [module] if module else not words.startswith(("-m", "watch")):
            return pid
    return 0


def things(pid: int) -> list[dict]:
    """Everything that can be read in the windows of a process, from the top down."""
    out, app = [], ax.app(pid)
    try:
        ax.patience(2.0)
        waiting = list(ax.get(app, "AXWindows") or [])
        if (w := bar_window(pid)) and not any(ax.number(el) == w["kCGWindowNumber"] for el in waiting):       # macOS 27 sometimes leaves panels out of this list
            b = w["kCGWindowBounds"]
            el = ax.at(app, b["X"] + b["Width"] / 2, b["Y"] + 32)
            while el is not None and ax.get(el, "AXRole") != "AXWindow":
                el = ax.get(el, "AXParent")
            waiting += [el] if el is not None else []
        extra = ax.get(app, "AXExtrasMenuBar")
        waiting += [extra] if extra is not None else []
        while waiting and len(out) < 1500:
            el = waiting.pop(0)
            d = ax.several(el, ABOUT)
            waiting[:0] = d.pop("AXChildren", None) or []
            name = str(d.get("AXTitle") or d.get("AXDescription") or d.get("AXValue") or "").strip()
            x, y = d.get("AXPosition") or (0, 0)
            w, h = d.get("AXSize") or (0, 0)
            out.append({"role": d.get("AXRole", ""), "name": name, "value": d.get("AXValue"), "x": x, "y": y, "w": w, "h": h, "el": el, "on": d.get("AXEnabled", True)})
    except (ax.NoAnswer, ax.NotAllowed) as e:
        print(f"     [reading our pages: {type(e).__name__}]")
    return out


def page_text() -> str:
    """All that can be read on our pages, one thing after the other."""
    return "\n".join(f"{t['role']} {t['name']!r} {t['x']:.0f} {t['y']:.0f} {t['w']:.0f}x{t['h']:.0f}" for t in things(pid_of("khubin.ui")) if t["name"])


def find(name: str, roles: tuple[str, ...] = BUTTONS, whole: bool = True) -> dict | None:
    for t in things(pid_of("khubin.ui")):
        if t["role"] in roles and t["w"] > 1 and (t["name"].split("\n")[0].strip() == name if whole else name in t["name"]):
            return t
    return None


def see(name: str, wait: float = 0.8) -> None:
    """A picture, and what can be read on our pages at that moment. On macOS 27 of GitHub no web page is in any picture."""
    time.sleep(wait)
    M.run("/usr/sbin/screencapture", "-x", M.out / f"{name}.png", must=False, seconds=20)
    (M.out / f"{name}.txt").write_text(page_text())


def press(name: str, seconds: float = 10, whole: bool = True, roles: tuple[str, ...] = BUTTONS) -> dict | None:
    """Find a button of ours by its name and click it with the mouse, once it stands still."""
    if answers_macos("UserNotificationCenter", "Allow", 0):              # macOS may ask that at any time, and the question lies above ours
        print("     macOS has asked once more whether we may go around its window picker")
    before, end = None, time.monotonic() + seconds
    while time.monotonic() < end:
        now = find(name, roles, whole)
        if now and before and (now["x"], now["y"]) == (before["x"], before["y"]):
            high = Q.CGDisplayBounds(Q.CGMainDisplayID()).size.height
            if now["y"] + now["h"] > high - 10:
                ax.act(now["el"], "AXScrollToVisible")
                before = None
                continue
            click(now["x"] + now["w"] / 2, now["y"] + now["h"] / 2)
            return now
        before = now
        time.sleep(0.15)
    M.holds(f"there is a button {name!r}", False)
    see(f"missing-{re.sub(chr(92) + 'W+', '-', name)[:30]}", 0)
    return None


def heading(title: str, seconds: float = 15) -> bool:
    """Is this page of the start there?"""
    return bool(until(lambda: any(t["name"] == title for t in things(pid_of("khubin.ui"))), seconds, 0.2))


# ---------------------------------------------------------------- Khubin from outside


class Watch:
    """`khubin watch`: what the core tells about states and steps, with our own clock."""

    def __init__(self) -> None:
        self.events: list[tuple[float, str, dict]] = []
        self.process: subprocess.Popen | None = None

    def start(self) -> None:
        self.process = subprocess.Popen([M.APP / "Contents/MacOS/Khubin", "watch"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        threading.Thread(target=self._hear, args=(self.process.stdout,), daemon=True).start()

    def _hear(self, lines: Any) -> None:
        with open(M.out / "events.txt", "a", buffering=1) as log:
            for line in lines:
                at, (event, _, p) = time.monotonic(), line.partition(" ")
                self.events.append((at, event, json.loads(p)))
                log.write(f"{at:.3f} {line}")

    def since(self, at: float, event: str = "", **like: Any) -> list[tuple[float, dict]]:
        return [(t, p) for t, e, p in list(self.events) if t >= at and event in ("", e) and all(p.get(k) == v for k, v in like.items())]

    def wait(self, at: float, event: str, seconds: float, **like: Any) -> tuple[float, dict] | None:
        found = until(lambda: self.since(at, event, **like), seconds, 0.02)
        return found[0] if found else None


def bar_window(pid: int = 0) -> dict | None:
    """The window of the bar while it is on the screen. It is ours, and lies as high as the status bar."""
    ours = pid or Person.ui or pid_of("khubin.ui")
    for w in Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID):
        if w["kCGWindowOwnerPID"] == ours and w["kCGWindowLayer"] == Q.CGWindowLevelForKey(Q.kCGStatusWindowLevelKey) and w["kCGWindowBounds"]["Height"] > 100:
            return w
    return None


class Person:
    ui = 0                              # the process of the bar

    def __init__(self) -> None:
        self.watch = Watch()
        self.ai = AI()
        self.pages = Pages(self.ai)
        self.language = 1

    def w(self, words: str) -> str:
        """A word of our pages, in the language they are in."""
        return (WORDS[words].title if words in WORDS else MORE[words])[self.language]

    def button(self, page: str, which: str = "main") -> str:
        return getattr(WORDS[page], which)[1][self.language]

    # ---- the bar

    def opens_bar(self) -> float | None:
        """With the shortcut. -> ms from the key to the window on the screen."""
        Person.ui = pid_of("khubin.ui")
        if bar_window():
            self.closes_bar()
        at = key("j", "ctrl", "cmd")
        return round((time.monotonic() - at) * 1000) if until(bar_window, 5, 0.002) else None

    def closes_bar(self) -> None:
        key("j", "ctrl", "cmd")
        until(lambda: not bar_window(), 3)
        time.sleep(0.3)

    def asks(self, text: str, seconds: float = 60, wait: bool = True) -> dict:
        """Open the bar, write, Enter; and wait for the end. -> what `task` says about it, and `at`: when Enter was pressed."""
        if self.opens_bar() is None:
            M.holds(f"the bar opens for {text!r}", False)
        time.sleep(0.4)
        write(text)
        at = key("enter")
        if not wait:
            return {"at": at}
        end = self.watch.wait(at, "task", seconds)
        told = {**(end[1] if end else {"result": "no end"}), "at": at}
        steps = self.watch.since(at, "action")
        question = next((t for t, asked in self.ai.asked_at if t >= at and asked == text), None)
        first = next((t for t, p in steps if p["verb"] in ("click", "double")), None)
        told["ms"] = {k: round((t - at) * 1000) for k, t in (("to_ai", question), ("to_first_step", steps[0][0] if steps else None), ("to_first_click", first)) if t}
        if question and first:
            told["ms"]["answer_to_click"] = round((first - question) * 1000)
        print(f"     {text[:50]!r}: {told.get('result')} {told.get('text', '')!r} in {told.get('seconds')} s; {told['ms']}; steps "
              f"{[(p['verb'], p['ok'] or p['err'], p['ms']) for _, p in steps]}")
        measured.setdefault("requests", {})[text[:40]] = told["ms"]
        return told


def front() -> str:
    said = M.run("lsappinfo", "info", "-only", "bundleid", M.run("lsappinfo", "front", must=False), must=False)
    return (re.findall(r'"([^"]+)"', said.partition("=")[2]) or [""])[0]


def allow(services: tuple[str, ...]) -> None:
    """What the person's switch in System Settings writes down."""
    before, M.RIGHTS = M.RIGHTS, dict(zip(services, services))
    try:
        M.allow(M.APP)
    finally:
        M.RIGHTS = before
    M.run("notifyutil", "-p", "com.apple.tcc.access.changed", must=False)


def quit_app(name: str) -> None:
    M.run("killall", "-9", name, must=False)                            # an ordinary end would ask whether to save
    until(lambda: not M.run("pgrep", "-x", name, must=False), 5)


def answers_macos(process: str, button: str, seconds: float = 8) -> bool:
    """macOS itself asks the person something: click a button there."""
    def there() -> dict | None:
        pids = {w["kCGWindowOwnerPID"] for w in Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID) if w.get("kCGWindowOwnerName") == process}
        return next((t for pid in pids for t in things(pid) if t["role"] == "AXButton" and t["name"] == button), None)
    b = until(there, seconds, 0.3)
    if b:
        click(b["x"] + b["w"] / 2, b["y"] + b["h"] / 2)
    return bool(b)


def somebody_writes(text: str = "") -> None:
    """TextEdit in front, with one window and the cursor in it."""
    quit_app("TextEdit")
    file = Path(M.run("mktemp", "-d", "/tmp/note-XXXX")) / "letter.rtf"
    file.write_text(r"{\rtf1\ansi\f0\fs28 " + text + "}")
    for _ in range(3):                                                  # a slow Mac sometimes leaves a program behind the others when it starts
        M.run("open", "-a", "TextEdit", file, must=False)
        if until(lambda: front() == "com.apple.TextEdit" and find_text() is not None, 10):
            break
    time.sleep(1)


def find_text() -> str | None:
    pid = M.run("pgrep", "-x", "TextEdit", must=False).split()
    return next((str(t["value"] or "") for t in things(int(pid[0])) if t["role"] == "AXTextArea"), None) if pid and pid[0].isdigit() else None


# ---------------------------------------------------------------- the first five minutes


def install(file: Path) -> None:
    M.step("Installed, as after dragging it into Applications")
    disk = M.out.resolve() / "disk"
    disk.mkdir(exist_ok=True)
    M.run("hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", disk, file)
    M.run("rm", "-rf", M.APP)
    for setting in ("NSQuitAlwaysKeepsWindows", "ApplePersistenceIgnoreState"):         # every TextEdit begins with nothing open
        M.run("defaults", "write", "com.apple.TextEdit", setting, "-bool", str(setting[0] == "A").lower())
    M.run("ditto", disk / "Khubin.app", M.APP)
    M.run("hdiutil", "detach", "-force", disk, must=False)
    M.unmark(M.APP)
    for browser in ("Google Chrome", "Firefox"):                        # macOS would ask before their first start
        M.run("sudo", "xattr", "-dr", "com.apple.quarantine", f"/Applications/{browser}.app", must=False, seconds=120)


def first_start(p: Person) -> None:
    M.step("The first start")
    print("  languages of this Mac:", M.run("defaults", "read", "-g", "AppleLanguages", must=False).replace("\n", ""))
    t = time.monotonic()
    M.run("open", M.APP)
    there = until(lambda: find("Start") or find("เริ่มเลย"), 60, 0.2)
    measured["double_click_to_first_page_s"] = round(time.monotonic() - t, 1)
    M.holds("the first page is there", bool(there), f"{measured['double_click_to_first_page_s']} s after the double click")
    p.watch.start()
    see("start-1-hello")
    press("ไทย")
    M.holds("in Thai", heading(WORDS["hello"].title[0], 5))
    see("start-1-hello-thai")
    press("English")
    M.holds("and in English again", heading(WORDS["hello"].title[1], 5))
    M.holds("the window is in front, the keyboard goes there", front() == OURS, front())
    press(p.button("hello", "other"))
    M.holds("page: try it", heading(WORDS["try"].title[1]))
    write("scroll down")
    key("enter")
    see("start-2-try")
    press(p.w("next"))
    connect(p)
    permissions(p)


def connect(p: Person) -> None:
    M.holds("page: the AI", heading(WORDS["ai"].title[1]))
    see("start-3-ai")
    press(p.w("more_ways"))
    see("start-3-ai-more")
    press(next(w for w in WAYS if w.id == "other").name[1], whole=False)
    M.holds("page: another service", heading(WORDS["ai_other"].title[1]))
    write("127.0.0.1:9/v1")                                             # nobody is there
    key("enter")
    time.sleep(3)
    see("start-3-other-wrong")
    said = page_text()
    M.holds("a wrong address is said", "127.0.0.1" in said and WORDS["ai_other"].title[1] in said)
    field = next((t for t in things(pid_of("khubin.ui")) if t["role"] == "AXTextField"), None)
    if field:
        click(field["x"] + field["w"] / 2, field["y"] + field["h"] / 2)
    key("a", "cmd")
    write(p.ai.stand.address)
    see("start-3-other-address", 0.2)
    press(p.w("connect"))
    if press("stand-in", 15, whole=True):
        see("start-3-other-testing", 0.3)
    M.holds("connected, the next page comes by itself", heading(WORDS["see"].title[1], 40))


def permissions(p: Person) -> None:
    for page, services, practice in (("see", SCREEN, "show"), ("control_switch", CONTROL, "do")):
        see(f"start-4-{page}")
        press(p.button(page))
        time.sleep(4)
        see(f"start-4-{page}-macos-asks", 0)
        M.holds("macOS asks, with a way to its settings", answers_macos("universalAccessAuthWarn", "Open System Settings"))
        time.sleep(5)
        see(f"start-4-{page}-settings", 0)
        allow(services)
        t = time.monotonic()
        if page == "see" and int(M.run("sw_vers", "-productVersion").split(".")[0]) == 26:
            print("     macOS offers to quit and reopen Khubin, and they do so")
            M.run("kill", pid_of(""))
            until(lambda: not pid_of(""), 10)
            M.run("open", M.APP)
            until(lambda: things(pid_of("khubin.ui")), 30, 0.3)
            p.watch.start()
        if page == "see":                                               # with the first picture macOS asks once more. Not in the middle of the first request
            again = heading(WORDS["see_again"].title[1], 15)
            M.holds("page: macOS asks once more", again, f"{time.monotonic() - t:.1f} s")
            time.sleep(1.5)
            quit_app("System Settings")
            see("start-4-see-again")
            print("     answered:", answers_macos("UserNotificationCenter", "Allow"))
            t = time.monotonic()
        M.holds(f"page: {practice}, as soon as macOS allows it", heading(WORDS[practice].title[1], 30), f"{time.monotonic() - t:.1f} s")
        quit_app("System Settings")
        time.sleep(1)
        see(f"start-5-{practice}")
        request = WORDS[practice].request[1]
        p.ai.plays[request] = {"show": volume, "do": calculator}[practice]
        at = time.monotonic()
        press(request)
        if practice == "show":
            p.watch.wait(at, "task", 40)
            see("start-5-show-drawn", 1.0)
        end = p.watch.wait(at, "task", 60)
        M.holds(f"the practice request ({request!r}) ends well", bool(end) and end[1]["result"] == "done", end and end[1])
        see(f"start-5-{practice}-done", 0.5)
        if practice == "show":
            M.holds("page: control", heading(WORDS["control_switch"].title[1], 30))
    M.holds("the calculator says 193.5", bool(until(lambda: re.search(r"193\.5|ninety three point five", calculator_says()), 5)), calculator_says()[:80])
    quit_app("Calculator")
    more = until(lambda: next((n for n in ("voice_mac", "voice_fetch", "ready") if any(t["name"] == WORDS[n].title[1] for t in things(pid_of("khubin.ui")))), None), 20, 0.3)
    see("start-6-voice")
    if more and more != "ready":
        press(p.button("voice_mac", "other"))
    M.holds("page: ready", heading(WORDS["ready"].title[1], 10))
    see("start-7-ready")
    press(p.button("ready"))
    time.sleep(1.5)
    Person.ui = pid_of("khubin.ui")
    M.holds("the bar is there", bool(bar_window()))
    see("start-8-bar", 0)
    key("esc")


def volume(s: Seen, n: int) -> str:
    return 'circle 862 12 20 12 "Sound is in here"\ndone "Click the two sliders at the top right, then Sound."'


def calculator(s: Seen, n: int) -> str:
    if n == 1:
        return 'open "Calculator"\nlook'
    return 'type "1290*0.15"\nkey enter\nlook' if n == 2 else 'done "15% of 1,290 is 193.5."'


def calculator_says() -> str:
    pid = M.run("pgrep", "-x", "Calculator", must=False).split()
    return " ".join(re.sub(r"[\u200e\u200f,]", "", f'{t["value"]} {t["name"]}') for t in things(int(pid[0])) if t["role"] == "AXStaticText") if pid and pid[0].isdigit() else ""


# ---------------------------------------------------------------- the bar


@part
def bar(p: Person) -> None:
    M.step("The bar: shortcut, icon, keyboard")
    somebody_writes()
    times = []
    for i in range(10):
        times.append(p.opens_bar())
        time.sleep(0.5)
        if i == 0:
            see("bar-open", 0)
        p.closes_bar()
    M.holds("the shortcut opens it", None not in times, f"ms from the key to the window: {times}")
    measured["key_to_bar_ms"] = times
    p.opens_bar()
    time.sleep(0.4)
    write("สวัสดี hello")
    time.sleep(0.3)
    field = [t for t in things(Person.ui) if t["role"] in ("AXTextArea", "AXTextField") and "สวัสดี" in str(t["value"])]
    M.holds("what is written stands in the bar", bool(field))
    see("bar-written", 0)
    key("a", "cmd")
    key("backspace")
    p.closes_bar()
    write("abc")
    time.sleep(0.5)
    M.holds("then the keyboard belongs to TextEdit again", "abc" in textedit(), textedit())
    icon = next((t for t in things(Person.ui) if t["role"] == "AXMenuBarItem"), None)
    M.holds("an icon in the menu bar", bool(icon))
    if icon:
        click(icon["x"] + icon["w"] / 2, icon["y"] + icon["h"] / 2)
        see("bar-icon", 0.6)
        press(MORE["show_bar"][1], 5)
        M.holds("it opens the bar", bool(until(bar_window, 3)))
        time.sleep(0.5)
        see("bar-by-icon", 0)
        p.closes_bar()
    quit_app("TextEdit")


def textedit() -> str:
    return find_text() or ""


# ---------------------------------------------------------------- real tasks

NOTE = "ประชุมวันจันทร์ 9 โมงเช้า\nเรื่องงบปีหน้า ผู้เข้าร่วม 12 คน กี่คน? ที่นี่ ปี่ ฟ้า น้ำ ๑๒๓\nBring the \"blue\" folder."


@part
def macos_asks_again(p: Person) -> None:
    """About once a month it wants to hear again that Khubin may see the whole screen."""
    M.step("macOS asks again, in the middle of a request")
    said = HOME / "Library/Group Containers/group.com.apple.replayd/ScreenCaptureApprovals.plist"
    M.run("rm", "-f", said, must=False, seconds=10)
    for process in ("cfprefsd", "replayd"):                             # both know it by heart
        M.run("killall", "-9", process, must=False)
    time.sleep(2)
    somebody_writes()
    p.ai.plays["write works again"] = lambda s, n: 'done "It works."' if "works" in textedit() else 'type "works"\nlook'
    at, driver = p.asks("write works again", wait=False)["at"], pid_of("khubin.driver")
    asked = until(lambda: any(w.get("kCGWindowOwnerName") == "UserNotificationCenter" for w in
                              Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID)), 12, 0.1)
    see("asked-again", 1.5)
    if not asked:                                                       # it does not ask when it still remembers the answer
        print("     macOS has asked nothing")
        p.watch.wait(at, "task", 40)
        return
    M.holds("the page about it comes", heading(WORDS["see_again"].title[1], 5))
    print("     answered:", answers_macos("UserNotificationCenter", "Allow"))
    done = lambda: any(e["result"] == "done" for _, e in p.watch.since(at, "task"))             # noqa: E731
    ended = until(lambda: done() or answers_macos("UserNotificationCenter", "Allow", 0) and print("     and once more") or done(), 40, 0.5)
    M.holds("after the answer the request goes on by itself to its end", bool(ended) and "works" in textedit(), p.watch.since(at, "task"))
    M.holds("with the same driver", pid_of("khubin.driver") == driver)
    see("asked-again-done", 0.5)


@part
def note(p: Person) -> None:
    M.step("A Thai note in TextEdit, saved")
    quit_app("TextEdit")
    text = "เขียนโน้ตประชุมใน TextEdit แล้วบันทึกไว้ที่เดสก์ท็อปชื่อ บันทึกประชุม"
    quoted = NOTE.replace('"', '\\"').replace("\n", "\\n")

    def play(s: Seen, n: int) -> str:
        if n == 1:
            return 'open "TextEdit"\nkey cmd+n\nlook'
        if s.has("New Document", exact=True):
            return f'click {s.at("New Document")} "New Document"\nlook'
        if s.has("Save As", exact=False) or s.has("Save", "button", exact=True):
            return f'key cmd+a\ntype "บันทึกประชุม"\nkey cmd+d\nclick {s.at("Save", "button")} "Save"\nlook'
        if "บันทึกประชุม" in s.front[0]:
            return 'done "บันทึกโน้ตไว้ที่เดสก์ท็อปแล้วครับ"'
        return f'type "{quoted}"\nkey cmd+s\nlook'
    p.ai.plays[text] = play
    p.asks(text, 90)
    see("note-done", 0.3)
    file = next(iter((HOME / "Desktop").glob("*ประชุม*")), None) or next((f for f in (HOME / "Desktop").iterdir() if "rtf" in f.suffix), None)
    there = M.run("textutil", "-convert", "txt", "-stdout", file, must=False) if file else ""
    print("     on the desktop:", [f.name for f in (HOME / "Desktop").iterdir()])
    M.holds("the note is on the desktop, letter by letter", re.sub("[“”]", '"', there.strip()) == NOTE, (file and file.name, there[:200]))


def filled(p: Person, browser: str, what: str, last: str) -> str:
    """Fill in a form: open the browser, go to the page, all fields in one answer."""
    request, button = f"fill in the form ({what}) in {browser}", "Save" if what == "save" else "Send message"

    def play(s: Seen, n: int) -> str:
        if "the person said no" in s.text:
            return 'done "Then it stays unsent."'
        if p.pages.came:
            return 'done "It is filled in, and it has arrived."'
        if n > 1 and s.has("Full name") and s.has(button, "button", exact=True):
            ticked = any(name == "Newsletter" and state == "checked" for _, name, state, *_ in s.controls)        # when it fills it in once more
            news = "" if ticked else f'click {s.at("Newsletter", "", False)} "Newsletter"\n'
            return (f'click {s.at("Full name", "", False)} "Full name"\nkey cmd+a\ntype "สมชาย ใจดี"\nclick {s.at("Phone", "", False)} "Phone"\nkey cmd+a\ntype "081-234-5678"\n'
                    f'{news}click {s.at("Message", "field", False)} "Message"\nkey cmd+a\ntype "สวัสดีครับ พรุ่งนี้เจอกัน 14:00 น. ที่เดิม"\n'
                    + last.replace("AT", s.at(button, "button")) + "\nlook")
        first = "wait 500\n" * (n // 2)                 # another number of lines each time, or the result reads as before and AI.known answers it
        if n > 1:                                       # as a real AI does: one more look, then the address again. But nobody shall overlook it
            if n > 6:
                raise LookupError(f"the page with {button!r} does not come")
            address = next((state for role, name, state, *_ in s.controls if role == "field" and "search" in name.lower()), "")
            p.ai.note(f"{browser} shows {s.front[0]!r} {address} and not the form ({what}): " + ("one more look" if n % 2 == 0 else "the address once more"))
            if n % 2 == 0:
                return first + "look"
        return f'{first}open "{browser}"\nkey cmd+l\ntype "127.0.0.1:{p.pages.port}/{what}?{time.monotonic():.0f}"\nkey enter\nlook'
    p.pages.came.clear()
    p.ai.count.pop(request, None)
    p.ai.plays[request] = play
    return request


def form_is_right(p: Person, browser: str) -> None:
    got = {k: v for k, v in (p.pages.came or [{}])[-1].items() if k not in ("at", "what")}
    M.holds(f"{browser}: every field arrived as it was written, once", len(p.pages.came) == 1 and
            got == {"name": "สมชาย ใจดี", "phone": "081-234-5678", "news": "on", "text": "สวัสดีครับ พรุ่งนี้เจอกัน 14:00 น. ที่เดิม"}, p.pages.came)


@part
def forms(p: Person) -> None:
    for browser in ("Safari", "Google Chrome"):
        M.step(f"A form in {browser}")
        p.asks(filled(p, browser, "save", 'click AT "Save"'), 120)
        see(f"form-{browser}", 0.3)
        form_is_right(p, browser)


@part
def sending(p: Person) -> None:
    M.step("It asks before it sends")
    for yes in (False, True):
        request = filled(p, "Safari", "send", '!click AT "Send message" "Sends your message to the shop"')
        since = p.asks(request, wait=False)["at"]
        card = p.watch.wait(since, "confirm", 60)
        M.holds("a card asks", bool(card), card and card[1])
        see(f"send-card-{'yes' if yes else 'no'}", 1.2)
        time.sleep(1.5)
        M.holds("nothing has been sent while it waits", not p.pages.came)
        press(TEXTS["yes" if yes else "no"][1], 5, whole=False)
        end = p.watch.wait(since, "task", 40)
        see(f"send-end-{'yes' if yes else 'no'}", 0.4)
        if yes:
            form_is_right(p, "Safari")
        else:
            M.holds("after No nothing was sent", not p.pages.came and bool(end), end and end[1])


@part
def finder(p: Person) -> None:
    M.step("Finder: a folder is made and renamed")
    request = "make a folder ใบเสนอราคา in my home folder and rename it to ใบเสนอราคา 2570"

    def play(s: Seen, n: int) -> str:
        if n < 3:
            return ('open "Finder"\nkey cmd+n\nkey cmd+shift+h\nlook', "key cmd+shift+n\nwait 700\nlook")[n - 1]
        if (HOME / "ใบเสนอราคา 2570").exists() or n > 9:
            return 'done "The folder is there."'
        if (HOME / "ใบเสนอราคา").exists():
            return 'key enter "rename"\nkey cmd+a\ntype "ใบเสนอราคา 2570"\nkey enter "เปลี่ยนชื่อโฟลเดอร์"\n' + "wait 500\n" * (n % 2) + "look"
        if any(role == "field" and "untitled folder" in name + state for role, name, state, *_ in s.controls):
            return 'type "ใบเสนอราคา"\nkey enter "name the folder"\nlook'
        return "wait 500\n" * (n % 2) + "look"                  # a slow Mac: a name typed before its field is there goes to another folder
    p.ai.plays[request] = play
    p.asks(request, 60)
    see("finder", 0.4)
    names = sorted(f.name for f in HOME.iterdir() if f.is_dir() and not f.name.startswith("."))
    M.holds("the folder has its new name", "ใบเสนอราคา 2570" in names and "ใบเสนอราคา" not in names, names)


@part
def switch(p: Person) -> None:
    M.step("System Settings: a switch")
    request = "make the Dock hide itself"
    label = "Automatically hide and show the Dock"

    def play(s: Seen, n: int) -> str:
        if "System Settings" not in s.front[1]:
            return 'open "System Settings"\nlook' if n < 4 else 'fail "System Settings does not come"'
        if hidden() and n > 2:
            return 'done "The Dock hides now."'
        if s.has(label):
            return f'click {s.at(label, "", False)} "{label}"\nlook'
        if n > 25:                                                      # macOS 26 takes its time until it tells the names of all that is there
            return 'fail "the switch is not there"'
        if not s.has("Desktop & Dock"):
            return "look"
        if s.front[0] == "Desktop & Dock" and not s.has("", "switch"):
            return "look"                                               # the page has just come, and its switches are not in the list yet
        return f'click {s.at("Desktop & Dock", "", False)} "Desktop & Dock"\nlook' if s.front[0] != "Desktop & Dock" else "scroll 700 500 down 6\nlook"

    def hidden() -> bool:
        return M.run("defaults", "read", "com.apple.dock", "autohide", must=False).strip() == "1"
    p.ai.plays[request] = play
    p.asks(request, 90)
    see("settings-switch", 0.6)
    M.holds("the switch is on", hidden())
    M.run("defaults", "write", "com.apple.dock", "autohide", "-bool", "false", must=False)
    M.run("killall", "Dock", must=False)
    quit_app("System Settings")
    time.sleep(3)


@part
def pointing(p: Person) -> None:
    M.step("A drawing that points at a button, and waits for the person")
    somebody_writes("hello")
    request = "where do I make the letters bold?"
    at: list[int] = []

    def play(s: Seen, n: int) -> str:
        if n > 1:
            return 'done "That is it."'
        at[:] = map(int, s.at("bold", "", False).split())
        return f'guide {at[0]} {at[1]} 16 14 "Click B to make letters bold"'
    p.ai.plays[request] = play
    since = p.asks(request, wait=False)["at"]
    shown = p.watch.wait(since, "guide", 30)
    M.holds("it draws", bool(shown), shown and shown[1])
    see("pointing", 1.0)
    if at:
        click(*at)                      # the picture has as many px as the screen has points here
        end = p.watch.wait(since, "task", 20)
        M.holds("after the click on it the request goes on and ends", bool(end) and end[1]["result"] == "done", end and end[1])
        see("pointing-after", 0.5)
    quit_app("TextEdit")


# ---------------------------------------------------------------- what goes wrong

LONG = "write a long letter"
LETTER = "The quick brown fox jumps over the lazy dog. " * 60


def writes(p: Person, request: str, before: float = 1.5) -> float:
    """A request that types for a long time, seen to be typing."""
    somebody_writes()
    p.ai.count.pop(request, None)
    p.ai.plays[request] = lambda s, n: "".join(f'type "{LETTER[i:i + 90]}"\n' for i in range(0, len(LETTER), 90)) + 'done "Written."'
    at = p.asks(request, wait=False)["at"]
    until(lambda: len(textedit()) > 60, 20)
    time.sleep(before)
    return at


def stands_still(what: str) -> int:
    a = len(textedit())
    time.sleep(1.2)
    b = len(textedit())
    M.holds(f"{what}: not a letter comes any more", 0 < a == b < len(LETTER), (a, b, len(LETTER)))
    return b


@part
def hand_on_the_mouse(p: Person) -> None:
    M.step("The person takes the mouse in the middle")
    since = writes(p, LONG)
    at = time.monotonic()
    go(300, 500, 4)
    go(330, 480, 4)
    paused = p.watch.wait(at, "state", 3, state="paused")
    measured["hand_to_paused_ms"] = paused and round((paused[0] - at) * 1000)
    M.holds("it waits", bool(paused), f"{measured['hand_to_paused_ms']} ms, as heard by `khubin watch`")
    before = len(textedit())
    see("paused-by-the-hand", 0.1)
    going = p.watch.wait(paused[0] if paused else at, "state", 8, state="thinking")
    M.holds("the hand has gone: it goes on by itself", bool(going), going and f"{going[0] - at:.1f} s later, {before} letters")
    click(400, 420)
    paused = p.watch.wait(time.monotonic() - 0.6, "state", 3, state="paused")
    stands_still("after a click")
    see("paused-by-a-click", 0)
    M.holds("a click of the person: it waits until it is told", bool(paused) and not p.watch.wait(time.monotonic(), "state", 4, state="thinking"))
    p.ai.plays[LONG] = lambda s, n: 'done "Written."'
    press(MORE["continue"][1], 5)
    end = p.watch.wait(since, "task", 20)
    M.holds("Continue: it goes on and ends", bool(end) and end[1]["result"] == "done", end and end[1])


@part
def esc_twice(p: Person) -> None:
    M.step("Esc twice")
    since = writes(p, LONG + " again")
    at = key("esc")
    time.sleep(0.12)
    key("esc")
    end = p.watch.wait(since, "task", 5)
    M.holds("it stops", bool(end) and end[1]["result"] == "stopped", end and (f"{(end[0] - at) * 1000:.0f} ms after the first Esc", end[1]["result"]))
    measured["esc_to_stopped_ms"] = end and round((end[0] - at) * 1000)
    stands_still("stopped")
    see("esc", 0)
    since = writes(p, LONG + " once more", 0.5)
    press(MORE["stop"][1], 5)
    end = p.watch.wait(since, "task", 5)
    M.holds("the button Stop stops it too", bool(end) and end[1]["result"] == "stopped", end and end[1]["result"])
    stands_still("stopped by the button")
    quit_app("TextEdit")


@part
def enter_is_no_hand(p: Person) -> None:
    M.step("The Enter that sends a request is not the hand that stops it")
    somebody_writes()
    p.ai.plays["wait a moment"] = lambda s, n: Answer('done "Yes."', late=0.4)
    stopped = 0
    busy = [subprocess.Popen(["/usr/bin/yes"], stdout=subprocess.DEVNULL) for _ in range(os.cpu_count() or 3)]      # then the watch over the person is late
    p.opens_bar()
    for _ in range(40):
        write("wait a moment")
        at = key("enter")
        p.watch.wait(at, "task", 4)
        if p.watch.since(at, "state", state="paused"):
            stopped += 1
            press(MORE["stop"][1], 3)
            p.watch.wait(at, "task", 3)
        p.closes_bar()
        p.opens_bar()
        time.sleep(0.3)
    for b in busy:
        b.kill()
    p.closes_bar()
    measured["stopped_by_enter"] = stopped
    M.holds("forty requests, one after the other", not stopped, f"{stopped} waited for the person")


def simple(p: Person, request: str) -> bool:
    """Does an ordinary request still work? It opens a program and writes something there."""
    somebody_writes()
    p.ai.plays[request] = lambda s, n: 'type "works"\nlook' if n == 1 else 'done "It works."'
    end = p.asks(request, 40)
    return end["result"] == "done" and "works" in textedit()


@part
def helpers_die(p: Person) -> None:
    M.step("A helper dies")
    for name in ("driver", "driver.mac.watcher", "driver.mac.reader", "ui", "ears"):
        module = f"khubin.{name}"
        old = pid_of(module)
        if not old:
            M.holds(f"{name} runs", name == "ears")
            continue
        M.run("kill", "-9", old)
        t = time.monotonic()
        new = until(lambda: (n := pid_of(module)) not in (0, old) and n, 30, 0.1)
        M.holds(f"{name}: another one comes", bool(new), f"{time.monotonic() - t:.1f} s")
        time.sleep(4)
        if name != "ears":
            M.holds(f"{name}: and a request works", simple(p, f"write works after {name}"))
    since = writes(p, LONG + " to the end")
    M.run("kill", "-9", pid_of("khubin.driver"))
    end = p.watch.wait(since, "task", 40)
    print("     killed in the middle of the work:", end and end[1])
    see("driver-died-in-the-middle", 0.5)
    M.holds("killed in the middle of the work, the person hears of it", bool(end) and end[1]["result"] == "fail")
    time.sleep(3)
    M.holds("and the next request works", simple(p, "write works after all"))


@part
def silent_ai(p: Person) -> None:
    M.step("The AI is silent, complains, and is gone")
    request = "say something"
    p.ai.plays[request] = lambda s, n: Answer("", late=600)
    since = p.asks(request, wait=False)["at"]
    slow = until(lambda: [e for e in p.watch.since(since, "state") if e[1]["state"] == "thinking" and e[1].get("text") == TEXTS["slow"][1]], 30)
    print("     states:", [(round(t - since, 1), e["state"], e.get("text")) for t, e in p.watch.since(since, "state")])
    M.holds("it says that it takes longer than usual", bool(slow))
    see("ai-silent", 0)
    key("esc")
    time.sleep(0.12)
    key("esc")
    M.holds("and can be stopped", bool(p.watch.wait(since, "task", 5)))
    for name, trouble in (("no-money", Trouble(402, {"error": {"message": "Insufficient credits", "code": 402}})), ("broken", Trouble(500, {"error": {"message": "Internal error"}}))):
        p.ai.plays[f"{name} please"] = lambda s, n, trouble=trouble: trouble
        since = p.asks(f"{name} please", wait=False)["at"]
        end = p.watch.wait(since, "task", 60)
        M.holds(f"{name}: it says so", bool(end) and end[1]["result"] == "fail" and bool(end[1]["text"]), end and end[1])
        see(f"ai-{name}", 0.8)
        close_pages(p)
    p.ai.gone()
    p.ai.plays["are you there?"] = lambda s, n: 'done "Yes."'
    since = p.asks("are you there?", wait=False)["at"]
    end = p.watch.wait(since, "task", 90)
    M.holds("gone: it says so", bool(end) and end[1]["result"] == "fail" and bool(end[1]["text"]), end and end[1])
    see("ai-gone", 0.8)
    p.ai.start()
    since = time.monotonic()
    press(MORE["retry"][1], 5)
    end = p.watch.wait(since, "task", 40)
    M.holds("it is back, Try again works", bool(end) and end[1]["result"] == "done", end and end[1])


def close_pages(p: Person) -> None:
    """The page about the AI may have opened: put it away, as with "Not now"."""
    if find(WORDS["ai"].other[1][1]):
        press(WORDS["ai"].other[1][1], 3)
        time.sleep(0.5)


@part
def twice_and_out(p: Person) -> None:
    M.step("Opened twice, ended from outside")
    core = pid_of("")
    if bar_window():
        p.closes_bar()
    M.run("open", M.APP, must=False)
    M.holds("opened once more: its bar comes", bool(until(bar_window, 5)))
    see("opened-again", 0.8)
    M.run("open", "-n", M.APP, must=False)
    time.sleep(5)
    cores = [pid for pid, words in M.processes().items() if not words.startswith(("-m", "watch"))]
    M.holds("there is only one Khubin", cores == [core], (core, cores))
    for how in ("quit", "term", "icon", "kill"):
        if how == "quit":
            for it in NSRunningApplication.runningApplicationsWithBundleIdentifier_(OURS):      # what the Activity Monitor and the end of the session say
                if it.processIdentifier() == pid_of(""):
                    print("     asked to quit:", it.terminate())
        elif how == "icon":
            icon = next((t for t in things(pid_of("khubin.ui")) if t["role"] == "AXMenuBarItem"), None)
            if icon:
                click(icon["x"] + icon["w"] / 2, icon["y"] + icon["h"] / 2)
                time.sleep(0.5)
                press(MORE["quit"][1], 4)
        else:
            M.run("kill", "-9" if how == "kill" else "-15", pid_of(""))
        t = time.monotonic()
        gone = until(lambda: not {k: v for k, v in M.processes().items() if "watch" not in v}, 15, 0.1)
        M.holds(f"ended from outside ({how}): everything of ours leaves", bool(gone), f"{time.monotonic() - t:.1f} s {list(M.processes().values()) if not gone else ''}")
        M.run("open", M.APP, must=False)
        begun = time.monotonic()
        Person.ui = 0
        ready = until(lambda: pid_of("khubin.ui") and bar_window(), 30, 0.1)
        print(f"     started again: the bar is there after {time.monotonic() - begun:.1f} s")
        M.holds("started again it knows us, and only the bar comes", bool(ready))
        time.sleep(3)
        p.watch.start()
        time.sleep(1.5)
    see("started-again", 0)
    M.holds("and a request works, without asking for anything again", simple(p, "write works after the new start"))


@part
def dark_display(p: Person) -> None:
    M.step("The display sleeps")
    M.run("pmset", "displaysleepnow", must=False)
    time.sleep(8)
    print("     asleep:", bool(Q.CGDisplayIsAsleep(Q.CGMainDisplayID())))
    M.run("caffeinate", "-u", "-t", "2", must=False, seconds=10)
    time.sleep(3)
    see("display-awake", 0)
    M.holds("after it a request works", simple(p, "write works after the sleep"))


def usage() -> dict[str, tuple[float, int]]:
    """Of each process of ours and its web pages: seconds of processor time, MB."""
    out = {}
    names = M.processes()
    for line in M.run("ps", "-axo", "pid=,time=,rss=,comm=").splitlines():
        pid, used, rss, name = line.split(None, 3)
        if int(pid) in names or "WebKit" in name:
            minutes, seconds = used.rsplit(":", 1)
            hours, minutes = minutes.rpartition(":")[::2]
            out[f"{names.get(int(pid), name.rsplit('/', 1)[-1])} {pid}"] = (int(hours or 0) * 3600 + int(minutes) * 60 + float(seconds), int(rss) // 1024)
    return out


def resting(p: Person, minutes: float) -> None:
    M.step(f"At rest for {minutes:g} minutes")
    quit_app("TextEdit")
    if bar_window():
        p.closes_bar()
    time.sleep(10)
    first, t = usage(), time.monotonic()
    while time.monotonic() - t < minutes * 60:
        time.sleep(min(60, minutes * 60))
        print(f"     after {(time.monotonic() - t) / 60:.0f} min: {sum(mb for _, mb in usage().values())} MB", flush=True)
    last, took = usage(), time.monotonic() - t
    share = {k: (round((last[k][0] - first[k][0]) / took * 100, 2), first[k][1], last[k][1]) for k in last if k in first}
    for k, (cpu, was, now) in share.items():
        print(f"     {cpu:5.2f} % of one processor, {was} -> {now} MB  {k}")
    whole = round(sum(cpu for cpu, _, _ in share.values()), 2)
    grown = sum(now - was for _, was, now in share.values())
    measured["rest"] = {"minutes": minutes, "cpu_percent": whole, "mb": sum(now for _, _, now in share.values()), "grown_mb": grown}
    M.holds("the same processes as before", set(first) == set(last), set(first) ^ set(last) or "")
    M.holds("at rest it hardly uses the processor", whole < 6, f"{whole} %")
    M.holds("and does not grow", grown < 60, f"{grown} MB more")
    ms = p.opens_bar()
    M.holds("the bar comes as before", ms is not None, f"{ms} ms")
    M.holds("and a request works", simple(p, "write works after the rest"))


def main() -> int:
    words = sys.argv[1:]
    rest = float(words.pop(words.index("--rest") + 1)) if "--rest" in words else 0
    words = [w for w in words if w != "--rest"]
    file, M.out, only = Path(words[0]).resolve(), Path(words[1]).resolve(), words[2:]
    M.out.mkdir(parents=True, exist_ok=True)
    print(f"macOS {M.run('sw_vers', '-productVersion')}, {os.cpu_count()} processors")
    install(file)
    p = Person()
    for f in [first_start, *(f for f in PARTS if not only or f.__name__ in only), *([lambda p: resting(p, rest)] if rest else [])]:
        try:
            f(p)
        except Exception:
            name = getattr(f, "__name__", "rest")
            print(traceback.format_exc())
            M.holds(f"{name} could be tried to its end", False)
            see(f"broken-off-{name}", 0)
    print("==> measured:", json.dumps(measured, ensure_ascii=False))
    for log in LOG.parent.glob("*.log*"):
        M.run("cp", log, M.out)
    print(f"==> {'All well' if not M.wrong else 'WRONG: ' + '; '.join(M.wrong)}")
    sys.stdout.flush()
    os._exit(1 if M.wrong else 0)


if __name__ == "__main__":
    main()
