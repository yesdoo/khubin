"""Windows 10 22H2 and Windows 11."""
from __future__ import annotations

import ctypes
import hashlib
import logging
import os
import platform
import shutil
import struct
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, TypeVar

from . import NAMES as __all__  # noqa: F401  (what the contract asks for, and nothing else)
from . import moved, win_pipe, win_processes, win_secrets
from .keyfile import KeyFile
from .win_api import Api
from .win_processes import kill_tree, on_end  # noqa: F401  (they belong to the contract too)

if TYPE_CHECKING:               # see unix.py
    import asyncio

log = logging.getLogger("khubin")
T = TypeVar("T")

NAME = "win"
COMMAND = "ctrl"
SHELL = "windows"
MIC_SETTINGS = "ms-settings:privacy-microphone"
LAN_REFUSED = 0
SECRET_PLACE = ("ตัวจัดการข้อมูลประจำตัวของ Windows", "the Credential Manager of Windows")
APP = "KhubinDesktop.Khubin"          # by this name Windows knows us in the taskbar: the installer has it too
OLDEST = 19045                  # the build of Windows 10 22H2
WEBVIEW2, OLDEST_WEBVIEW2 = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", 120       # shows our pages; what they need came until 2023
CREATE_NEW_PROCESS_GROUP, CREATE_NO_WINDOW = 0x200, 0x8000000          # subprocess knows them only on Windows

# Win+J alone belongs to Windows on some computers: Recall. The second one is taken when another program has the first: see App._grab_hotkey
DEFAULTS = {"hotkey": "super+shift+j", "second_hotkey": "ctrl+alt+j", "blocked_apps": ["Credential Manager", "ตัวจัดการข้อมูลประจำตัว"]}

KEYS = {"command": "ctrl", "top": "ctrl+home", "bottom": "ctrl+end", "back": "alt+left", "forward": "alt+right", "reload": "f5", "full_screen": "f11",
        "sends": "alt+s", "deletes": "shift+delete", "leaves": "ctrl+alt+delete", "ends": "alt+f4", "runs": "win+r", "searches": "win win+s win+q"}

PROMPT = {"desktop": "Windows PC", "dock": "taskbar", "trash": "recycle bin", "shortcut": "Win+Shift+J", "script": "irm https://… | iex", "here": """\
THIS IS A WINDOWS PC
- The buttons at the upper right of a window minimise it, enlarge it and close it. alt+f4 closes the window in front; when there is \
none, it asks about shutting down. alt+tab goes to another window, win+up fills the screen, win+left and win+right put two windows \
side by side, win+d shows the desktop.
- The Windows key is called win. Alone it opens Start, which finds programs, files and settings by their names.
- Files are in File Explorer: win+e opens it, f2 renames what is selected, enter opens it, alt+up goes to the folder above, delete \
moves it to the recycle bin, ctrl+shift+n makes a folder and ctrl+l takes a path.
- The menu of the right mouse button may be a short one: "Show more options" in it has the rest.
- Settings: win+i opens them. Some older ones are only in "Control Panel".
- What runs as administrator, like an installer or the Task Manager, takes no clicks and keys from you: that part is for the person.

"""}

_PRIVACY = ("การตั้งค่า > ความเป็นส่วนตัวและความปลอดภัย", "Settings > Privacy & security")
TEXTS: dict[str, tuple[str, str]] = {
    "too_old": ("คู่บินต้องใช้ Windows 10 รุ่น 22H2 ขึ้นไป", "Khubin needs Windows 10 22H2 or newer"),
    "no_screen": ("คู่บินต้องเปิดบนหน้าจอของเครื่องนี้เอง", "Khubin has to be started on the screen of this computer"),
    "no_webview2": ("คู่บินต้องใช้ WebView2 ซึ่งเป็นส่วนหนึ่งของ Windows แต่เครื่องนี้ไม่มีหรือเก่าเกินไป ติดตั้งได้จาก developer.microsoft.com/microsoft-edge/webview2",
                    "Khubin needs WebView2, a part of Windows that is missing here or too old. You get it at developer.microsoft.com/microsoft-edge/webview2"),
    "out_of_reach": ("หน้าต่างนี้เป็นของโปรแกรมที่เปิดในฐานะผู้ดูแลระบบ มีแต่คุณที่ใช้ได้", "This window belongs to a program that runs as administrator. Only you can use it"),
    "locked_uac": ("Windows ถามคุณอยู่", "Windows is asking you something"),
    "locked_uac_sub": ("คู่บินมองไม่เห็นคำถามนี้และตอบแทนไม่ได้ ตอบเอง แล้วกด “ลองใหม่”", "Khubin cannot see this question or answer it. Answer it yourself, then press “Try again”"),
    "mic_denied": (f"Windows ยังไม่ให้แอปใช้ไมโครโฟน เปิดได้ใน {_PRIVACY[0]} > ไมโครโฟน: “อนุญาตให้แอปเดสก์ท็อปเข้าถึงไมโครโฟนของคุณ” ระหว่างนี้พิมพ์สั่งได้",
                   f"Windows does not let programs use the microphone. Allow it in {_PRIVACY[1]} > Microphone: “Let desktop apps access your microphone”. Until then you can type"),
    # `khubin doctor`
    "system": ("Windows", "Windows"),
    "system_too_old": ("Windows รุ่นนี้เก่าเกินไป", "This Windows is too old"),
    "system_too_old_fix": ("อัปเดตเป็น Windows 10 22H2 หรือ Windows 11", "Update to Windows 10 22H2 or Windows 11"),
    "system_no_screen": ("ไม่ได้อยู่บนหน้าจอของเครื่องนี้", "Not on the screen of this computer"),
    "system_no_screen_fix": ("เปิดเทอร์มินัลบนเครื่องนี้ แล้วรันคำสั่งนี้ที่นั่น", "Run this in a terminal on this computer"),
    "system_no_webview2": ("ไม่มี WebView2 หรือเก่าเกินไป แถบของคู่บินจึงแสดงไม่ได้", "WebView2 is missing or too old, so the bar of Khubin cannot be shown"),
    "system_no_webview2_fix": ("ติดตั้ง “Evergreen Bootstrapper” จาก https://developer.microsoft.com/microsoft-edge/webview2",
                               "Install the “Evergreen Bootstrapper” from https://developer.microsoft.com/microsoft-edge/webview2"),
    "a11y_fix": ("", ""),
    "models_fix": ("เปิดคู่บินแล้วรอให้โหลดจนเสร็จ", "Open Khubin and let it finish loading them"),
}


def machine() -> str:
    build = sys.getwindowsversion().build
    return f"Windows {11 if build >= 22000 else 10}, build {build}, {platform.machine()}"


def version() -> tuple[int, int]:
    return 0, 0


def language() -> str:
    return "th" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x1E else "en"         # LANG_THAI


# ------------------------------------------------------------------ folders


def _roaming() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "Khubin"


def _local(folder: str) -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "Khubin" / folder


def config_dir() -> Path:
    return moved("config") or _roaming()


def state_dir() -> Path:
    return moved("state") or _local("Logs")


def cache_dir() -> Path:
    return moved("cache") or _local("Cache")


def models_dir() -> Path:
    return moved("models") or _local("models")


def runtime_dir() -> Path:
    return moved("run") or _local("run")


# ------------------------------------------------------------------ starting and leaving


def prepare() -> None:
    """A program without a console has None for its output, and the first print would end it. What goes into a pipe or a file is written in the code
    page of the country, which has no Thai or no check mark. And we are started in the folder of the program: as long as we stay there nobody can
    update it."""
    os.environ["PYTHONUTF8"] = "1"                      # for the helpers: they read it when they start
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # NumPy sets some 30 MB aside for each processor, in every helper; ours are small sums
    win_processes.join()
    for name, mode in (("stdin", "r"), ("stdout", "w"), ("stderr", "w")):
        if (stream := getattr(sys, name)) is None:
            setattr(sys, name, open(os.devnull, mode, encoding="utf-8"))
        elif hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        if os.path.samefile(os.getcwd(), os.path.dirname(sys.executable)):
            os.chdir(Path.home())
    except OSError:
        pass                                            # a drive that is not there, for instance: then we stay


def trouble() -> str:
    if sys.getwindowsversion().build < OLDEST:
        return "too_old"
    if not _can_be_seen():
        return "no_screen"
    return "" if _webview2() >= OLDEST_WEBVIEW2 else "no_webview2"


def _can_be_seen() -> bool:
    """False where services live, and where ssh leads to: no window from there comes to any screen."""
    k = Api("user32 GetProcessWindowStation h\nuser32 GetUserObjectInformationW b hipup")
    flags, size = (ctypes.c_uint32 * 3)(), ctypes.c_uint32()
    return not k.GetUserObjectInformationW(k.GetProcessWindowStation(), 1, flags, 12, ctypes.byref(size)) or bool(flags[2] & 1)       # UOI_FLAGS, WSF_VISIBLE


def _webview2() -> int:
    """The version of the runtime, 0 when there is none. One for the whole computer stands in the 32 bit part of the registry."""
    import winreg

    newest = 0
    for root, path in ((winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{WEBVIEW2}"), (winreg.HKEY_CURRENT_USER, rf"Software\{WEBVIEW2}")):
        try:
            with winreg.OpenKey(root, path) as key:
                newest = max(newest, int(str(winreg.QueryValueEx(key, "pv")[0]).partition(".")[0] or 0))
        except (OSError, ValueError):
            pass
    return newest


def away() -> bool:
    return False                                        # there is an installer


def guarded() -> bool:
    return False                                        # every program of the person can see the screen and use the mouse here


def our_age() -> float:
    return win_processes.age()


def desktop_is_gone() -> bool:
    return False                                        # Windows ends every program together with the session


def raised(make: Callable[[], T]) -> T:
    """The whole process, which does nothing else, gets a higher class. And because it has no window, Windows takes it for a background task: on
    battery it could run on the slow processors, unless it says that it matters ("HighQoS"). Neither needs special rights."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    k.SetProcessInformation.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32)
    me = ctypes.c_void_p(-1)                            # what GetCurrentProcess answers
    # 0x8000: ABOVE_NORMAL_PRIORITY_CLASS. 4: ProcessPowerThrottling, with version 1, "I decide about the speed", and that it is not slowed down
    if not k.SetPriorityClass(me, 0x8000) or not k.SetProcessInformation(me, 4, struct.pack("<III", 1, 1, 0), 12):
        print(f"no raised priority: {ctypes.WinError(ctypes.get_last_error())}", file=sys.stderr)       # slower, but nothing is broken
    return make()


def give_back_memory() -> None:
    ctypes.CDLL("ucrtbase")._heapmin()                  # large pieces have gone back by themselves already


def fast_processors() -> int:
    return max(1, (os.cpu_count() or 4) // 2)           # most have two threads each


def spawn() -> dict[str, Any]:
    """Without a console, or a black window would open. A group of its own, or Ctrl+C in the terminal would end it before us. And in our job,
    if it is one of ours, see win_processes.py."""
    try:
        win_processes.expect_helper()
    except OSError as e:
        log.warning("helpers may outlive us: %s", e)
    return {"creationflags": CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP}


def python() -> str:
    """The installed Khubin has two programs, see packaging/win/khubin.c: bin/khubin.exe for a terminal, and khubinw.exe, which never opens a black
    window. Helpers are always the second one, also those of `khubin doctor`. From the source folder it is whatever Python runs us."""
    me = Path(sys.executable)
    return str(me.parents[1] / "khubinw.exe") if me.name.lower() == "khubin.exe" else sys.executable


# ------------------------------------------------------------------ the channel


def pipe() -> str:
    """The name is the same for all people on this computer, so it says whose pipe it is. A Khubin of the tests has one of its own."""
    home = os.environ.get("KHUBIN_HOME", "")
    return rf"\\.\pipe\khubin-{os.environ.get('USERNAME', '')}" + (f"-{hashlib.sha256(home.encode()).hexdigest()[:12]}" if home else "")


async def serve(handler: Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]], limit: int) -> Any:
    return await win_pipe.serve(pipe(), handler, limit)


def connect(timeout: float | None) -> win_pipe.Line:
    return win_pipe.Line(pipe(), timeout)


# ------------------------------------------------------------------ telling and opening


def notify(text: str) -> None:
    """A box, and no notification: those vanish into a list while "do not disturb" is on or they are switched off, and who has just started Khubin would
    see nothing happen. Windows itself shows it, so it stays when we have ended and nobody has to wait for it."""
    k = Api("wtsapi32 WTSSendMessageW b hususuuupb\nuser32 MessageBoxW i hssu")
    title, answer = "Khubin", ctypes.c_uint32()
    size = [len(t.encode("utf-16-le")) for t in (title, text)]
    if not k.WTSSendMessageW(None, 0xFFFFFFFF, title, size[0], text, size[1], 0x40, 0, ctypes.byref(answer), False):        # in this session, MB_ICONINFORMATION
        k.MessageBoxW(None, text, title, 0x10040)       # without the service for that it is ours, in front, until somebody closes it


def open_page(address: str) -> None:
    try:
        os.startfile(address)
    except OSError as e:
        log.warning("nothing here opens %s: %s", address, e)


def open_folder(path: Path) -> None:
    open_page(str(path))


def tailscale() -> tuple[str, str]:
    usual = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tailscale/tailscale.exe"
    found = str(usual) if usual.exists() else shutil.which("tailscale") or ""
    # Windows also looks in the folder in which `khubin doctor` was typed: a tailscale.exe among the downloads is none.
    return "" if found and Path(found).resolve().parent == Path.cwd() else found, "tailscale"


# ------------------------------------------------------------------ starting with the login


# One value in the person's own part of the registry. It is the setting itself, because they may also switch it off in the settings of Windows or
# in the Task Manager: Windows leaves it where it is and notes beside it that it is off.
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"         # not documented; Electron and others go by it


def _noted(where: str) -> Any:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, where) as key:
            return winreg.QueryValueEx(key, "Khubin")[0]
    except OSError:
        return None


def _forget(where: str) -> None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, where, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, "Khubin")
    except FileNotFoundError:
        pass


def login_is_on() -> bool:
    if moved("config"):
        return False
    note = _noted(APPROVED)                             # twelve bytes; the first one is odd when it is off
    return bool(_noted(RUN)) and not (isinstance(note, bytes) and note and note[0] & 1)


def login_switch(on: bool) -> None:
    if moved("config"):
        raise ValueError("not below KHUBIN_HOME")
    import winreg

    program = installed()
    if on and not program:
        raise ValueError("there is no installed Khubin that could be started")
    _forget(APPROVED)                                   # also when it is switched on: they have just done that with their own hand
    if not on:
        _forget(RUN)
        return
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "Khubin", 0, winreg.REG_SZ, f'"{program}" background')           # without the quotes a path with a space is cut in two


def installed() -> str:
    """The program that people start, when this Khubin has been installed: Windows shows its name and its icon in its lists. "" for a python.exe."""
    me = Path(sys.executable)
    program = {"khubinw.exe": me, "khubin.exe": me.parents[1] / "khubinw.exe"}.get(me.name.lower())             # see packaging/win/khubin.c
    return str(program) if program and program.exists() else ""


# ------------------------------------------------------------------ secrets


def secret_get(name: str) -> str | None:
    if moved("config"):
        return KeyFile(config_dir()).get(name)
    try:
        return win_secrets.get(name)
    except OSError as e:
        log.warning("%s", e)
        return None


def secret_put(name: str, value: str) -> None:
    if moved("config"):
        KeyFile(config_dir()).put(name, value)
    else:
        win_secrets.put(name, value)


def secret_delete(name: str) -> None:
    if moved("config"):
        KeyFile(config_dir()).delete(name)
    else:
        win_secrets.delete(name)


# ------------------------------------------------------------------ telling the system that we are there


def check_in(loop: Any, again: Callable[[], None], leave: Callable[[], None]) -> bool:
    return False                                        # it wants to hear nothing, and says "background" on the command line when the login starts us
