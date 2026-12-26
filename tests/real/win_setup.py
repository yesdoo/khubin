"""Does with the installer for Windows what people do: install it, start it, update it while it runs, remove it. In both languages, with pictures,
and as a person whose name has Thai letters and a space.

    python tests/real/win_setup.py dist/Khubin-Setup.exe --out out [--older FILE] [--without-webview]

--older: another version, over which the first one is then installed. --without-webview: take WebView2 away first (Windows Server 2022 lets one),
to see that the installer brings it back. Only for GitHub's machines: it changes the PATH, makes an account and removes Khubin with its settings.
Needs Pillow."""
from __future__ import annotations

import argparse
import ctypes
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import winreg
from ctypes import wintypes as w
from pathlib import Path

from PIL import ImageGrab

LOCAL, ROAMING = Path(os.environ["LOCALAPPDATA"]), Path(os.environ["APPDATA"])
APP = LOCAL / "Programs/Khubin"
MENU = ROAMING / "Microsoft/Windows/Start Menu/Programs"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
QUIET = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART")
SOMCHAI = "สมชาย ใจดี"
PUBLIC = Path(os.environ["PUBLIC"], "khubin-test")                    # where the other person may read and write

user, kernel, advapi = (ctypes.WinDLL(n, use_last_error=True) for n in ("user32", "kernel32", "advapi32"))
EACH = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user.SendMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPWSTR]
kernel.OpenMutexW.restype, kernel.OpenMutexW.argtypes = w.HANDLE, [w.DWORD, w.BOOL, w.LPCWSTR]
kernel.CloseHandle.argtypes = [w.HANDLE]


# ------------------------------------------------------------------ hands and eyes


def windows(parent: int = 0) -> list[tuple[int, str, str]]:
    """(window, class, title) of all that can be seen, or of what is in one."""
    found = []

    @EACH
    def each(h, _):
        if user.IsWindowVisible(h):
            cls, title = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(1024)
            user.GetClassNameW(h, cls, 256)
            user.SendMessageW(h, 0xD, 1024, title) if parent else user.GetWindowTextW(h, title, 1024)
            found.append((h, cls.value, title.value))
        return True
    user.EnumChildWindows(parent, each, 0) if parent else user.EnumWindows(each, 0)
    return found


def until(what, seconds: float, why: str):
    """What `what` returns as soon as it is something."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if got := what():
            return got
        time.sleep(0.05)
    raise AssertionError(f"not within {seconds:g} s: {why}")


def button(*names: str) -> tuple[int, int] | None:
    """(window, button) whose name begins so, in a window of Setup or in one of its questions."""
    for h, cls, whose in windows():
        if cls in ("TWizardForm", "#32770", "TUninstallProgressForm") and any(n in whose for n in ("Khubin", "คู่บิน", "Uninstall", "การถอนการติดตั้ง")):
            for b, kind, title in windows(h):
                if "BUTTON" in kind.upper() and title.replace("&", "").startswith(names) and user.IsWindowEnabled(b):
                    return h, b
    return None


def press(*names: str, seconds: float = 90, picture: str = "") -> None:
    window, b = until(lambda: button(*names), seconds, f"a button {names[0]}; there is {windows()}")
    if picture:
        time.sleep(0.7)
        shot(picture)
    user.PostMessageW(b, 0xF5, 0, 0)                                  # BM_CLICK
    until(lambda: not user.IsWindow(b) or not user.IsWindowVisible(b) or button(*names) != (window, b), 10, f"{names[0]} has done something")


def key(*codes: int) -> None:
    for c in codes:
        user.keybd_event(c, 0, 0, 0)
    for c in reversed(codes):
        user.keybd_event(c, 0, 2, 0)


def shot(name: str) -> None:
    ImageGrab.grab().save(OUT / f"{name}.png")


def clear_the_screen() -> None:
    """windows-11-arm: the first sign-in lies over everything, and the Start menu is open after it. Everywhere: the window of GitHub's agent."""
    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Windows\OOBE") as k:
        winreg.SetValueEx(k, "DisablePrivacyExperience", 0, winreg.REG_DWORD, 1)
    if sys.getwindowsversion().product_type == 1:                    # 1: no server. There GitHub's agent opens a terminal with wsl.exe every 90 seconds:
        stub = str(Path(os.environ["SystemRoot"], "System32/systray.exe"))                   # now a small program that leaves at once is started instead
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\wsl.exe") as k:
            winreg.SetValueEx(k, "Debugger", 0, winreg.REG_SZ, stub)
    ended = [run("taskkill", "/F", "/IM", name).returncode == 0 for name in ("UserOOBEBroker.exe", "WWAHost.exe", "wsl.exe")]
    if any(ended[:2]):
        time.sleep(4)
        key(0x1B)
    for h, cls, title in windows():
        if cls in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"):
            user.ShowWindowAsync(h, 6)                                # minimised
    for title in ("Performance Options", "System Properties"):       # the first one belongs to the second
        for h, _, t in windows():
            if t == title:
                user.PostMessageW(h, 0x10, 0, 0)                      # WM_CLOSE
        time.sleep(1)
    shot("0-screen")


def alive() -> bool:
    if h := kernel.OpenMutexW(0x100000, False, r"Local\Khubin.Alive"):
        kernel.CloseHandle(h)
    return bool(h)


class Consoles(threading.Thread):
    """Notices black windows, also those that are there only for a moment."""

    def __init__(self):
        super().__init__(daemon=True)
        self.before, self.seen, self.over = {h for h, *_ in windows()}, {}, threading.Event()

    def run(self):
        while not self.over.wait(0.004):
            for h, cls, title in windows():
                if h not in self.before and cls in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"):
                    self.seen[h] = title

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.over.set()
        self.join()


# ------------------------------------------------------------------ Khubin


def run(*command, seconds: float = 180, **kw) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in command], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=seconds, **kw)


def install(setup: Path, *options: str) -> float:
    began, log = time.monotonic(), OUT / "setup.log"
    # Not run(): a Khubin that Setup starts would keep the pipe open
    code = subprocess.run([str(setup), *(options or QUIET), f"/LOG={log}"], timeout=300).returncode
    assert code == 0, f"Setup ended with {code}\n" + "\n".join(log.read_text("utf-8-sig", "replace").splitlines()[-40:])
    return time.monotonic() - began


def remove() -> None:
    assert subprocess.run([str(APP / "unins000.exe"), *QUIET], timeout=120).returncode == 0
    until(lambda: not APP.exists(), 30, "the folder has gone")        # the uninstaller ends in a copy of itself


def nothing_is_left() -> None:
    data, began = LOCAL / "Khubin", time.monotonic()
    while data.exists() and time.monotonic() - began < 40:
        time.sleep(0.1)
    say(f"its data have gone {time.monotonic() - began:.1f} s after the program")
    if data.exists():
        ask = "Get-CimInstance Win32_Process | Where-Object CommandLine -like '*Khubin*' | ForEach-Object { \"$($_.CreationDate) $($_.ProcessId) $($_.CommandLine)\" }"
        raise AssertionError("\n".join(["still there:", *(str(p) for p in list(data.rglob("*"))[:40]), run("powershell", "-NoProfile", "-Command", ask).stdout[:3000]]))
    assert not ours_in_path() and not entry() and not list(MENU.glob("*Khubin*"))


def persons_path() -> str:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return winreg.QueryValueEx(k, "Path")[0]
    except FileNotFoundError:
        return ""


def ours_in_path() -> int:
    return persons_path().lower().split(";").count(str(APP / "bin").lower())


def entry() -> dict:
    """What the list of programs in the settings of Windows says."""
    uninstall = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, uninstall) as all_:
        for i in range(winreg.QueryInfoKey(all_)[0]):
            with winreg.OpenKey(all_, winreg.EnumKey(all_, i)) as k:
                values = {n: v for n, v, _ in (winreg.EnumValue(k, j) for j in range(winreg.QueryInfoKey(k)[1]))}
                if str(APP).lower() in str(values.get("UninstallString", "")).lower():
                    return values
    return {}


def journal() -> str:
    log = LOCAL / "Khubin/Logs/khubin.log"
    return log.read_text("utf-8", "replace") if log.exists() else ""


def starts() -> int:
    """How often Khubin itself has started."""
    return journal().count(" starting on win")


def wait_until_ended(seconds: float) -> None:
    """Whatever Khubin was started here: end it as the installer does it when nobody listens."""
    subprocess.run([str(APP / "khubinw.exe"), "quit"], timeout=30)
    end = time.monotonic() + seconds
    while alive() and time.monotonic() < end:
        time.sleep(0.1)
    if alive():
        kernel.OpenEventW.restype = w.HANDLE
        event = kernel.OpenEventW(2, False, r"Local\Khubin.Leave")
        kernel.SetEvent(w.HANDLE(event))
        until(lambda: not alive(), 10, "every process of Khubin has ended")
        kernel.CloseHandle(event)


# ------------------------------------------------------------------ what people do


def with_eyes_in_english():
    """Every page, as somebody sees it on an English Windows; and "Start Khubin" at the end."""
    for name in ("Khubin", "คู่บิน (Khubin)"):
        assert not (MENU / f"{name}.lnk").exists()
    p = subprocess.Popen([str(O.setup), "/LANG=en"])
    press("Install", picture="en-1-before")
    time.sleep(1.5)
    shot("en-2-installing")
    until(lambda: button("Finish"), 180, "the last page")
    before = starts()
    with Consoles() as black:
        press("Finish", picture="en-3-finished")
        assert p.wait(30) == 0
        until(lambda: starts() > before, 20, "Start Khubin has started it")
        time.sleep(4)
        shot("en-4-started")
    assert not black.seen, black.seen
    assert (MENU / "Khubin.lnk").exists()
    say(f"entry: {entry().get('DisplayName')} {entry().get('DisplayVersion')}, {entry().get('EstimatedSize', 0) / 1024:.0f} MB")
    wait_until_ended(3)


def remove_with_eyes(everything: bool, picture: str):
    (ROAMING / "Khubin").mkdir(exist_ok=True)
    (ROAMING / "Khubin/settings.json").write_text("{}")
    run("cmdkey", "/generic:Khubin/test", "/user:x", "/pass:x")
    run("cmdkey", "/generic:KhubinsNeighbour", "/user:x", "/pass:x")
    subprocess.Popen([str(APP / "unins000.exe")])
    press("Yes", picture=f"{picture}-1-sure")                         # Windows writes these buttons, in its own language
    press("Yes" if everything else "No", picture=f"{picture}-2-settings")
    press("OK", "ตกลง", picture=f"{picture}-3-gone")
    until(lambda: not APP.exists(), 30, "the folder has gone")
    said = run("cmdkey", "/list").stdout
    assert (ROAMING / "Khubin").exists() is not everything
    assert ("Khubin/test" in said) is not everything, said
    assert "KhubinsNeighbour" in said
    nothing_is_left()


def in_thai():
    subprocess.Popen([str(O.setup), "/LANG=th"])
    press("ติดตั้ง", picture="th-1-before")
    time.sleep(1.5)
    shot("th-2-installing")
    until(lambda: button("เสร็จสิ้น", "เสร็จ"), 180, "the last page")
    shot("th-3-finished")
    for h, cls, _ in windows():
        if cls == "TWizardForm":
            for box, kind, title in windows(h):
                if "ListBox" in kind:                                 # the tick at "start": this time without
                    user.PostMessageW(box, 0x100, 0x20, 0), user.PostMessageW(box, 0x101, 0x20, 0)
    press("เสร็จสิ้น", "เสร็จ")
    assert (MENU / "คู่บิน (Khubin).lnk").exists()
    say(f"entry: {entry().get('DisplayName')}")


def silently():
    before = persons_path()
    seconds = install(O.setup)
    files = [p for p in APP.rglob("*") if p.is_file()]
    say(f"installed in {seconds:.1f} s; the installer has {O.setup.stat().st_size / 1e6:.1f} MB, on the disk {len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.0f} MB")
    assert not starts(), "silently nothing is started"
    assert ours_in_path() == 1 and persons_path().startswith(before)
    told = "$i = (New-Object -ComObject Shell.Application).Namespace($env:MENU).ParseName('Khubin.lnk'); $i.ExtendedProperty('System.AppUserModel.ID')"
    assert (got := run("powershell", "-NoProfile", "-Command", told, env={**os.environ, "MENU": str(MENU)})).stdout.strip() == "KhubinDesktop.Khubin", got


def on_the_command_line():
    """In a new terminal, which has the new PATH."""
    env = {**os.environ, "PATH": os.environ["PATH"] + ";" + persons_path()}
    for shell in (("cmd", "/c"), ("powershell", "-NoProfile", "-Command")):
        r = run(*shell, "khubin --version", env=env)
        assert r.returncode == 0 and r.stdout.startswith("Khubin "), r
    r = run("cmd", "/c", "khubin สวัสดี", env=env)
    say(f"khubin สวัสดี: {r.returncode}, {(r.stdout + r.stderr).strip().splitlines()[-1:]}")
    assert r.returncode in (1, 3)                                     # nobody is there who could hear it
    began = time.monotonic()
    subprocess.run([str(APP / "bin/khubin.exe"), "background"], timeout=20, check=True)
    say(f"khubin background gives the terminal back after {time.monotonic() - began:.2f} s")
    wait_until_ended(3)


def everything_works():
    """check.py in both programs. Nothing is written into the folder of the program, and no black window comes."""
    before = {p for p in APP.rglob("*")}
    r = run(APP / "bin/khubin.exe", "-m", "khubin.check")
    print(r.stdout + r.stderr, flush=True)
    with Consoles() as black:
        w_ = subprocess.run([str(APP / "khubinw.exe"), "-m", "khubin.check", "--out", str(OUT / "check.txt")], timeout=180)
    print((OUT / "check.txt").read_text("utf-8"), flush=True)
    assert r.returncode == w_.returncode == 0
    assert not black.seen, black.seen
    assert {p for p in APP.rglob("*")} == before


def seconds_to_start():
    for what in (("--version",), ("-m", "khubin.check", "child")):
        times = []
        for _ in range(5):
            began = time.perf_counter()
            run(APP / "bin/khubin.exe", *what)
            times.append(time.perf_counter() - began)
        say(f"khubin {' '.join(what)}: {', '.join(f'{t * 1000:.0f}' for t in times)} ms")


def from_the_start_menu():
    before = starts()
    key(0x5B)                                                         # the Windows key
    time.sleep(2)
    for c in "khubin":
        key(ord(c.upper()))
        time.sleep(0.15)
    time.sleep(4)
    shot("start-1-menu")
    began = time.monotonic()
    key(0x0D)
    until(lambda: starts() > before, 20, "Khubin has been started")
    say(f"it runs {time.monotonic() - began:.2f} s after Enter")
    time.sleep(5)
    shot("start-2-started")
    say("its log:\n" + journal()[-1500:])
    wait_until_ended(3)


def update_while_it_runs():
    """A helper of ours that hears nothing is ended; a program of the same name that belongs to somebody else is not."""
    theirs = OUT / "another company"
    theirs.mkdir()
    shutil.copy(Path(os.environ["SystemRoot"], "System32/curl.exe"), theirs / "khubinw.exe")
    other = subprocess.Popen([str(theirs / "khubinw.exe"), "--silent", "--retry", "900", "--retry-delay", "1", "--retry-connrefused", "http://127.0.0.1:9/"])
    ours = [subprocess.Popen([str(APP / "khubinw.exe"), "-m", "khubin.check", "sleep", "600"]) for _ in range(3)]
    (APP / "lib/left_over.py").write_text("")
    time.sleep(3)
    before = starts()
    assert alive() and all(p.poll() is None for p in ours) and other.poll() is None
    say(f"an update over a Khubin that does not listen took {install(O.setup, '/SILENT', '/UPDATE=1'):.1f} s")
    assert all(p.wait(2) is not None for p in ours) and other.poll() is None
    assert not (APP / "lib/left_over.py").exists() and ours_in_path() == 1
    until(lambda: starts() > before, 20, "it has come back after the update")
    time.sleep(5)
    before, left = starts(), journal().count(" leaving")
    say(f"an update over the whole Khubin took {install(O.setup, '/SILENT', '/UPDATE=1'):.1f} s")
    assert journal().count(" leaving") == left + 1, "it was not asked, or did not listen"
    until(lambda: starts() > before, 20, "it has come back after the second update")
    wait_until_ended(3)
    other.kill()
    other.wait()
    assert run(APP / "bin/khubin.exe", "--version").returncode == 0


def an_older_one_first():
    install(O.older)
    before = run(APP / "bin/khubin.exe", "--version").stdout.strip()
    install(O.setup)
    after = run(APP / "bin/khubin.exe", "--version").stdout.strip()
    say(f"{before} became {after}; the list of programs says {entry()['DisplayVersion']}")
    assert before != after and entry()["DisplayVersion"] == after.split()[1]


def remove_silently():
    for folder in (LOCAL / "Khubin/models", LOCAL / "Khubin/Cache", ROAMING / "Khubin"):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "x").write_text("x")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN) as k:
        winreg.SetValueEx(k, "Khubin", 0, winreg.REG_SZ, "x")
    subprocess.run([str(APP / "bin/khubin.exe")], timeout=20, check=True)
    time.sleep(8)
    assert alive()
    remove()
    assert not alive()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as k:
        try:
            raise AssertionError(f"it would still start with Windows: {winreg.QueryValueEx(k, 'Khubin')}")
        except FileNotFoundError:
            pass
    nothing_is_left()
    assert (ROAMING / "Khubin/x").exists()
    shutil.rmtree(ROAMING / "Khubin")


def webview_comes_back():
    base = Path(os.environ["ProgramFiles(x86)"], "Microsoft/EdgeWebView/Application")
    for setup in base.glob("*/Installer/setup.exe"):
        r = run(setup, "--uninstall", "--msedgewebview", "--system-level", "--verbose-logging", "--force-uninstall")
        say(f"WebView2 {setup.parents[1].name} taken away: {r.returncode}")
    assert not there(), there()
    say(f"with fetching WebView2 it took {install(O.setup):.1f} s; now there is {there()}")
    assert there()


def there() -> str:
    for root, view in ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY), (winreg.HKEY_CURRENT_USER, 0)):
        try:
            with winreg.OpenKey(root, r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", 0, winreg.KEY_READ | view) as k:
                if (v := winreg.QueryValueEx(k, "pv")[0]) not in ("", "0.0.0.0"):
                    return v
        except FileNotFoundError:
            pass
    return ""


# ------------------------------------------------------------------ another person


class Startup(ctypes.Structure):                                      # STARTUPINFOW
    _fields_ = [("size", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR), ("numbers", w.DWORD * 7), ("flags", w.DWORD),
                ("show", w.WORD), ("more", w.WORD), ("bytes", ctypes.c_void_p), ("stdin", w.HANDLE), ("stdout", w.HANDLE), ("stderr", w.HANDLE)]


class Started(ctypes.Structure):                                      # PROCESS_INFORMATION
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


def as_somchai(password: str, command: str, seconds: float = 240) -> int:
    how, it = Startup(flags=1), Started()                             # STARTF_USESHOWWINDOW, hidden
    how.size = ctypes.sizeof(how)
    line = ctypes.create_unicode_buffer(command)
    if not advapi.CreateProcessWithLogonW(SOMCHAI, ".", password, 1, None, line, 0, None, str(PUBLIC), ctypes.byref(how), ctypes.byref(it)):       # 1: with their folders
        raise ctypes.WinError(ctypes.get_last_error())
    code = w.DWORD()
    waited = kernel.WaitForSingleObject(w.HANDLE(it.process), int(seconds * 1000))
    kernel.GetExitCodeProcess(w.HANDLE(it.process), ctypes.byref(code))
    assert waited == 0, f"not finished after {seconds} s: {command}"
    return code.value


def as_a_person_with_a_thai_name():
    """An ordinary account without administrator rights, whose folder is C:\\Users\\สมชาย ใจดี."""
    shutil.rmtree(PUBLIC, ignore_errors=True)
    PUBLIC.mkdir()
    shutil.copy(O.setup, PUBLIC / "Setup.exe")
    password = secrets.token_urlsafe(12) + "aA1!"
    run("net", "user", SOMCHAI, "/delete")
    r = run("net", "user", SOMCHAI, password, "/add", "/y")
    assert r.returncode == 0, r.stderr.replace(password, "…")
    lines = ["@echo off", "chcp 65001 > nul", "whoami /groups | findstr /c:\"S-1-16-\" > %1",
             f"Setup.exe {' '.join(QUIET)} /LOG=setup.log", "echo Setup ended with %errorlevel% >> %1",
             'set "K=%LOCALAPPDATA%\\Programs\\Khubin"', '"%K%\\bin\\khubin.exe" --version >> %1 2>&1', '"%K%\\bin\\khubin.exe" -m khubin.check >> %1 2>&1',
             "echo the check ended with %errorlevel% >> %1", "reg query HKCU\\Environment /v Path >> %1",
             'dir /b "%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs" >> %1',
             'start "" /wait "%K%\\unins000.exe" ' + " ".join(QUIET), "ping -n 6 127.0.0.1 > nul",
             'if exist "%K%" (echo THE FOLDER IS STILL THERE >> %1 && dir /s /b "%K%" >> %1) else (echo removed >> %1)']
    (PUBLIC / "somchai.cmd").write_text("\r\n".join(lines) + "\r\n", "utf-8", newline="")
    try:
        as_somchai(password, f'cmd.exe /c "{PUBLIC / "somchai.cmd"}" said.txt')
        said = (PUBLIC / "said.txt").read_text("utf-8", "replace")
    finally:
        run("net", "user", SOMCHAI, "/delete")
    print(said, flush=True)
    assert "Setup ended with 0" in said and "the check ended with 0" in said and "removed" in said and "STILL THERE" not in said and SOMCHAI in said


# ------------------------------------------------------------------


def say(text: str) -> None:
    print(f"        {text}", flush=True)


def main() -> int:
    failed = 0
    clear_the_screen()
    parts = [(webview_comes_back, remove)] if O.without_webview else []
    parts += [with_eyes_in_english, ("remove, but keep the settings", lambda: remove_with_eyes(False, "en-remove")), in_thai,
              ("remove with everything", lambda: remove_with_eyes(True, "th-remove")), silently, on_the_command_line, everything_works, seconds_to_start, from_the_start_menu,
              update_while_it_runs, *([an_older_one_first] if O.older else []), remove_silently, as_a_person_with_a_thai_name]
    for part in parts:
        name, *steps = (part[0], part[1]) if isinstance(part, tuple) and isinstance(part[0], str) else (part[0].__name__, *part) if isinstance(part, tuple) else (part.__name__, part)
        print(f"--- {name}", flush=True)
        began = time.monotonic()
        try:
            for step in steps:
                step()
            print(f"ok      {name} ({time.monotonic() - began:.0f} s)", flush=True)
        except Exception:
            failed += 1
            shot(f"FAILED-{name}")
            print(f"FAILED  {name}\n{traceback.format_exc()}", flush=True)
            for h, cls, _ in windows():                               # so that the next part can begin
                if cls in ("TWizardForm", "TUninstallProgressForm"):
                    pid = w.DWORD()
                    user.GetWindowThreadProcessId(h, ctypes.byref(pid))
                    run("taskkill", "/F", "/T", "/PID", pid.value)
    print(f"{failed} of {len(parts)} parts have failed", flush=True)
    return failed


if __name__ == "__main__":
    if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
        sys.exit("This installs, changes and removes things: only on a computer that is thrown away. Then set KHUBIN_REAL_DESKTOP=yes")
    ap = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    ap.add_argument("setup", type=lambda p: Path(p).resolve())
    ap.add_argument("--out", type=lambda p: Path(p).resolve(), required=True)
    ap.add_argument("--older", type=lambda p: Path(p).resolve())
    ap.add_argument("--without-webview", action="store_true")
    O = ap.parse_args()
    OUT = O.out
    OUT.mkdir(parents=True, exist_ok=True)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
