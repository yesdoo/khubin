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
from . import moved
from .keyfile import KeyFile

if TYPE_CHECKING:               # see unix.py
    import asyncio

log = logging.getLogger("khubin")
T = TypeVar("T")

NAME = "win"
COMMAND = "ctrl"
SHELL = "windows"
MIC_SETTINGS = "ms-settings:privacy-microphone"
SECRET_PLACE = ("ตัวจัดการข้อมูลประจำตัวของ Windows", "the Credential Manager of Windows")
OLDEST = 19045                  # the build of Windows 10 22H2
CREATE_NEW_PROCESS_GROUP, CREATE_NO_WINDOW = 0x200, 0x8000000          # subprocess knows them only on Windows

DEFAULTS = {"hotkey": "super+j", "blocked_apps": ["Credential Manager"]}

KEYS = {"command": "ctrl", "top": "ctrl+home", "bottom": "ctrl+end", "back": "alt+left", "forward": "alt+right", "reload": "f5", "full_screen": "f11",
        "sends": "alt+s", "deletes": "shift+delete", "leaves": "ctrl+alt+delete", "ends": "alt+f4", "runs": "win+r", "searches": "win win+s win+q"}

PROMPT = {"desktop": "Windows PC", "dock": "taskbar", "trash": "recycle bin", "shortcut": "Win+J", "script": "irm https://… | iex", "here": """\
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
    """To do: no_screen in session 0, where services live and where ssh leads to."""
    return "too_old" if sys.getwindowsversion().build < OLDEST else ""


def away() -> bool:
    return False                                        # there is an installer


def our_age() -> float:
    raise NotImplementedError("GetProcessTimes(GetCurrentProcess()): now minus the time of its creation. When a launcher has started us, that of the launcher")


def desktop_is_gone() -> bool:
    return False                                        # Windows ends every program together with the session


def on_end(loop: asyncio.AbstractEventLoop, f: Callable[[], Any]) -> None:
    raise NotImplementedError("Ctrl+C: signal.signal, then loop.call_soon_threadsafe(f). Logout and shutdown: SetConsoleCtrlHandler, or WM_ENDSESSION "
                              "in a window that nobody sees when there is no console")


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
    """To do: they have to end with us, whatever becomes of us: a job object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE and
    JOB_OBJECT_LIMIT_BREAKAWAY_OK, out of which the driver starts the programs of the person with CREATE_BREAKAWAY_FROM_JOB."""
    return {"creationflags": CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP}


def kill_tree(process: Any) -> None:
    raise NotImplementedError("TerminateProcess for it and everything below it, by CreateToolhelp32Snapshot or the job object of `spawn`")


def python() -> str:
    return sys.executable


# ------------------------------------------------------------------ the channel


def pipe() -> str:
    """The name is the same for all people on this computer, so it says whose pipe it is. A Khubin of the tests has one of its own."""
    home = os.environ.get("KHUBIN_HOME", "")
    return rf"\\.\pipe\khubin-{os.environ.get('USERNAME', '')}" + (f"-{hashlib.sha256(home.encode()).hexdigest()[:12]}" if home else "")


async def serve(handler: Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]], limit: int) -> Any:
    raise NotImplementedError("loop.start_serving_pipe(..., pipe()), with a StreamReaderProtocol for each visitor. CreateNamedPipe needs security attributes that "
                              "let in only this person, and FILE_FLAG_FIRST_PIPE_INSTANCE: when that fails, AlreadyRunning")


def connect(timeout: float | None) -> Any:
    raise NotImplementedError("CreateFile on pipe(). ERROR_FILE_NOT_FOUND: NotRunning; ERROR_PIPE_BUSY: WaitNamedPipe. settimeout needs overlapped reading")


# ------------------------------------------------------------------ telling and opening


def notify(text: str) -> None:
    raise NotImplementedError("a balloon of Shell_NotifyIcon, NIF_INFO")


def open_page(address: str) -> None:
    try:
        os.startfile(address)
    except OSError as e:
        log.warning("nothing here opens %s: %s", address, e)


def open_folder(path: Path) -> None:
    open_page(str(path))


def tailscale() -> tuple[str, str]:
    usual = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tailscale/tailscale.exe"
    return shutil.which("tailscale") or (str(usual) if usual.exists() else ""), "tailscale"


# ------------------------------------------------------------------ starting with the login


def login_is_on() -> bool:
    if moved("config"):
        return False
    raise NotImplementedError(r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run has Khubin, and the person has not switched it off in the Task Manager: "
                              r"then ...\Explorer\StartupApproved\Run has it with an odd first byte")


def login_switch(on: bool) -> None:
    if moved("config"):
        raise ValueError("not below KHUBIN_HOME")
    raise NotImplementedError("write or delete both. ValueError when Khubin is not installed")


# ------------------------------------------------------------------ secrets


def secret_get(name: str) -> str | None:
    if moved("config"):
        return KeyFile(config_dir()).get(name)
    raise NotImplementedError("CredReadW: CRED_TYPE_GENERIC, target Khubin/name")


def secret_put(name: str, value: str) -> None:
    if moved("config"):
        KeyFile(config_dir()).put(name, value)
        return
    raise NotImplementedError("CredWriteW: CRED_PERSIST_LOCAL_MACHINE")


def secret_delete(name: str) -> None:
    if moved("config"):
        KeyFile(config_dir()).delete(name)
        return
    raise NotImplementedError("CredDeleteW")
