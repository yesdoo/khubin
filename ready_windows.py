"""Makes the screen of one of GitHub's Windows machines fit for tests, and says what the machine is like.

    python tools/ci/ready_windows.py --out out [--size 1920x1080] [--scale 150]

As they come, the console of the runner lies over most of a screen of 1024x768. On windows-11-arm, until GitHub's images of late December
2026 have arrived, the first sign-in is not over either: "Choose privacy settings" covers everything, the Start menu is open below it (so
that nobody can bring a window to the front), and every 90 seconds a terminal of `wsl.exe --update` comes up for a minute.

Ends with 75 when something still lies in the middle of the screen. No package is needed. Never run this on somebody's own PC.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import subprocess
import sys
import time
import winreg
from ctypes import wintypes as w
from dataclasses import asdict, dataclass
from pathlib import Path

BLOCKED = 75
SHELL = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}        # the desktop and the taskbar
SCALES = (100, 125, 150, 175, 200, 225, 250, 300, 350, 400, 450, 500)
WEBVIEW2 = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"

user = ctypes.WinDLL("user32", use_last_error=True)
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
advapi = ctypes.WinDLL("advapi32", use_last_error=True)
dwm = ctypes.WinDLL("dwmapi")

EACH = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
for library, name, result, arguments in (
        (user, "EnumWindows", w.BOOL, [EACH, w.LPARAM]), (user, "IsWindowVisible", w.BOOL, [w.HWND]), (user, "IsIconic", w.BOOL, [w.HWND]),
        (user, "GetClassNameW", ctypes.c_int, [w.HWND, w.LPWSTR, ctypes.c_int]), (user, "GetWindowTextW", ctypes.c_int, [w.HWND, w.LPWSTR, ctypes.c_int]),
        (user, "GetWindowRect", w.BOOL, [w.HWND, ctypes.POINTER(w.RECT)]), (user, "GetWindowThreadProcessId", w.DWORD, [w.HWND, ctypes.POINTER(w.DWORD)]),
        (user, "ShowWindowAsync", w.BOOL, [w.HWND, ctypes.c_int]), (user, "PostMessageW", w.BOOL, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]),
        (user, "FindWindowW", w.HWND, [w.LPCWSTR, w.LPCWSTR]), (user, "WindowFromPoint", w.HWND, [w.POINT]), (user, "GetAncestor", w.HWND, [w.HWND, w.UINT]),
        (user, "GetForegroundWindow", w.HWND, []), (user, "GetSystemMetrics", ctypes.c_int, [ctypes.c_int]), (user, "GetDpiForSystem", w.UINT, []),
        (user, "SetProcessDpiAwarenessContext", w.BOOL, [ctypes.c_void_p]), (user, "keybd_event", None, [w.BYTE, w.BYTE, w.DWORD, ctypes.c_size_t]),
        (user, "GetProcessWindowStation", w.HANDLE, []), (user, "GetThreadDesktop", w.HANDLE, [w.DWORD]), (user, "OpenInputDesktop", w.HANDLE, [w.DWORD, w.BOOL, w.DWORD]),
        (user, "GetUserObjectInformationW", w.BOOL, [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD)]),
        (user, "EnumDisplaySettingsW", w.BOOL, [w.LPCWSTR, w.DWORD, ctypes.c_void_p]),
        (user, "ChangeDisplaySettingsExW", w.LONG, [w.LPCWSTR, ctypes.c_void_p, w.HWND, w.DWORD, ctypes.c_void_p]),
        (user, "GetDisplayConfigBufferSizes", w.LONG, [w.UINT, ctypes.POINTER(w.UINT), ctypes.POINTER(w.UINT)]),
        (user, "QueryDisplayConfig", w.LONG, [w.UINT, ctypes.POINTER(w.UINT), ctypes.c_void_p, ctypes.POINTER(w.UINT), ctypes.c_void_p, ctypes.c_void_p]),
        (user, "DisplayConfigGetDeviceInfo", w.LONG, [ctypes.c_void_p]), (user, "DisplayConfigSetDeviceInfo", w.LONG, [ctypes.c_void_p]),
        (kernel, "OpenProcess", w.HANDLE, [w.DWORD, w.BOOL, w.DWORD]), (kernel, "GetCurrentProcess", w.HANDLE, []), (kernel, "CloseHandle", w.BOOL, [w.HANDLE]),
        (kernel, "QueryFullProcessImageNameW", w.BOOL, [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]), (kernel, "GetCurrentThreadId", w.DWORD, []),
        (kernel, "ProcessIdToSessionId", w.BOOL, [w.DWORD, ctypes.POINTER(w.DWORD)]),
        (advapi, "OpenProcessToken", w.BOOL, [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]),
        (advapi, "GetTokenInformation", w.BOOL, [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD)]),
        (advapi, "GetSidSubAuthorityCount", ctypes.POINTER(ctypes.c_ubyte), [ctypes.c_void_p]),
        (advapi, "GetSidSubAuthority", ctypes.POINTER(w.DWORD), [ctypes.c_void_p, w.DWORD]),
        (dwm, "DwmGetWindowAttribute", ctypes.c_long, [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD])):
    call = getattr(library, name)
    call.restype, call.argtypes = result, arguments


# ------------------------------------------------------------------ windows


@dataclass
class Window:
    handle: int
    cls: str
    title: str
    program: str
    rect: tuple[int, int, int, int]


def program(window: int) -> str:
    pid, size, name = w.DWORD(), w.DWORD(512), ctypes.create_unicode_buffer(512)
    user.GetWindowThreadProcessId(window, ctypes.byref(pid))
    process = kernel.OpenProcess(0x1000, False, pid.value)                       # PROCESS_QUERY_LIMITED_INFORMATION
    if process:
        kernel.QueryFullProcessImageNameW(process, 0, name, ctypes.byref(size))
        kernel.CloseHandle(process)
    return name.value.rsplit("\\", 1)[-1]


def hidden(window: int) -> bool:
    """Cloaked: Windows calls it visible and does not draw it, like the Start menu while it is closed."""
    value = ctypes.c_int()
    return dwm.DwmGetWindowAttribute(window, 14, ctypes.byref(value), 4) == 0 and value.value != 0


def look(window: int) -> Window:
    cls, title, r = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256), w.RECT()
    user.GetClassNameW(window, cls, 256)
    user.GetWindowTextW(window, title, 256)
    user.GetWindowRect(window, ctypes.byref(r))
    return Window(window, cls.value, title.value, program(window), (r.left, r.top, r.right, r.bottom))


def on_screen() -> list[Window]:
    """What a person sees, from front to back, without the desktop and the taskbar."""
    found: list[int] = []

    @EACH
    def each(window, _):
        if user.IsWindowVisible(window) and not user.IsIconic(window) and not hidden(window):
            found.append(window)
        return True
    user.EnumWindows(each, 0)
    seen = [look(window) for window in found]
    return [x for x in seen if x.cls not in SHELL and x.rect[2] - x.rect[0] > 1 and x.rect[3] - x.rect[1] > 1]


def at(x: int, y: int) -> Window:
    return look(user.GetAncestor(user.WindowFromPoint(w.POINT(x, y)), 2) or 0)          # 2: GA_ROOT


# ------------------------------------------------------------------ clearing it


def write(root: int, path: str, name: str, value: int | str, view: int = 0) -> None:
    try:
        with winreg.CreateKeyEx(root, path, 0, winreg.KEY_SET_VALUE | view) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ, value)
    except OSError as e:
        print(f"::warning::registry, {path}: {e}")


def read(root: int, path: str, name: str) -> int | str | None:
    try:
        with winreg.OpenKey(root, path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def finish_first_sign_in() -> bool:
    """windows-11-arm: was it still going on? The ways are Electron's and AmyJeanes's (runner-images 14069 and 14264); on the other machines
    they change nothing."""
    write(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Windows\OOBE", "DisablePrivacyExperience", 1)
    write(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\UserProfileEngagement", "ScoobeSystemSettingEnabled", 0)
    if sys.getwindowsversion().product_type == 1:                                # 1: no server
        # The runner's agent asks wsl.exe something every half minute, and that starts the update again. From now on a small program that
        # leaves at once is started in its place. Not for jobs that need WSL.
        stub = str(Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "systray.exe"))
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            write(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\wsl.exe", "Debugger", stub, view)
    ended = {name: subprocess.run(["taskkill", "/F", "/IM", name], capture_output=True, stdin=subprocess.DEVNULL).returncode == 0
             for name in ("UserOOBEBroker.exe", "WWAHost.exe", "wsl.exe")}
    return ended["UserOOBEBroker.exe"] or ended["WWAHost.exe"]                   # taskkill says 128 when there is no such program


def no_signposts() -> None:
    """windows-2025: two files that only lead to Python in Microsoft's shop. When several programs start them at once, no program from that
    folder starts any more and the job hangs until its limit (runner-images 15598, 26 December 2026)."""
    for name in ("python.exe", "python3.exe"):
        try:
            Path(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WindowsApps", name).unlink(missing_ok=True)
        except OSError as e:
            print(f"::warning::{name} in WindowsApps stays: {e}")


def start_menu_open() -> bool:
    start = user.FindWindowW("Windows.UI.Core.CoreWindow", "Start")
    return bool(start and user.IsWindowVisible(start) and not hidden(start))


def close_start_menu() -> bool:
    if not start_menu_open():
        return False
    user.keybd_event(0x1B, 0, 0, 0)                                              # Escape. Ending its program would upset what Windows counts as covered
    user.keybd_event(0x1B, 0, 2, 0)
    time.sleep(1)
    return True


def clear() -> list[str]:
    done = []
    for _ in range(4):                                                           # behind one dialog there may be another
        if close_start_menu():
            done.append("closed: Start menu")
        left = on_screen()
        if not left:
            break
        for x in left:
            if x.cls == "#32770":
                user.PostMessageW(x.handle, 0x10, 0, 0)                          # a dialog: WM_CLOSE
            else:
                user.ShowWindowAsync(x.handle, 6)                                # SW_MINIMIZE; the console of the runner must live on
            done.append(f"{'closed' if x.cls == '#32770' else 'minimised'}: {x.program} [{x.cls}] {x.title[:60]!r}")
        time.sleep(1.5)
    return done


# ------------------------------------------------------------------ size and scaling


class Mode(ctypes.Structure):                                                    # DEVMODEW, 220 bytes
    _fields_ = [("device", w.WCHAR * 32), ("spec", w.WORD), ("driver", w.WORD), ("size", w.WORD), ("extra", w.WORD), ("fields", w.DWORD),
                ("position", w.LONG * 2), ("orientation", w.DWORD), ("fixed", w.DWORD), ("five", ctypes.c_short * 5), ("form", w.WCHAR * 32),
                ("logpixels", w.WORD), ("bits", w.DWORD), ("width", w.DWORD), ("height", w.DWORD), ("flags", w.DWORD), ("hertz", w.DWORD), ("rest", w.DWORD * 8)]


def modes() -> list[tuple[int, int]]:
    found, i, m = set(), 0, Mode()
    m.size = ctypes.sizeof(Mode)
    while user.EnumDisplaySettingsW(None, i, ctypes.byref(m)):
        found.add((m.width, m.height))
        i += 1
    return sorted(found)


def resize(width: int, height: int) -> int:
    """0 when it worked. For this session only. `Set-DisplayResolution` does the same, but only on servers."""
    m = Mode()
    m.size = ctypes.sizeof(Mode)
    user.EnumDisplaySettingsW(None, 0xFFFFFFFF, ctypes.byref(m))                 # ENUM_CURRENT_SETTINGS
    m.width, m.height, m.fields = width, height, 0x80000 | 0x100000              # DM_PELSWIDTH | DM_PELSHEIGHT
    return user.ChangeDisplaySettingsExW(None, ctypes.byref(m), None, 0, None)


class Scaling(ctypes.Structure):
    """What Settings > Display > Scale uses. Not documented; found out by https://github.com/lihas/windows-DPI-scaling-sample ."""
    _fields_ = [("kind", ctypes.c_int32), ("size", w.UINT), ("adapter", w.DWORD * 2), ("source", w.UINT), ("a", ctypes.c_int32), ("b", ctypes.c_int32), ("c", ctypes.c_int32)]


def scaling(want: int | None = None) -> dict:
    """The scaling of the first screen, and which there are; with `want` it is changed first, without signing out."""
    paths, others = w.UINT(), w.UINT()
    if user.GetDisplayConfigBufferSizes(2, ctypes.byref(paths), ctypes.byref(others)) or not paths.value:           # 2: QDC_ONLY_ACTIVE_PATHS
        return {"error": "no path to a screen"}
    path, other = ctypes.create_string_buffer(72 * paths.value), ctypes.create_string_buffer(64 * others.value)
    if user.QueryDisplayConfig(2, ctypes.byref(paths), path, ctypes.byref(others), other, None):
        return {"error": "QueryDisplayConfig"}
    first = ctypes.cast(path, ctypes.POINTER(w.DWORD * 3)).contents              # DISPLAYCONFIG_PATH_SOURCE_INFO: adapter (8 bytes), id

    def ask() -> Scaling | None:
        s = Scaling(-3, 32, (w.DWORD * 2)(first[0], first[1]), first[2])
        return s if user.DisplayConfigGetDeviceInfo(ctypes.byref(s)) == 0 else None
    s = ask()
    if s is None:
        return {"error": "this Windows does not answer"}
    usual = -s.a                                                                 # a: lowest, b: now, c: highest, in steps from the recommended one
    if want is not None and want in SCALES:
        change = Scaling(-4, 24, (w.DWORD * 2)(first[0], first[1]), first[2], SCALES.index(want) - usual)
        user.DisplayConfigSetDeviceInfo(ctypes.byref(change))
        time.sleep(3)
        s = ask() or s
    return {"now": SCALES[usual + s.b], "offers": list(SCALES[:usual + s.c + 1])}


# ------------------------------------------------------------------ what the machine is like


def named(handle: int) -> str:
    text, size = ctypes.create_unicode_buffer(256), w.DWORD()
    return text.value if user.GetUserObjectInformationW(handle, 2, text, ctypes.sizeof(text), ctypes.byref(size)) else ""      # 2: UOI_NAME


def rights() -> dict[str, int | str]:
    """level "high": administrator, so nothing on this screen can refuse us; that is not how people's PCs are. account 500: the built-in
    administrator. token 1: Windows holds no second, smaller set of rights ready for this account; 2: it does."""
    token, size, found = w.HANDLE(), w.DWORD(), {}
    advapi.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token))                                                # 8: TOKEN_QUERY
    for name, what in (("level", 25), ("account", 1)):                           # TokenIntegrityLevel, TokenUser: both begin with the place of a SID
        advapi.GetTokenInformation(token, what, None, 0, ctypes.byref(size))
        box = ctypes.create_string_buffer(size.value or 128)
        if advapi.GetTokenInformation(token, what, box, len(box), ctypes.byref(size)):
            sid = ctypes.cast(box, ctypes.POINTER(ctypes.c_void_p))[0]
            found[name] = advapi.GetSidSubAuthority(sid, advapi.GetSidSubAuthorityCount(sid)[0] - 1)[0]
    kind = w.DWORD()
    if advapi.GetTokenInformation(token, 18, ctypes.byref(kind), 4, ctypes.byref(size)):                                       # 18: TokenElevationType
        found["token"] = kind.value
    level = found.get("level", 0)
    return found | {"level": {0x1000: "low", 0x2000: "medium", 0x3000: "high", 0x4000: "system"}.get(level, hex(level))}


def facts() -> dict:
    version, policy = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System"
    session = w.DWORD()
    kernel.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
    entry = user.OpenInputDesktop(0, False, 0x0101)                             # DESKTOP_READOBJECTS | DESKTOP_SWITCHDESKTOP
    return {"windows": f"{read(winreg.HKEY_LOCAL_MACHINE, version, 'ProductName')} {read(winreg.HKEY_LOCAL_MACHINE, version, 'DisplayVersion')}",
            "build": f"{sys.getwindowsversion().build}.{read(winreg.HKEY_LOCAL_MACHINE, version, 'UBR')}", "arch": platform.machine(),
            "image": " ".join(filter(None, map(os.environ.get, ("ImageOS", "ImageVersion")))), "session": session.value,
            "station": named(user.GetProcessWindowStation()), "desktop": named(user.GetThreadDesktop(kernel.GetCurrentThreadId())),
            "input_desktop": named(entry) if entry else None, "rights": rights(),
            "uac": {n: read(winreg.HKEY_LOCAL_MACHINE, policy, n) for n in ("EnableLUA", "ConsentPromptBehaviorAdmin", "PromptOnSecureDesktop")},
            "webview2": read(winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{WEBVIEW2}", "pv") or read(winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\{WEBVIEW2}", "pv"),
            "screen": [user.GetSystemMetrics(0), user.GetSystemMetrics(1)], "offers": [f"{a}x{b}" for a, b in modes()], "scaling": scaling()}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", type=Path, default=Path("out"))
    p.add_argument("--size", default="", help="for instance 1920x1080")
    p.add_argument("--scale", type=int, help="100, 125, 150 ...")
    a = p.parse_args()
    if os.environ.get("CI") != "true":
        raise SystemExit("Only for machines that are thrown away after the job: it changes Windows and closes what is open.")
    user.SetProcessDpiAwarenessContext(-4)                                       # per monitor, version 2: else Windows tells us sizes that are not true
    a.out.mkdir(parents=True, exist_ok=True)
    found = facts() | {"in_the_way": [asdict(x) for x in on_screen()]}
    if finish_first_sign_in():                                                   # a moment later the Start menu opens where the page was
        end = time.monotonic() + 10
        while not start_menu_open() and time.monotonic() < end:
            time.sleep(0.25)
        time.sleep(1)                                                            # it glides in, and hears Escape only afterwards
    no_signposts()
    # For the ears: the images of Windows Server refuse the microphone to everybody
    write(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone", "Value", "Allow")
    found["cleared"] = clear()
    if a.size:
        width, height = map(int, a.size.split("x"))
        found["resize"] = resize(width, height)
        time.sleep(2)
    if a.scale:
        found["scaling_now"] = scaling(a.scale)
    found["screen_now"] = [user.GetSystemMetrics(0), user.GetSystemMetrics(1)]
    if a.size and found["screen_now"] != [width, height]:
        print(f"::warning::the screen stays at {found['screen_now']}: this machine offers {found['offers']}")
    middle = at(found["screen_now"][0] // 2, found["screen_now"][1] // 2)
    found["in_the_middle"] = asdict(middle)
    Path(a.out, "machine.json").write_text(json.dumps(found, indent=1), "utf-8")
    print(json.dumps(found, indent=1))
    if page := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(page, "a", encoding="utf-8") as f:
            f.write(f"### {found['windows']} ({found['build']})\n```json\n{json.dumps(found, indent=1)}\n```\n")
    if found["input_desktop"] is None or found["input_desktop"] not in ("", found["desktop"]):          # "": it has not told its name
        print(f"::error::the job is on the desktop {found['desktop']!r}, the mouse and the keyboard on {found['input_desktop']!r}")
        return BLOCKED
    if middle.handle and middle.cls not in SHELL | {"#32769"}:                    # #32769: the desktop itself, where no shell is running
        print(f"::error::something still lies on the screen: {middle}")
        return BLOCKED
    return 0


if __name__ == "__main__":
    sys.exit(main())
