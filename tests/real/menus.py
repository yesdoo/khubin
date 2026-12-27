"""A risky step in an open menu, and a person who says yes to it with the mouse: the whole Khubin on a real desktop, with a real menu of the system.

    KHUBIN_REAL_DESKTOP=yes python -m tests.real.menus [folder for pictures] [part ...]

The program below closes its menu as soon as somebody clicks elsewhere, so also on our card. Its entry has to be chosen all the same, once, and for
the row that stood on the card."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "menus-pictures").resolve()
GO = "Go ahead"
failed: list[str] = []


def check(what: str, good: Any, more: Any = "") -> None:
    print(f"{'PASS' if good else 'FAIL'}  {what}   {more}", flush=True)
    if not good:
        failed.append(what)


def until(seconds: float, what: Callable[[], Any]) -> Any:
    end = time.monotonic() + seconds
    while not (got := what()) and time.monotonic() < end:
        time.sleep(0.02)
    return got


# ---------------------------------------------------------------- the person


def grab() -> Any:
    from PIL import ImageGrab
    return ImageGrab.grab().convert("RGB")


def click(x: float, y: float) -> None:
    """Another process moves there and clicks, as a mouse does."""
    x, y = round(x), round(y)
    if sys.platform == "win32":
        from . import win_desk as d
        d.mouse(x - 9, y - 5)
        time.sleep(0.15)
        d.mouse(x, y)
        time.sleep(0.1)
        d.mouse(x, y, d.LEFT_DOWN)
        time.sleep(0.07)
        d.mouse(x, y, d.LEFT_UP)
    elif sys.platform == "darwin":
        subprocess.run([sys.executable, str(ROOT / "tests/real/mac/hand.py")], input=f"move\nclick {x} {y}\n", text=True, timeout=10, stdout=subprocess.DEVNULL)
    else:
        subprocess.run([sys.executable, str(ROOT / "tests/driver/linux/person.py"), f"goto:{x - 9},{y - 5}", "sleep:150", f"goto:{x},{y}", "sleep:100", "button:1"], timeout=10)


def the_yes() -> tuple[int, int] | None:
    """The middle of the button for yes, the only large thing in our orange."""
    import numpy as np
    a = np.asarray(grab()).astype(int)
    k = a.shape[1] / screen()[0]
    orange = (abs(a - (0xFF, 0x7A, 0x1A)).max(axis=2) < 40)
    rows = np.flatnonzero(orange.sum(axis=1) > 60 * k)
    if len(rows) < 12 * k:
        return None
    y = int(np.median(rows))
    across = np.flatnonzero(orange[y])
    return round(float(np.median(across)) / k), round(y / k)


def screen() -> tuple[int, int]:
    """As the mouse counts."""
    if sys.platform == "darwin":
        import Quartz as Q
        r = Q.CGDisplayBounds(Q.CGMainDisplayID())
        return round(r.size.width), round(r.size.height)
    return grab().size


# ---------------------------------------------------------------- the program and its menu


def entry(program: "Program", name: str) -> tuple[int, int]:
    """Where this entry of the open menu is."""
    if (program.last("menu") or {}).get("menu") == "closed":
        raise LookupError("the menu has closed by itself: another window has come")
    if sys.platform == "win32":
        import ctypes as C
        from ctypes import wintypes as W
        u = C.windll.user32
        u.FindWindowW.restype = u.SendMessageW.restype = C.c_void_p
        h = until(3, lambda: u.FindWindowW("#32768", None))
        menu, r = u.SendMessageW(C.c_void_p(h), 0x1E1, None, None), W.RECT()                 # MN_GETHMENU
        u.GetMenuItemRect(None, C.c_void_p(menu), program.entries.index(name), C.byref(r))
        return (r.left + r.right) // 2, (r.top + r.bottom) // 2
    if sys.platform == "darwin":
        x, y = until(3, lambda: program.last("menu", "opens"))["at"]
        return x + 50, y + 5 + 22 * program.entries.index(name) + 11
    return tuple(until(3, lambda: program.last("menu", "open"))["where"][name])


class Program:
    entries = ["Open", "Rename", "Delete for good"]

    def __init__(self, home: Path):
        self.log, self.wishes = home / "program.log", home / "wishes"
        self.log.write_text("")
        self.wishes.write_text("")
        command, flags = ["/usr/bin/python3" if sys.platform.startswith("linux") else sys.executable], {"creationflags": 0x8000000} if sys.platform == "win32" else {}
        if sys.platform == "darwin":                    # our own program is a Python too, and macOS leaves all of its windows out of our pictures
            from .mac.core import test_program
            command, flags = [test_program()], {"env": {**os.environ, "PYTHONHOME": sys.base_prefix}}
        self.process = subprocess.Popen([*command, str(ROOT / "tests/real/menu_program.py"), str(self.log), str(self.wishes)], stdin=subprocess.DEVNULL, **flags)
        there = until(20, lambda: next((m for m in self.said() if "place" in m), None))
        self.place, self.high = there["place"], there["row"]
        self.since = 0.0

    def said(self) -> list[dict]:
        return [json.loads(line) for line in self.log.read_text().splitlines(keepends=True) if line.endswith("\n")]

    def last(self, key: str, value: Any = None) -> dict | None:
        return next((m for m in reversed(self.said()) if key in m and value in (None, m[key]) and m["t"] >= self.since), None)

    def chosen(self) -> list[tuple[str, str]]:
        return [(m["chosen"], m["row"]) for m in self.said() if "chosen" in m and m["t"] >= self.since]

    def row(self, n: int) -> tuple[int, int]:
        return self.place[0] + 4 * self.high, self.place[1] + self.high * n + self.high // 2

    def row_in(self, k: "Khubin", _text: str, n: int) -> str:
        """Where this row is in the picture of the AI."""
        return k.picture(self.row(n))

    def entry_in(self, k: "Khubin", _text: str) -> str:
        return k.picture(entry(self, "Delete for good"))

    def wish(self, line: str, wait: bool = True) -> None:
        with open(self.wishes, "a") as f:
            f.write(line + "\n")
        wait and until(3, lambda: any(m.get("did") == line for m in self.said()))


class Folder:
    """Three files in the file manager of the system: Files, Finder or the Explorer."""
    names = ("a-1041.txt", "b-1042.txt", "c-1043.txt")

    def __init__(self) -> None:
        self.path = Path.home() / "khubin-menus"
        self.path.mkdir(exist_ok=True)
        for name in self.names:
            (self.path / name).write_text(name)
        self.since = 0.0
        subprocess.Popen(["nautilus", "--new-window", str(self.path)] if sys.platform.startswith("linux") else ["open", str(self.path)] if sys.platform == "darwin" else
                         ["explorer", str(self.path)])
        time.sleep(8)
        if sys.platform == "win32":                     # started from here it stays behind what was in front
            import ctypes as C
            from ctypes import wintypes as W
            C.windll.user32.FindWindowW.restype, r = C.c_void_p, W.RECT()
            C.windll.user32.GetWindowRect(C.c_void_p(C.windll.user32.FindWindowW("CabinetWClass", None)), C.byref(r))
            click(r.left + (r.right - r.left) * 0.55, r.bottom - 60)
            time.sleep(1)

    def last(self, _key: str, _value: Any = None) -> None:
        return None

    def chosen(self) -> list[str]:
        return [name for name in self.names if not (self.path / name).exists()]

    def _named(self, text: str, right: Callable[[str], bool]) -> str:
        found = [(name, x, y) for name, x, y in re.findall(r'"([^"]*)"[^"\n]*? (\d+) (\d+)$', text, re.M) if right(name)]
        if not found:
            raise LookupError(f"not to be found in: {text}")
        return f"{found[0][1]} {found[0][2]}"

    def row_in(self, _k: "Khubin", text: str, n: int) -> str:
        return self._named(text, lambda name: name.startswith(self.names[n][:-4]))

    def entry_in(self, _k: "Khubin", text: str) -> str:
        return self._named(text, lambda name: name in ("Move to Trash", "Move to Bin", "Delete"))


# ---------------------------------------------------------------- the AI: it opens the menu again and again, as a real one does


BRAIN = '''
import json, os, sys, time
sys.path.insert(0, {root!r})
from khubin.core.brain import ScriptedBrain
from pathlib import Path

HOME = Path({home!r})

class Brain(ScriptedBrain):
    def __init__(self, system, model="standard", *, on_usage=None):
        super().__init__(self.answer_to, first_delay=0.4, per_line=0.05)

    async def ask(self, text, pictures=()):
        if pictures:
            (HOME / "picture.jpg").write_bytes(pictures[-1])
        (HOME / "asking").write_text(json.dumps([text, time.time()]), "utf-8")
        (HOME / "asking").replace(HOME / "asked")
        async for line in super().ask(text, pictures):
            yield line

    def answer_to(self, text):
        until = time.time() + 20                # the test writes the answer: it knows where the menu is
        while not (HOME / "answer").exists() and time.time() < until:
            time.sleep(0.02)
        answer = (HOME / "answer").read_text("utf-8")
        (HOME / "answer").unlink()
        return answer
'''


class Khubin:
    def __init__(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="kb", dir=None if sys.platform == "win32" else "/tmp"))
        (self.home / "config").mkdir(mode=0o700)
        (self.home / "config/settings.json").write_text(json.dumps({"language": "en", "first": {"agreed": 1, "past": [], "done": True}, "fetch_speech": False, "updates": False, "listen_on_open": False}))
        (self.home / "config/brain.py").write_text(BRAIN.format(root=str(ROOT), home=str(self.home)))
        os.environ["KHUBIN_HOME"] = str(self.home)
        flags = {"creationflags": 0x8000000} if sys.platform == "win32" else {}
        self.process = subprocess.Popen([sys.executable, "-m", "khubin"], cwd=ROOT, stdin=subprocess.DEVNULL, **flags)
        from khubin.cli import Line
        self.events: list[tuple[float, str, dict]] = []

        def line() -> Any:
            try:
                return Line()
            except Exception:
                return None
        self.line = until(60, line)
        until(60, lambda: self.line.ask("status")["ready"])
        watch = Line(None)
        watch.ask("watch")
        threading.Thread(target=lambda: [self.events.append((time.time(), e, p)) for e, p in watch.events()], daemon=True).start()

    def of(self, event: str, since: float) -> list[tuple[float, dict]]:
        return [(at, p) for at, e, p in self.events if e == event and at >= since]

    def picture(self, at: tuple[int, int]) -> str:
        from PIL import Image
        w = Image.open(self.home / "picture.jpg").width / screen()[0]
        return f"{round(at[0] * w)} {round(at[1] * w)}"


def play(k: Khubin, p: Any, name: str, row: int, on_card: Callable[[int], None] = lambda n: None, after_yes: Callable[[int], None] = lambda n: None, most: int = 3, verb: str = "right") -> dict:
    """A request from its first word to its end. on_card: what happens while the person reads the nth card; after_yes: right after their click."""
    p.since = since = time.time()
    k.line.ask("submit", text=f"delete invoice {name}")
    cards, clicks, state, asked, blind = [], [], "open", 0.0, 0
    while time.time() - since < 60 and not k.of("task", since):
        if (new := (k.home / "asked")).exists() and (at := json.loads(new.read_text("utf-8")))[1] > max(asked, since):
            text, asked = at
            print("   told:", [s for s in text.splitlines() if "RESULT" in s or "->" in s or "changed" in s or "menu" in s.lower()][:8], flush=True)
            try:
                if p.chosen() or len(cards) >= most:
                    answer = 'done "finished"\n'
                elif state == "open":
                    answer, state = f'{verb} {p.row_in(k, text, row)} "{name}"\nwait 1200\nlook\n', "choose"
                else:
                    answer, state = f'!click {p.entry_in(k, text)} "Delete for good" "Deletes {name}"\nlook\n', "open"
            except LookupError as e:                    # a list or a menu that is still coming
                blind += 1
                print("  ", blind, repr(str(e)), flush=True)
                if blind > 8:
                    raise
                state = "open" if "by itself" in str(e) else state
                answer = "wait 600\nlook\n" if state == "choose" else "key escape\nwait 600\nlook\n"
            (k.home / "part").write_text(answer, "utf-8")
            (k.home / "part").replace(k.home / "answer")
        shown = k.of("confirm", since)
        if len(shown) > len(cards):
            cards.append(shown[-1][1])
            time.sleep(0.8)
            grab().save(OUT / f"{name}-card-{len(cards)}.png")
            on_card(len(cards))
            for n in range(1, 6):
                if not (yes := until(4, the_yes)):
                    break
                print(f"   card {len(cards)}, click {n} at {yes}; the menu: {(p.last('menu') or {}).get('menu')}", flush=True)
                t = time.time()
                click(*yes)
                if until(1.5, lambda: [1 for _at, s in k.of("state", t) if s["state"] != "confirm"]):
                    after_yes(len(cards))
                    clicks.append(n)
                    print(f"   it counts after {time.time() - t:.2f} s; the menu: {(p.last('menu') or {}).get('menu')}", flush=True)
                    break
                print(f"   it does not count; the menu: {(p.last('menu') or {}).get('menu')}", flush=True)
        time.sleep(0.02)
    time.sleep(0.5)
    steps = [(a["verb"], a["ok"], a["err"]) for _t, a in k.of("action", since)]
    end = (k.of("task", since) or [(0, {"result": "never"})])[-1][1]
    grab().save(OUT / f"{name}-end.png")
    print(f"   {name}: cards {len(cards)}, clicks {clicks}, chosen {p.chosen()}, steps {steps}, end {end['result']}, {time.time() - since:.1f} s", flush=True)
    return {"cards": cards, "clicks": clicks, "chosen": p.chosen(), "steps": steps, "end": end}


def yes_once(k: Khubin, p: Program) -> None:
    got = play(k, p, "1042", 1)
    check("one yes, one click, and it is done", got["chosen"] == [("Delete for good", "Invoice 1042  Baan Rim Nam")] and len(got["cards"]) == 1 and got["clicks"] == [1], got["clicks"])


def a_button_with_a_menu(k: Khubin, p: Program) -> None:
    got = play(k, p, "all", 6, verb="click")
    check("the same for a menu below a button", got["chosen"] == [("Delete for good", "all")] and len(got["cards"]) == 1 and got["clicks"] == [1], got["steps"])


def refused(k: Khubin, p: Program, what: str, on_card: str = "", on_close: str = "") -> None:
    """Something has changed since the card was shown: nothing is chosen with that yes."""
    p.wish('rows[:] = ["Invoice 1041  Suan Mali", "Invoice 1042  Baan Rim Nam", "Invoice 1043  Khao Hom", "Invoice 1044  Doi Chang"]')
    p.wish(f'state.update(at=None, also=[], entries=ENTRIES, on_close={on_close!r})')
    got = play(k, p, "1042", 1, on_card=lambda n: on_card and p.wish(on_card, wait=False), most=1)
    check(what, not got["chosen"] and len(got["cards"]) == 1 and ("click", False, "menu_gone") in got["steps"], got["steps"])
    p.wish("state.update(entries=ENTRIES)")


def another_row_has_come(k: Khubin, p: Program) -> None:
    refused(k, p, "a new row above: the yes is not for that one", on_close='rows.insert(0, "Invoice 1040  Rai Cha")')


def two_rows_have_changed_places(k: Khubin, p: Program) -> None:
    refused(k, p, "two rows have changed places", on_close="rows[1], rows[2] = rows[2], rows[1]")


def a_menu_that_looks_almost_the_same(k: Khubin, p: Program) -> None:
    refused(k, p, "another entry in the menu", on_close='state["entries"] = ["Open", "Rename all", "Delete for good"]')


def more_is_marked(k: Khubin, p: Program) -> None:
    refused(k, p, "one more row is marked", on_close='state["also"] = [3]')


def an_amount_has_changed(k: Khubin, p: Program) -> None:
    refused(k, p, "one digit in another row", on_close='rows[0] = "Invoice 1041  Suan Mall"')


def what_lies_over_the_card(k: Khubin, p: Program) -> None:
    """GNOME's calendar opens over our card and is no window. A click in it is no yes, although our button is below it."""
    if not sys.platform.startswith("linux"):
        return
    p.wish('rows[:] = ["Invoice 1041  Suan Mali", "Invoice 1042  Baan Rim Nam"]')
    seen = []

    def calendar(_n: int) -> None:
        yes, clock = the_yes(), (screen()[0] // 2, 12)
        click(*clock)                                   # this one only closes the menu
        time.sleep(0.5)
        click(*clock)
        time.sleep(1)
        grab().save(OUT / "calendar.png")
        since = time.time()
        click(*yes)
        time.sleep(1)
        seen.append([s["state"] for _at, s in k.of("state", since)])
        click(*clock)
        time.sleep(1)
    got = play(k, p, "1042", 1, on_card=calendar, most=1)
    check("a click in something of the system above our card is no yes", seen == [[]] and len(got["cards"]) == 1, (seen, got["steps"]))


def the_file_manager(k: Khubin, p: Program) -> None:
    p.process.kill()                                    # it lies in front of the folder
    got = play(k, f := Folder(), "b-1042", 1)
    check("in the file manager too, and only this file", got["chosen"] == [f.names[1]] and len(got["cards"]) == 1 and got["clicks"] == [1], got["steps"])


PARTS = (yes_once, a_button_with_a_menu, another_row_has_come, two_rows_have_changed_places, more_is_marked, an_amount_has_changed, the_file_manager, the_file_manager, the_file_manager)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    k = Khubin()
    p = Program(k.home)
    time.sleep(1)
    try:
        for part in PARTS:
            if len(sys.argv) < 3 or part.__name__ in sys.argv[2:]:
                print(f"== {part.__name__}", flush=True)
                part(k, p)
    finally:
        grab().save(OUT / "at-the-end.png")
        p.process.kill()
        subprocess.run([sys.executable, "-m", "khubin", "quit"], cwd=ROOT, timeout=30)
        until(8, lambda: k.process.poll() is not None)
        for f in [*k.home.rglob("*.log"), *k.home.glob("scene*.png")]:
            (OUT / f.name).write_bytes(f.read_bytes())
    print("failed:", failed or "nothing", flush=True)
    return bool(failed)


if __name__ == "__main__":
    raise SystemExit(main())
