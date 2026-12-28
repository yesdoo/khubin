"""The whole Khubin on a real Windows, as `python -m khubin` starts it: core, driver, bar and ears, with an AI that reads its answers from a script,
and the `khubin` command from another process. And what stays behind when it ends, in every way in which it can end.

    set KHUBIN_REAL_DESKTOP=yes
    python tools/fetch_webview2.py
    python -m tests.real.win_whole [--without-webview2]

--without-webview2 also takes the runtime out of the registry for a moment. That needs an administrator, and a computer that is thrown away.
"""
from __future__ import annotations

import ctypes as C
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

from khubin.host import win
from khubin.host.win_api import Api
from khubin.ui.system import Rect
from khubin.ui.win import front, pixels
from khubin.ui.win import win32 as w

from . import win_desk as d
from .win_desk import INK, check, colour, note, picture, screen, shape_of, shown, until

HOME = Path(tempfile.mkdtemp(prefix="khubin-"))
QUIET = 0x8000000                                       # CREATE_NO_WINDOW
PROGRAM = [sys.executable, "-m", "khubin"]
BRAIN = '''
from khubin.core.brain import ScriptedBrain

def answer(text):
    if "draw" in text:
        return 'say "This is the place"\\ncircle 300 500 70 "ตรงนี้"\\nwait 2500\\ndone "drawn"\\n'
    return 'say "Hello"\\ndone "Hello from the script"\\n'

class Brain(ScriptedBrain):
    def __init__(self, system, model="standard", *, on_usage=None):
        super().__init__(answer, first_delay=0.3, per_line=0.1)
'''
k = Api("""
ntdll     NtSuspendProcess i h
kernel32  GenerateConsoleCtrlEvent b uu
user32    SendMessageTimeoutW l huwluup
user32    FindWindowExW h hhss
""")


def khubin(*words: str, seconds: float = 30) -> tuple[int, str]:
    """The command, as somebody types it: (code, what it says)."""
    r = subprocess.run([sys.executable, "-m", "khubin", *words], stdin=subprocess.DEVNULL, capture_output=True, timeout=seconds, creationflags=QUIET)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace").strip()


def status() -> dict:
    code, said = khubin("status")
    return {line.split(None, 1)[0]: json.loads(line.split(None, 1)[1]) for line in said.splitlines()} if code == 0 else {}


def settings() -> dict:
    try:
        return json.loads((HOME / "config/settings.json").read_text("utf-8"))
    except OSError:
        return {}


def log() -> str:
    try:
        return (HOME / "state/khubin.log").read_text("utf-8")
    except OSError:
        return ""


def windows_of(pids: set[int], kind: str = "Khubin") -> list[int]:
    out, h, name, its = [], d.more.GetTopWindow(None), C.create_unicode_buffer(256), C.c_uint32()
    while h:
        w.GetWindowThreadProcessId(h, C.byref(its))
        w.GetClassNameW(h, name, 256)
        if its.value in pids and name.value == kind:
            out.append(h)
        h = w.GetWindow(h, w.GW_HWNDNEXT)
    return out


class Running:
    """A Khubin that was started without a console, as from the Start menu."""

    def __init__(self, *words: str, flags: int = QUIET):
        self.start = time.monotonic()
        self.process = subprocess.Popen([*PROGRAM, *words], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        creationflags=flags)

    def ready(self) -> bool:
        return bool(until(60, lambda: self.process.poll() is not None or status().get("ready")) and self.process.poll() is None)

    def family(self) -> dict[int, str]:
        return {**d.below(self.process.pid), self.process.pid: "core"}

    def helper(self, name: str) -> int:
        import psutil
        for p in d.below(self.process.pid):
            try:
                if f"khubin.{name}" in psutil.Process(p).cmdline():
                    return p
            except psutil.Error:
                pass
        return 0

    def bar(self) -> Rect | None:
        """The capsule on the screen, when it can be seen."""
        for h in windows_of({self.helper("ui")}):
            r = shape_of(h)
            if shown(h) and 100 < r.w < 600 and r.h < 500 and pixels.alike(colour(r.x + r.w // 2, r.y + 8), INK):
                return r
        return None

    def sees_bar(self, seconds: float = 6) -> bool:
        return bool(until(seconds, self.bar))

    def no_bar(self, seconds: float = 4) -> bool:
        return bool(until(seconds, lambda: not self.bar()))

    def gone(self, family: dict[int, str], what: str, seconds: float = 8) -> None:
        start = time.monotonic()
        good = until(seconds, lambda: not d.alive(family))
        check(f"nothing stays behind after {what}", good, f"{time.monotonic() - start:.1f} s, of {len(family)}: {d.alive(family) or 'nobody'}")


# ---------------------------------------------------------------- the parts


def nobody_is_there() -> None:
    for word in ("show", "status", "quit"):
        code, said = khubin(word)
        check(f"khubin {word} without a Khubin says so", code == 3 and "not running" in said, f"{code}: {said}")


def the_command_line(program: d.Program) -> None:
    r = Running()
    if not check("the whole core starts", r.ready(), f"{time.monotonic() - r.start:.1f} s"):
        print(log(), flush=True)
        return
    check("and shows the bar; the very first page takes some seconds on a new computer", r.sees_bar(20), r.bar())
    note("until the bar is there", f"{time.monotonic() - r.start:.1f} s")
    s = status()
    note("status", s)
    check("all of its parts are alive", all(s["parts"].values()), s["parts"])
    picture("whole-start")
    code, _ = khubin("toggle")
    check("khubin toggle hides it", code == 0 and r.no_bar())
    code, _ = khubin("toggle")
    check("khubin toggle shows it", code == 0 and r.sees_bar())
    khubin("hide")
    check("khubin hide", r.no_bar())
    program.come()
    code, _ = khubin("show")
    check("khubin show, with the keyboard", code == 0 and r.sees_bar() and until(2, lambda: front.in_front() in windows_of({r.helper("ui")})))
    d.write("hello")
    d.press("enter")
    check("what is typed into the bar reaches the AI, and its answer the bar", until(10, lambda: "Hello" in str(status().get("text"))), status().get("text"))
    picture("whole-typed")
    until(10, lambda: status().get("state") == "idle")

    watch = subprocess.Popen([sys.executable, "-m", "khubin", "watch"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=QUIET)
    time.sleep(1.5)
    code, said = khubin("say", "draw", "a", "circle", "ก ไก่")
    drawn = until(12, lambda: d.orange_in(Rect(220, 420, 160, 160)) > 60)
    picture("whole-drawing")
    check("khubin say reaches the AI, and it draws on the screen", code == 0 and drawn, said)
    until(15, lambda: status().get("state") == "idle")
    start = time.monotonic()
    code, said = khubin("quit")
    check("khubin quit", code == 0 and until(8, lambda: r.process.poll() is not None) and r.process.returncode == 0, f"{time.monotonic() - start:.1f} s, {said}")
    try:
        told = watch.communicate(timeout=5)[0].decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        watch.kill()
        told = ""
    check("khubin watch has told what happened, and has ended", "task" in told and "ก ไก่" in told or "drawn" in told, told[-200:])
    check("and then nobody is there any more", khubin("status")[0] == 3)


def every_way_to_end(program: d.Program) -> None:
    def quit_(r: Running) -> None:
        khubin("quit")

    def killed(r: Running) -> None:
        d.end(r.process.pid)

    def end_of_the_session(r: Running) -> None:
        window = windows_of({r.process.pid}, "KhubinCore")[0]
        k.SendMessageTimeoutW(window, 0x16, 1, 0, 2, 200, None)           # WM_ENDSESSION, as at logout and shutdown, or from an installer

    for how, what in ((quit_, "khubin quit"), (killed, "a core that was killed"), (end_of_the_session, "the end of the session")):
        r = Running("background")
        if not check("it starts, also after what was before", r.ready()):
            print(log()[-3000:], flush=True)
            continue
        family = r.family()
        how(r)
        r.gone(family, what)
    r = Running("background", flags=0x200)                                  # CREATE_NEW_PROCESS_GROUP, in our console
    if r.ready():
        family = r.family()
        if k.GenerateConsoleCtrlEvent(1, r.process.pid):
            r.gone(family, "Ctrl+Break in its terminal")
        else:
            note("Ctrl+Break", "this job has no console")
            khubin("quit")


def a_second_one(program: d.Program) -> None:
    r = Running("background")
    r.ready()
    check("in the background there is no bar", not r.bar())
    code, said = khubin("run")
    check("started once more it only shows the bar", code == 0 and r.sees_bar() and r.process.poll() is None, said)
    ui = r.helper("ui")
    browser = d.below(ui)
    d.end(ui)
    check("a bar that has crashed comes back", until(15, lambda: r.helper("ui") not in (0, ui)) and r.sees_bar(15))
    check("and its browser has not stayed", until(8, lambda: not d.alive(browser)), d.alive(browser))
    picture("whole-after-a-crash")
    ui = r.helper("ui")
    browser = d.below(ui)
    handle = d.win_processes.k.OpenProcess(0x800, False, ui)                # PROCESS_SUSPEND_RESUME
    k.NtSuspendProcess(handle)
    d.win_processes.k.CloseHandle(handle)
    start = time.monotonic()
    check("a bar that hangs is replaced", until(40, lambda: r.helper("ui") not in (0, ui)) and r.sees_bar(15), f"{time.monotonic() - start:.0f} s")
    check("and nothing of the one that hung stays", until(8, lambda: not d.alive({ui: "", **browser})), d.alive({ui: "", **browser}))
    khubin("quit")
    until(8, lambda: r.process.poll() is not None)


def the_shortcut(program: d.Program) -> None:
    r = Running("background")
    r.ready()
    program.come()
    d.press("win+shift+j")
    if r.sees_bar(3):
        check("Win+Shift+J opens the bar", True)
        check("ready to type", until(2, lambda: front.in_front() in windows_of({r.helper("ui")})), log().rpartition("on way")[2][:20])
        d.press("win+shift+j")
        check("and closes it", r.no_bar())
    else:
        note("Win+Shift+J opens nothing", "expected with a driver that only stands in")
    khubin("quit")
    until(8, lambda: r.process.poll() is not None)
    if not check("we can take the shortcut ourselves", w.RegisterHotKey(None, 7, w.MOD_WIN | w.MOD_SHIFT, ord("J"))):
        return
    r = Running()
    r.ready()
    check("when another program has Win+Shift+J it is Ctrl+Alt+J", until(8, lambda: settings().get("hotkey") == "ctrl+alt+j"), settings().get("hotkey"))
    r.sees_bar()
    time.sleep(1)
    picture("whole-second-shortcut")
    khubin("quit")
    until(8, lambda: r.process.poll() is not None)
    w.UnregisterHotKey(None, 7)


def boxes() -> list[int]:
    out, h = [], 0
    while h := k.FindWindowExW(None, h or None, "#32770", "Khubin") or 0:
        out.append(h)
    return out


def close_boxes() -> None:
    until(5, lambda: [w.PostMessageW(h, w.WM_CLOSE, 0, 0) for h in boxes()] == [])


def words_in_place_of_a_bar() -> None:
    """Without the loader the ui cannot start: the core tries again, and then it has to say so."""
    loader = Path(win.__file__).resolve().parents[1] / "ui/win/WebView2Loader.dll"
    loader.rename(loader.with_suffix(".away"))
    try:
        r = Running()
        said = until(30, lambda: "ui ended with 1 (4 times" in log())
        time.sleep(1.5)
        picture("whole-no-bar")
        check("a bar that cannot be shown ends in words, look at the picture", said and boxes(), log().count("cannot be loaded"))
        khubin("quit")
        until(8, lambda: r.process.poll() is not None)
    finally:
        loader.with_suffix(".away").rename(loader)
    close_boxes()


def without_webview2() -> None:
    import winreg
    places = []
    for root, path, access in ((winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{win.WEBVIEW2}", winreg.KEY_ALL_ACCESS), (winreg.HKEY_CURRENT_USER, rf"Software\{win.WEBVIEW2}", winreg.KEY_ALL_ACCESS)):
        try:
            key = winreg.OpenKey(root, path, 0, access)
            places.append((key, winreg.QueryValueEx(key, "pv")[0]))
        except OSError:
            pass
    note("WebView2 in the registry", [version for _key, version in places])
    try:
        for version, what in (("", "missing"), ("101.0.1210.39", "too old")):
            for key, _ in places:
                winreg.SetValueEx(key, "pv", 0, winreg.REG_SZ, version)
            code, said = khubin(seconds=60)
            time.sleep(1.5)
            picture(f"whole-webview2-{what.replace(' ', '-')}")
            check(f"a WebView2 that is {what} ends in words, look at the picture", code == 2 and "WebView2" in said and "developer.microsoft.com" in said and len(boxes()) == 1, f"{code}: {said}")
            close_boxes()
        code, said = khubin("doctor")
        check("and the doctor says what to do", code == 1 and "Evergreen Bootstrapper" in said, said)
    finally:
        for key, version in places:
            winreg.SetValueEx(key, "pv", 0, winreg.REG_SZ, version)


def main() -> int:
    os.environ |= {"KHUBIN_HOME": str(HOME), "PYTHONUTF8": "1"}
    (HOME / "config").mkdir(parents=True)
    (HOME / "config/brain.py").write_text(BRAIN, "utf-8")
    (HOME / "config/settings.json").write_text('{"language": "en", "fetch_speech": false, "first": {"agreed": 1, "past": [], "done": true}}', "utf-8")        # not the first start
    d.make_ready()
    program = d.Program()
    check("this is a desktop on which one can work", program.come())
    parts = [nobody_is_there, lambda: the_command_line(program), lambda: every_way_to_end(program), lambda: a_second_one(program), lambda: the_shortcut(program), words_in_place_of_a_bar,
             *([without_webview2] if "--without-webview2" in sys.argv else [])]
    for part in parts:
        try:
            part()
        except Exception:
            check("this part of the test", False, traceback.format_exc())
        subprocess.run([sys.executable, "-m", "khubin", "quit"], capture_output=True, creationflags=QUIET)
        program.come()
    print("\n--- the log of Khubin\n" + log(), flush=True)
    print(f"\n{len(d.failed)} failed" + "".join(f"\n  - {x}" for x in d.failed), flush=True)
    return 1 if d.failed else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
