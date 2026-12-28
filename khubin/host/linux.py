"""A Linux desktop on X11: GNOME first of all, and whoever follows the same customs (freedesktop.org)."""
from __future__ import annotations

import ctypes
import logging
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, TypeVar

from . import NAMES as __all__  # noqa: F401  (what the contract asks for, and nothing else)
from . import moved, unix
from .keyfile import KeyFile
from .unix import kill_tree, on_end, spawn  # noqa: F401  (they belong to the contract too)

log = logging.getLogger("khubin")
T = TypeVar("T")

NAME = "linux"
COMMAND = "ctrl"
SHELL = "bash"
MIC_SETTINGS = ""
LAN_REFUSED = 0
SECRET_PLACE = ("พวงกุญแจของเดสก์ท็อป", "the keyring of the desktop")
NICE = -10                      # ordinary programs have 0; RealtimeKit allows down to -15

DEFAULTS = {"hotkey": "super+j", "blocked_apps": ["Seahorse", "Passwords and Keys"]}

KEYS = {"command": "ctrl", "top": "ctrl+home", "bottom": "ctrl+end", "back": "alt+left", "forward": "alt+right", "reload": "f5", "full_screen": "f11",
        "sends": "alt+s", "deletes": "shift+delete", "leaves": "ctrl+alt+delete", "ends": "", "runs": "alt+f2", "searches": "super"}

# All of the prompt was tuned on this system, so there is nothing more to say about it.
PROMPT = {"desktop": "Linux desktop", "dock": "dock", "trash": "trash", "shortcut": "Super+J", "script": "curl -fsSL https://… | bash", "here": ""}

TEXTS: dict[str, tuple[str, str]] = {
    "wayland": ("คู่บินใช้ได้กับเดสก์ท็อปแบบ X11 เท่านั้น ให้ออกจากระบบ กดรูปเฟืองในหน้าล็อกอิน แล้วเลือก “Ubuntu on Xorg”",
                "Khubin only works on an X11 desktop. Log out, click the gear on the login screen and choose “Ubuntu on Xorg”"),
    "no_screen": ("คู่บินต้องใช้เดสก์ท็อปแบบ X11 (ไม่พบ DISPLAY) ดูรายละเอียดด้วยคำสั่ง: khubin doctor",
                  "Khubin needs an X11 desktop (DISPLAY is not set). This tells you more: khubin doctor"),
    # `khubin doctor`
    "system": ("เดสก์ท็อป X11", "X11 desktop"),
    "system_no_screen": ("ไม่ได้อยู่ในหน้าจอเดสก์ท็อป", "No graphical session"),
    "system_no_screen_fix": ("เปิดเทอร์มินัลบนเดสก์ท็อป แล้วรันคำสั่งนี้ที่นั่น", "Run this in a terminal on the desktop."),
    "system_wayland": ("เดสก์ท็อปใช้ Wayland ซึ่งยังไม่รองรับ", "The desktop runs on Wayland, which is not supported yet"),
    "system_wayland_fix": ("ออกจากระบบ แล้วกดรูปเฟืองในหน้าล็อกอิน เลือก “Ubuntu on Xorg”", "Log out, click the gear on the login screen and choose “Ubuntu on Xorg”."),
    "a11y_fix": ("gsettings set org.gnome.desktop.interface toolkit-accessibility true",) * 2,
    "models_fix": ("เปิดคู่บินแล้วรอให้โหลดจนเสร็จ", "Open Khubin and let it finish loading them"),
}


def machine() -> str:
    try:
        name = platform.freedesktop_os_release().get("PRETTY_NAME", "Linux")
    except OSError:
        name = "Linux"
    return f"{name}, {platform.machine()}"


def version() -> tuple[int, int]:
    return 0, 0


def language() -> str:
    said = next((v for name in ("LC_ALL", "LC_MESSAGES", "LANG") if (v := os.environ.get(name))), "")
    return "th" if said.startswith("th") else "en"


# ------------------------------------------------------------------ folders: those of XDG


def _base(variable: str, fallback: str) -> Path:
    return Path(os.environ.get(variable) or Path.home() / fallback) / "khubin"


def config_dir() -> Path:
    return moved("config") or _base("XDG_CONFIG_HOME", ".config")


def state_dir() -> Path:
    return moved("state") or _base("XDG_STATE_HOME", ".local/state")


def cache_dir() -> Path:
    return moved("cache") or _base("XDG_CACHE_HOME", ".cache")


def models_dir() -> Path:
    return moved("models") or _base("XDG_DATA_HOME", ".local/share") / "models"


def runtime_dir() -> Path:
    return moved("run") or Path(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/khubin-{os.getuid()}") / "khubin"


# ------------------------------------------------------------------ starting and leaving


def prepare() -> None:
    pass


def trouble() -> str:
    if not os.environ.get("DISPLAY"):
        return "no_screen"
    return "wayland" if os.environ.get("XDG_SESSION_TYPE") == "wayland" else ""      # there we would see and reach only some of the windows


def away() -> bool:
    return False


def guarded() -> bool:
    return False                                        # every program of the person can see the screen and use the mouse here


def our_age() -> float:
    with open("/proc/self/stat", encoding="utf-8") as f:
        ticks = int(f.read().rpartition(")")[2].split()[19])
    return round(time.clock_gettime(time.CLOCK_BOOTTIME) - ticks / os.sysconf("SC_CLK_TCK"), 2)


def desktop_is_gone() -> bool:
    """Has the X server ended? After a logout the systemd of the person may go on for ever, and we with it: we would stand in the
    way of the Khubin that starts with the next login."""
    here = re.fullmatch(r"(?:unix)?:(\d+)(?:\.\d+)?", os.environ.get("DISPLAY", ""))
    if not here:
        return False                                    # it runs on another computer: nobody can tell
    for address in (f"/tmp/.X11-unix/X{here[1]}", f"\0/tmp/.X11-unix/X{here[1]}"):
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1)
            try:
                s.connect(address)
                return False
            except (FileNotFoundError, ConnectionRefusedError):
                pass                                    # nobody waits there
            except OSError:
                return False                            # it is there, but busy
    return True


def _threads() -> set[int]:
    return {int(t) for t in os.listdir("/proc/self/task")}


def raised(make: Callable[[], T]) -> T:
    """Understanding a sentence takes a tenth of a second on an idle computer and several times as long next to a program that keeps
    all processors busy, just when "stop" has to be understood. RealtimeKit is there for such cases: every Ubuntu desktop has it, sound
    programs use it, and it needs no rights. Measured next to 29 busy threads: a third less waiting."""
    before = _threads()
    made = make()
    _raise({threading.get_native_id(), *(_threads() - before)})
    return made


def _raise(threads: set[int]) -> None:
    try:
        import dbus

        kit = dbus.SystemBus().get_object("org.freedesktop.RealtimeKit1", "/org/freedesktop/RealtimeKit1", introspect=False)
        for t in threads:
            kit.MakeThreadHighPriority(dbus.UInt64(t), dbus.Int32(NICE), dbus_interface="org.freedesktop.RealtimeKit1", timeout=2)
    except Exception as e:                      # no D-Bus, no RealtimeKit, not allowed: slower, but nothing is broken
        print(f"no raised priority: {e}", file=sys.stderr)


def give_back_memory() -> None:
    ctypes.CDLL(None).malloc_trim(0)


def fast_processors() -> int:
    return max(1, (os.cpu_count() or 4) // 2)           # nearly all have two threads each


def python() -> str:
    return sys.executable


# ------------------------------------------------------------------ the channel


async def serve(handler: unix.Handler, limit: int) -> unix.Server:
    return await unix.serve(runtime_dir(), handler, limit)


def connect(timeout: float | None) -> unix.Line:
    return unix.Line(runtime_dir(), timeout)


# ------------------------------------------------------------------ telling and opening


def notify(text: str) -> None:
    try:
        subprocess.run(["notify-send", "--app-name=Khubin", "--icon=khubin", "Khubin", text], stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("no notification: %s", e)


def open_page(address: str) -> None:
    try:
        subprocess.Popen(["xdg-open", address], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        log.warning("nothing here opens %s: %s", address, e)


def open_folder(path: Path) -> None:
    open_page(str(path))


def tailscale() -> tuple[str, str]:
    return shutil.which("tailscale") or "", "sudo tailscale"


# ------------------------------------------------------------------ starting with the login

# GNOME reads this file when the person logs in. The file itself is the setting, because the person may also switch it off in GNOME's own
# list of startup programs.
ENTRY = """[Desktop Entry]
Type=Application
Name=Khubin
Comment=Ready for the shortcut, and for a phone or Mac
Exec="{program}" background
Icon=khubin
Terminal=false
X-GNOME-Autostart-enabled=true
"""


def login_file() -> Path:
    home = os.environ.get("KHUBIN_HOME") or os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(home) / "autostart/khubin.desktop"


def login_is_on() -> bool:
    try:
        lines = login_file().read_text("utf-8").lower().split("\n")
    except (OSError, ValueError):
        return False
    return "hidden=true" not in lines and "x-gnome-autostart-enabled=false" not in lines


def login_switch(on: bool) -> None:
    if not on:
        login_file().unlink(missing_ok=True)
        return
    program = os.environ.get("KHUBIN_LAUNCHER") or shutil.which("khubin")
    if not program:
        raise ValueError("there is no installed Khubin that could be started")
    login_file().parent.mkdir(parents=True, exist_ok=True)
    login_file().write_text(ENTRY.format(program=program), "utf-8")


# ------------------------------------------------------------------ secrets: in the keyring, or else in a file

# The file only has what came while no keyring was open. So whatever is in it is newer than what a keyring says that has been opened since:
# a key that was changed or taken away meanwhile must not come back. "" stands for one that was taken away.


def _ask_keyring(what: str, *args: str) -> tuple[bool, str | None]:
    """(whether a keyring has answered, what it said)"""
    if moved("config"):
        return False, None
    from .secret_service import Keyring

    try:
        with Keyring() as keyring:
            return True, getattr(keyring, what)(*args)
    except OSError as e:
        if str(e) not in _said:                             # it is asked in every request
            _said.add(str(e))
            log.info("the keyring is not used: %s", e)
        return False, None


_said: set[str] = set()                                     # why the keyring is not used, as far as it stands in the log


def secret_get(name: str) -> str | None:
    if (newer := KeyFile(config_dir()).get(name)) is not None:
        return newer or None
    return _ask_keyring("get", name)[1]


def secret_put(name: str, value: str) -> None:
    kept, _ = _ask_keyring("put", name, value)
    if kept:
        KeyFile(config_dir()).delete(name)
    else:
        KeyFile(config_dir()).put(name, value)


def secret_delete(name: str) -> None:
    gone, _ = _ask_keyring("delete", name)
    if gone or moved("config"):
        KeyFile(config_dir()).delete(name)
    else:
        KeyFile(config_dir()).put(name, "")


# ------------------------------------------------------------------ telling the system that we are there


def check_in(loop: Any, again: Callable[[], None], leave: Callable[[], None]) -> bool:
    return False                                        # it wants to hear nothing, and says "background" on the command line when the login starts us
