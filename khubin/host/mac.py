"""macOS 15 and newer."""
from __future__ import annotations

import ctypes
import logging
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, TypeVar

from . import NAMES as __all__  # noqa: F401  (what the contract asks for, and nothing else)
from . import moved, unix
from .keyfile import KeyFile
from .unix import kill_tree, on_end, spawn  # noqa: F401  (they belong to the contract too)

if TYPE_CHECKING:
    import asyncio

log = logging.getLogger("khubin")
T = TypeVar("T")

NAME = "mac"
COMMAND = "super"               # so the driver and the settings call the key marked Cmd
SHELL = "zsh"
MIC_SETTINGS = "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"
LAN_REFUSED = 65                # EHOSTUNREACH as a Mac counts it. There is no address of the settings for this one: x-apple… with Privacy_LocalNetwork opens the page above it
SECRET_PLACE = ("ไฟล์ที่มีแต่คุณที่เปิดได้", "a file that only you can read")
OLDEST = 15                     # macOS

# Cmd+J alone belongs to the Finder and to browsers.
DEFAULTS = {"hotkey": "ctrl+super+j", "blocked_apps": ["Passwords", "Keychain Access"]}

# Many call the key marked delete just that, although it is a backspace. Both take a file from the Finder for good with these.
KEYS = {"command": "cmd", "top": "cmd+up", "bottom": "cmd+down", "back": "cmd+[", "forward": "cmd+]", "reload": "cmd+r", "full_screen": "ctrl+cmd+f",
        "sends": "cmd+shift+d",
        "deletes": "cmd+alt+backspace cmd+shift+backspace cmd+alt+shift+backspace cmd+alt+delete cmd+shift+delete cmd+alt+shift+delete",
        "leaves": "cmd+shift+q cmd+alt+shift+q", "ends": "", "runs": "", "searches": "cmd+space"}

PROMPT = {"desktop": "Mac", "dock": "Dock", "trash": "trash", "shortcut": "Ctrl+Cmd+J", "script": "curl -fsSL https://… | bash", "here": """\
THIS IS A MAC
- Shortcuts are made with cmd: cmd+c, cmd+v, cmd+x, cmd+z, cmd+a. ctrl is another key here, and ctrl+c copies nothing: only in a \
terminal does it do its work, and ends what runs. The key marked option is called alt, the one marked delete is backspace.
- In a browser cmd+w closes the tab, cmd+r loads the page again and cmd+[ goes back.
- The menus of the program in front stand at the top edge of the screen beside the apple, not in its window.
- The red, yellow and green buttons at the upper left of a window close it, put it into the Dock and fill the screen with it. A \
program goes on without a window: cmd+q ends it. cmd+tab goes to another program, cmd+` to the next window of the same one.
- In most programs tab goes from one text field to the next and passes over buttons and lists: click those.
- Files are in the Finder: enter renames what is selected, cmd+o opens it, cmd+up goes to the folder above, cmd+backspace moves \
it to the trash, cmd+shift+n makes a folder and cmd+shift+g takes a path, also where a program opens or saves a file.
- Settings: open "System Settings" and write what you look for into the field at its upper left.

"""}

_PRIVACY = ("การตั้งค่าระบบ > ความเป็นส่วนตัวและความปลอดภัย", "System Settings > Privacy & Security")
TEXTS: dict[str, tuple[str, str]] = {
    "too_old": ("คู่บินต้องใช้ macOS 15 ขึ้นไป", "Khubin needs macOS 15 or newer"),
    "no_screen": ("คู่บินต้องเปิดบนหน้าจอของ Mac เอง ไม่ใช่ผ่าน ssh", "Khubin has to be started on the screen of the Mac itself, not through ssh"),
    "not_allowed_screen": ("macOS ยังไม่ให้คู่บินดูหน้าจอ", "macOS does not let Khubin see the screen yet"),
    "not_allowed_screen_sub": (f"เปิดสวิตช์คู่บินใน {_PRIVACY[0]} > การบันทึกหน้าจอและเสียงระบบ แล้วกด “ลองใหม่”",
                               f"Switch Khubin on in {_PRIVACY[1]} > Screen & System Audio Recording, then press “Try again”"),
    "not_allowed_control": ("macOS ยังไม่ให้คู่บินใช้เมาส์และคีย์บอร์ด", "macOS does not let Khubin use the mouse and the keyboard yet"),
    "not_allowed_control_sub": (f"เปิดสวิตช์คู่บินใน {_PRIVACY[0]} > การช่วยการเข้าถึง แล้วกด “ลองใหม่”",
                                f"Switch Khubin on in {_PRIVACY[1]} > Accessibility, then press “Try again”"),
    "mic_denied": (f"macOS ยังไม่ให้คู่บินใช้ไมโครโฟน เปิดได้ใน {_PRIVACY[0]} > ไมโครโฟน ระหว่างนี้พิมพ์สั่งได้",
                   f"macOS does not let Khubin use the microphone. Allow it in {_PRIVACY[1]} > Microphone. Until then you can type"),
    "lan_refused": ("macOS ยังไม่ให้คู่บินต่อกับเครื่องอื่นในเครือข่ายของคุณ", "macOS does not let Khubin reach other computers in your network yet"),
    "lan_refused_sub": (f"ถ้า macOS ถามอยู่ กด “อนุญาต” ถ้าไม่ถาม เปิดสวิตช์ข้าง Khubin ใน {_PRIVACY[0]} > เครือข่ายในพื้นที่ ถ้าเปิดอยู่แล้ว ให้ปิดแล้วเปิดใหม่",
                        f"If macOS is asking, press “Allow”. If not, switch Khubin on in {_PRIVACY[1]} > Local Network; if it is on already, switch it off and on again"),
    "lan_name_sub": (f"ดูว่าเครื่องนั้นเปิดอยู่ ชื่อถูกต้อง และสวิตช์ข้าง Khubin เปิดอยู่ใน {_PRIVACY[0]} > เครือข่ายในพื้นที่",
                     f"Is that computer on, is the name right, and is Khubin switched on in {_PRIVACY[1]} > Local Network?"),
    # `khubin doctor`
    "system": ("macOS", "macOS"),
    "system_too_old": ("macOS รุ่นนี้เก่าเกินไป", "This macOS is too old"),
    "system_too_old_fix": ("อัปเดตเป็น macOS 15 ขึ้นไป", "Update to macOS 15 or newer"),
    "system_no_screen": ("ไม่ได้อยู่บนหน้าจอของ Mac", "Not on the screen of the Mac"),
    "system_no_screen_fix": ("เปิดแอปเทอร์มินัลบน Mac เครื่องนี้ แล้วรันคำสั่งนี้ที่นั่น", "Run this in Terminal on the Mac itself"),
    "a11y_fix": (f"เปิดสวิตช์คู่บินใน {_PRIVACY[0]} > การช่วยการเข้าถึง", f"Switch Khubin on in {_PRIVACY[1]} > Accessibility"),
    "models_fix": ("เปิดคู่บินแล้วรอให้โหลดจนเสร็จ", "Open Khubin and let it finish loading them"),
}


def _said(*command: str) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def machine() -> str:
    return f"macOS {'.'.join(map(str, version()))}, {platform.machine()}"


def version() -> tuple[int, int]:
    """Asked of Apple's own tool: to programs built for an older system macOS may give another number."""
    numbers = [int(n) for n in _said("/usr/bin/sw_vers", "-productVersion").strip().split(".") if n.isdigit()]
    return (*numbers, 0, 0)[:2]


def language() -> str:
    """The first of the languages in System Settings > General > Language & Region."""
    first = next((x.strip(' ",') for x in _said("/usr/bin/defaults", "read", "-g", "AppleLanguages").splitlines() if x.strip(' ",()')), "")
    return "th" if first.startswith("th") else "en"


# ------------------------------------------------------------------ folders


def _library(folder: str) -> Path:
    return Path.home() / "Library" / folder / "Khubin"


def config_dir() -> Path:
    return moved("config") or _library("Application Support")


def state_dir() -> Path:
    return moved("state") or _library("Logs")


def cache_dir() -> Path:
    return moved("cache") or _library("Caches")


def models_dir() -> Path:
    return moved("models") or _library("Application Support") / "models"


def runtime_dir() -> Path:
    """Not $TMPDIR: a terminal that was opened through ssh has another one than the app, and `khubin` would find nobody."""
    return moved("run") or _library("Application Support") / "run"


# ------------------------------------------------------------------ starting and leaving


def prepare() -> None:
    pass


def trouble() -> str:
    release = platform.mac_ver()[0].split(".")[0]
    if release.isdigit() and int(release) < OLDEST:
        return "too_old"
    graphics = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    graphics.CGSessionCopyCurrentDictionary.restype, graphics.CFRelease.argtypes = ctypes.c_void_p, (ctypes.c_void_p,)
    if not (session := graphics.CGSessionCopyCurrentDictionary()):
        return "no_screen"                              # through ssh, or nobody is logged in at the screen
    graphics.CFRelease(session)
    return ""


def away() -> bool:
    """macOS runs an app that has been downloaded and not moved from a folder with a random name ("translocation"), on a volume that cannot be
    written to. The window of the disk image is one too."""
    return Path(sys.executable).name == "Khubin" and bool(os.statvfs(sys.executable).f_flag & os.ST_RDONLY)


def guarded() -> bool:
    return _is_app()                                    # see also packaging/mac/launcher.c


def our_age() -> float:
    """The launcher of the app becomes this process, so there is nobody else to ask."""
    what, info, size = (ctypes.c_int * 4)(1, 14, 1, os.getpid()), (ctypes.c_long * 128)(), ctypes.c_size_t(1024)     # CTL_KERN, KERN_PROC, KERN_PROC_PID
    if ctypes.CDLL(None).sysctl(what, 4, info, ctypes.byref(size), None, ctypes.c_size_t(0)):
        return 0.0
    return round(time.time() - info[0] - (info[1] & 0xFFFFFFFF) / 1e6, 2)           # it begins with p_starttime: seconds and microseconds


def desktop_is_gone() -> bool:
    return False                                        # macOS ends whatever belongs to the session together with it


def check_in(loop: asyncio.AbstractEventLoop, again: Callable[[], None], leave: Callable[[], None]) -> bool:
    try:
        from . import mac_app
    except ImportError as e:                            # Khubin runs without this, but the Finder will call it dead
        log.warning("macOS cannot talk to us: %s", e)
        return False
    return mac_app.check_in(loop, again, leave)


def raised(make: Callable[[], T]) -> T:
    """This thread says that somebody waits for its result. The threads that `make` starts are ordinary ones, which macOS runs on its fast
    processors anyway; from outside nothing can be done for them."""
    if code := ctypes.CDLL(None).pthread_set_qos_class_self_np(ctypes.c_uint(0x19), ctypes.c_int(0)):                # QOS_CLASS_USER_INITIATED
        print(f"no raised priority: {os.strerror(code)}", file=sys.stderr)      # slower, but nothing is broken
    return make()


def give_back_memory() -> None:
    release = ctypes.CDLL(None).malloc_zone_pressure_relief
    release.argtypes, release.restype = (ctypes.c_void_p, ctypes.c_size_t), ctypes.c_size_t
    release(None, 0)                                    # of every zone, as much as there is


def fast_processors() -> int:
    """With threads on its slow processors too, the fast ones would wait for them."""
    n, size = ctypes.c_int32(), ctypes.c_size_t(4)
    if ctypes.CDLL(None).sysctlbyname(b"hw.perflevel0.physicalcpu", ctypes.byref(n), ctypes.byref(size), None, ctypes.c_size_t(0)):
        return max(1, (os.cpu_count() or 4) // 2)
    return max(1, n.value)


def python() -> str:
    """In the app this is the app itself, Khubin.app/Contents/MacOS/Khubin (packaging/mac/launcher.c). So every helper is the program that the
    person has allowed. It runs nothing but `-m khubin.…`: no -c, no script, no multiprocessing."""
    return sys.executable


# ------------------------------------------------------------------ the channel


async def serve(handler: unix.Handler, limit: int) -> unix.Server:
    return await unix.serve(runtime_dir(), handler, limit)


def connect(timeout: float | None) -> unix.Line:
    return unix.Line(runtime_dir(), timeout)


# ------------------------------------------------------------------ telling and opening


def _run(*command: str) -> None:
    try:
        subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("%s: %s", command[0], e)


def notify(text: str) -> None:
    """The text is an argument and no part of the script, whatever quotes stand in it."""
    _run("/usr/bin/osascript", "-e", "on run words", "-e", 'display notification (item 1 of words) with title "Khubin"', "-e", "end run", text)


def open_page(address: str) -> None:
    _run("/usr/bin/open", address)


def open_folder(path: Path) -> None:
    _run("/usr/bin/open", str(path))


def tailscale() -> tuple[str, str]:
    """The app brings its command along, and its settings belong to the person. An app does not get the PATH of their terminal."""
    app = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
    if os.access(app, os.X_OK):
        return app, app
    program = shutil.which("tailscale", path=f"{os.environ.get('PATH', '')}:/opt/homebrew/bin:/usr/local/bin")
    return program or "", f"sudo {program or 'tailscale'}"


# ------------------------------------------------------------------ starting with the login


# macOS keeps this setting itself, and the person can change it in System Settings > General > Login Items. So it is asked each time.
ENABLED, ASKS = 1, 2                                    # SMAppServiceStatus


def _is_app() -> bool:
    """A Python that runs our source has a bundle too, its own, and that must not start with every login."""
    return Path(sys.executable).name == "Khubin" and ".app/Contents/MacOS/" in sys.executable


def _login() -> Any:
    from ServiceManagement import SMAppService
    return SMAppService.mainAppService()


def login_is_on() -> bool:
    return not moved("config") and _is_app() and _login().status() == ENABLED


def login_switch(on: bool) -> None:
    if moved("config"):
        raise ValueError("not below KHUBIN_HOME")
    if not _is_app():
        raise ValueError("there is no installed Khubin that could be started")
    if not on:
        done, why = _login().unregisterAndReturnError_(None) if _login().status() in (ENABLED, ASKS) else (True, None)
    else:
        done, why = _login().registerAndReturnError_(None)
        if _login().status() == ASKS:                   # the person has switched it off there once, so only they can switch it on again
            type(_login()).openSystemSettingsLoginItems()
            raise ValueError("macOS wants the person to allow it, in the list that has just opened")
    if not done and login_is_on() is not on:            # it also complains when it was so already
        raise ValueError(f"macOS refuses: {why}")


# ------------------------------------------------------------------ secrets

# Not in the keychain: it knows a program without a certificate from Apple only by the hash of one single build, and asks for the password of
# the Mac after every update. With such a certificate it would be the better place (SecItemAdd, never the program `security`: others would see
# the key in its arguments).


def secret_get(name: str) -> str | None:
    return KeyFile(config_dir()).get(name)


def secret_put(name: str, value: str) -> None:
    KeyFile(config_dir()).put(name, value)


def secret_delete(name: str) -> None:
    KeyFile(config_dir()).delete(name)
