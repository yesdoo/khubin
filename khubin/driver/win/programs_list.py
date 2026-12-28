"""What is installed on Windows, classic programs and those from the store, and what the system says about the program behind a window.

Windows keeps one list of all of them, the folder AppsFolder that Start shows. Every entry has an id: that of the taskbar (AppUserModelID),
such as "Chrome" or "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App", or one made from the place of the file.

Everything of the shell runs in short-lived threads with an apartment of their own, because many of its parts ask for that.
"""
from __future__ import annotations

import ctypes as C
import os
import re
import sys
import threading
import time
from functools import lru_cache
from pathlib import PureWindowsPath
from typing import Any, Callable, Iterable, NamedTuple

from . import names_com as com
from .names_api import kernel32, shell32, version
from .names_com import APARTMENT, NO_DDE, PROPERTYKEY, PTR, UINT, VARIANT, ComError, IUnknown, TaskString, check, guid, method

IDS = {"FOLDERID_AppsFolder": "1e87508d-89c2-42f0-8a7e-645a0f50ca58", "FOLDERID_Programs": "a77f5d77-2e2b-44c3-a6a2-aba601054a51",
       "FOLDERID_CommonPrograms": "0139d44e-6afe-49f2-8690-3dafcae6ffb8", "BHID_EnumItems": "94f60519-2850-4924-aa5a-d15e84868039",
       "FOLDERID_Desktop": "b4bfcc3a-db2c-424c-b029-7fe99a87c641", "FOLDERID_PublicDesktop": "c4aa340d-f20f-4863-afef-f87ef2e6ba25"}
KEYS = {"PKEY_AppUserModel_ID": ("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3", 5), "PKEY_Link_TargetParsingPath": ("b9b4b3fc-2b51-4a42-b5d8-324146afcf25", 2),
        "PKEY_Link_Arguments": ("436f2667-14e2-4feb-b30a-146c53b5b674", 100)}
SIGDN_PARENTRELATIVEPARSING, MUI_LANGUAGE_NAME, QUERY = 0x80018001, 8, 0x1000          # the last: PROCESS_QUERY_LIMITED_INFORMATION, allowed for everybody's


class Program(NamedTuple):
    """The fields of Program in driver/system.py, and what Windows needs to start it."""
    id: str                         # its entry in AppsFolder
    name: str                       # as Start shows it, in the person's language
    names: tuple[str, ...]          # the same, and what else it is called: its English name
    english: str                    # one stable name for the AI, the guard and the list of forbidden programs: "Google Chrome"
    target: str                     # the program file; "" for one from the store
    arguments: str
    categories: frozenset[str]
    hidden: bool                    # not a program: a manual, a web page, an uninstaller
    kinds: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    terminal: bool = False          # what needs a console gets one from Windows

    @property
    def runs(self) -> str:
        return PureWindowsPath(self.target).stem.lower()

    @property
    def technical(self) -> tuple[str, ...]:
        """With options in the shortcut the file means something else than this program: cmd.exe is no Developer Command Prompt."""
        return () if self.packaged or not self.categories and self.arguments else (self.runs,)

    @property
    def exec(self) -> str:
        return self.target or self.id

    @property
    def packaged(self) -> bool:
        return "!" in self.id


# ------------------------------------------------------------------ what Windows does not tell

# Programs whose names Windows translates, and what sort they are: the family of the package (or the id, or the file) -> English name, categories.
# Whoever makes a program for the store hardly ever translates its name, so these are the ones that matter.
KNOWN = {
    "microsoft.windowscalculator": ("Calculator", "Calculator"), "win32calc": ("Calculator", "Calculator"), "windows.immersivecontrolpanel": ("Settings", "Settings"),
    "microsoft.windowsnotepad": ("Notepad", "TextEditor"), "notepad": ("Notepad", "TextEditor"), "microsoft.paint": ("Paint", "Painting"),
    "mspaint": ("Paint", "Painting"), "microsoft.windows.photos": ("Photos", "ImageViewer"), "microsoft.windowscamera": ("Camera", "Camera"),
    "microsoft.windowsalarms": ("Clock", "Clock"), "microsoft.windowsstore": ("Microsoft Store", "AppStore"),
    "microsoft.windowsterminal": ("Terminal", "TerminalEmulator"), "cmd": ("Command Prompt", "TerminalEmulator"),
    "powershell": ("Windows PowerShell", "TerminalEmulator"), "pwsh": ("PowerShell", "TerminalEmulator"), "microsoft.powershell": ("PowerShell", "TerminalEmulator"),
    "microsoft.screensketch": ("Snipping Tool", "Screenshot"), "microsoft.zunemusic": ("Media Player", "Audio Video Player"),
    "microsoft.zunevideo": ("Movies & TV", "Video Player"), "microsoft.microsoftstickynotes": ("Sticky Notes", "Notes"),
    "microsoft.outlookforwindows": ("Outlook", "Email Calendar"), "microsoft.yourphone": ("Phone Link", ""),
    "microsoft.windows.explorer": ("File Explorer", "FileManager"), "explorer": ("File Explorer", "FileManager"),
    "taskmgr": ("Task Manager", "SystemMonitor"), "microsoft.windows.controlpanel": ("Control Panel", ""), "control": ("Control Panel", ""),
    "microsoft.windowsscan": ("Scan", "Scanning"), "snippingtool": ("Snipping Tool", "Screenshot"), "mstsc": ("Remote Desktop Connection", ""),
    "excel": ("Excel", "Spreadsheet"), "winword": ("Word", "WordProcessor"), "powerpnt": ("PowerPoint", "Presentation"),
    "outlook": ("Outlook", "Email Calendar"), "scalc": ("LibreOffice Calc", "Spreadsheet"), "swriter": ("LibreOffice Writer", "WordProcessor"),
    "simpress": ("LibreOffice Impress", "Presentation"), "thunderbird": ("Thunderbird", "Email"), "vlc": ("VLC media player", "Audio Video Player"),
    **{b: (n, "WebBrowser") for b, n in {"chrome": "Google Chrome", "msedge": "Microsoft Edge", "firefox": "Firefox", "brave": "Brave", "opera": "Opera",
                                         "vivaldi": "Vivaldi", "arc": "Arc"}.items()},
}
# Entries whose place is no file but a folder of the shell ("::{52205FD8-...}"): the program that shows it.
SHOWN_BY = {"microsoft.windows.explorer": "explorer.exe"}
# These run many things. With options in the shortcut, one of their windows says nothing about which: every console of the administration is an mmc.exe.
HOSTS = set("mmc rundll32 javaw java pythonw python pyw py cmd powershell pwsh msiexec explorer control wscript cscript mshta conhost wsl bash".split())
NO_PROGRAM = re.compile(r"\buninstall|ถอนการติดตั้ง|\breadme\b|\brelease notes\b|\blicen[cs]e\b|\bmanual\b|\bdocumentation\b|\bwebsite\b", re.I)
DOCUMENT = re.compile(r"\.(?:html?|url|pdf|txt|chm|hlp|rtf|md|docx?|ini|log)$|^https?:", re.I)


def family_of(id_: str) -> str:
    """The name of a package without its version and its maker's number, or the whole id of a classic program."""
    return id_.partition("!")[0].rsplit("_", 1)[0].lower()


def known(target: str, id_: str, arguments: str = "") -> tuple[str, str]:
    """English name and categories. With arguments the same file is something else: a web page that runs as a program, a prompt for developers.
    But Chrome and Edge write into their own shortcuts where these lie, and which profile they are for."""
    found = KNOWN.get(PureWindowsPath(target).stem.lower()) or ("", "")
    itself = not arguments or "WebBrowser" in found[1] and not re.search(r"--app\b", arguments)
    return KNOWN.get(family_of(id_)) or (found if itself else ("", ""))


# ------------------------------------------------------------------ the interfaces of the shell


class IShellItem(IUnknown):
    IID = "43826d1e-e718-42ee-bc55-a1e261c37bfe"
    __slots__ = ()
    BindToHandler = method(3, PTR, PTR, PTR, gives=PTR)
    GetDisplayName = method(5, UINT, gives=TaskString)


class IShellItem2(IShellItem):
    IID = "7e9fb0d3-919f-4307-ab2e-9b1860310c93"
    __slots__ = ()
    GetString = method(17, PTR, gives=TaskString)

    def text(self, key: str) -> str:
        try:
            return self.GetString(C.byref(_key(key)))
        except ComError:
            return ""                               # it has no such property


class IEnumShellItems(IUnknown):
    IID = "70629033-e363-4a28-a567-0db78006e6d7"
    __slots__ = ()
    Next = method(3, UINT, PTR, PTR)


class IPropertyStore(IUnknown):
    IID = "886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"
    __slots__ = ()
    GetValue = method(5, PTR, PTR)


@lru_cache
def _key(name: str) -> PROPERTYKEY:
    fmtid, pid = KEYS[name]
    return PROPERTYKEY(guid(fmtid), pid)


def in_apartment(work: Callable[..., Any], *args: Any, patience: float | None = None, late: Callable[[OSError], None] = lambda e: None) -> Any:
    """Run something of the shell in a thread of its own, as its parts want it. All its objects are gone when that thread ends. `patience`: seconds
    after which nobody waits any longer; an error that comes later goes to `late`."""
    box: list = []
    told, over = threading.Event(), threading.Lock()

    def run() -> None:
        try:
            com.begin(APARTMENT | NO_DDE)
            outcome = work(*args), None
        except Exception as e:
            e.__traceback__ = None                  # it would keep the objects alive beyond this thread
            outcome = None, e
        com.OS.CoUninitialize()
        with over:
            box.append(outcome)
            waited = not left
        told.set()
        if not waited and isinstance(outcome[1], OSError):
            late(outcome[1])

    left: list = []
    threading.Thread(target=run, name="shell", daemon=True).start()
    told.wait(patience)
    with over:
        if not box:
            left.append(True)
            return None
    value, error = box[0]
    if error:
        raise error
    return value


# ------------------------------------------------------------------ all of them


_lock = threading.Lock()
_programs: dict[str, Program] = {}
_looked_at, _folders = -1e9, ()         # when, and what the folders of the shortcuts looked like then
_read_at = _changed_at = -1e9
OFTEN = 2.0             # seconds: whether a shortcut has come or gone is asked no more often than that
FRESH = 30.0            # programs from the store have no shortcut; for them the list is read again after this time, when somebody asks
SETTLES = 60.0          # and more often for so long after a shortcut has come: Windows itself takes its time to notice


def programs() -> dict[str, Program]:
    """Everything that Start knows, by id: the same object as long as nothing has changed. Reading takes some tenths of a second, so it is only waited for at
    the first time. Whoever starts asks once in a thread of its own."""
    global _looked_at, _folders, _read_at, _changed_at
    with _lock:
        now = time.monotonic()
        if not _programs:
            _read()
        elif now - _looked_at > OFTEN:
            _looked_at = now
            if _folders != (_folders := _changed()):
                _changed_at = now
            if now - _read_at > (OFTEN if now - _changed_at < SETTLES else FRESH):
                _read_at = now
                threading.Thread(target=_read_again, name="programs", daemon=True).start()
        return _programs


def _changed() -> tuple[float, ...]:
    """A folder gets a new time when something is put into it or taken out."""
    found = []
    for name in ("FOLDERID_Programs", "FOLDERID_CommonPrograms"):
        for where, _, _ in os.walk(folder_of(name)):
            try:
                found.append(os.stat(where).st_mtime)
            except OSError:
                pass
    return tuple(found)


def _read_again() -> None:
    """Meanwhile the old list is told."""
    _keep(_listed())


def _read() -> None:
    global _read_at, _folders
    _folders = _changed()
    _keep(_listed())
    _read_at = time.monotonic()


def _listed() -> dict[str, Program]:
    try:
        return in_apartment(_all)
    except OSError as e:
        print(f"apps: the list of programs cannot be read: {e}", file=sys.stderr)
        return _programs


def _keep(found: dict[str, Program]) -> None:
    global _programs
    if found != _programs:
        _programs = found
        name_of.cache_clear()


def _all() -> dict[str, Program]:
    english = {}
    for path in _shortcuts():
        out = PTR()
        if shell32.SHCreateItemFromParsingName(path, None, C.byref(guid(IShellItem2.IID)), C.byref(out)) >= 0:
            item = IShellItem2(out.value)
            stem = PureWindowsPath(path).stem       # on the disk they are called in English; Start translates (desktop.ini beside them)
            for k in (item.text("PKEY_AppUserModel_ID"), item.text("PKEY_Link_TargetParsingPath").lower() + "|" + item.text("PKEY_Link_Arguments")):
                if k.strip("|"):
                    english.setdefault(k, stem)
    found = {}
    for item in _entries():
        name, target, arguments = item.GetDisplayName(0), item.text("PKEY_Link_TargetParsingPath"), item.text("PKEY_Link_Arguments")
        id_ = item.text("PKEY_AppUserModel_ID") or item.GetDisplayName(SIGDN_PARENTRELATIVEPARSING)
        if id_ and name:
            found[id_] = entry(id_, name, target, arguments, english.get(id_) or english.get(target.lower() + "|" + arguments, ""))
    order = {k: n for n, k in enumerate(KNOWN)}     # of two that do the same, the newer one of Windows: Terminal before Command Prompt
    place = lambda p: min(order.get(family_of(p.id), len(order)), order.get(p.runs, len(order)) if p.categories else len(order))
    return dict(sorted(found.items(), key=lambda f: (place(f[1]), f[1].name.lower())))


def entry(id_: str, name: str, target: str, arguments: str, on_disk: str) -> Program:
    if program := SHOWN_BY.get(family_of(id_)):
        target = str(PureWindowsPath(os.environ.get("SystemRoot", r"C:\Windows"), program))
    told, categories = known(target, id_, arguments)
    # A name in Latin letters is most likely the program's own; a Thai one was translated.
    english = told or on_disk or (name if name.isascii() else PureWindowsPath(target).stem or name)
    a_folder = arguments and PureWindowsPath(target).name.lower() == "explorer.exe"          # and no program
    hidden = bool(a_folder or NO_PROGRAM.search(f"{name} {on_disk}") or DOCUMENT.search(target))
    names = tuple(dict.fromkeys(n for n in (name, english, on_disk) if n))
    return Program(id_, name, names, english, target, arguments, frozenset(categories.split()), hidden)


def _entries() -> Iterable[IShellItem2]:
    out = PTR()
    check(shell32.SHGetKnownFolderItem(C.byref(guid(IDS["FOLDERID_AppsFolder"])), 0, None, C.byref(guid(IShellItem.IID)), C.byref(out)), "AppsFolder")
    folder = IShellItem(out.value)
    items = IEnumShellItems(folder.BindToHandler(None, C.byref(guid(IDS["BHID_EnumItems"])), C.byref(guid(IEnumShellItems.IID))))
    while True:
        got, count = PTR(), UINT()
        if items.Next(1, C.byref(got), C.byref(count)) != 0 or not got.value:
            return
        yield IShellItem(got.value).query(IShellItem2)


def folder_of(name: str) -> str:
    out = PTR()
    return com.take_task_string(out.value) if shell32.SHGetKnownFolderPath(C.byref(guid(IDS[name])), 0, None, C.byref(out)) >= 0 else ""


def _shortcuts() -> Iterable[str]:
    for name in ("FOLDERID_Programs", "FOLDERID_CommonPrograms"):
        for where, _, files in os.walk(folder_of(name)):
            yield from (os.path.join(where, f) for f in files if f.lower().endswith(".lnk"))


# ------------------------------------------------------------------ what a process and a window say about their program


def about(pid: int, ask: Callable[[int], Any], otherwise: Any) -> Any:
    """What a process says to somebody who may only ask. `otherwise` when it is gone."""
    process = kernel32.OpenProcess(QUERY, 0, pid) if pid else None
    if not process:
        return otherwise
    try:
        return ask(process)
    finally:
        kernel32.CloseHandle(process)


def path_of(pid: int) -> str:
    def ask(process: int) -> str:
        room, buffer = UINT(2048), C.create_unicode_buffer(2048)
        return buffer.value if kernel32.QueryFullProcessImageNameW(process, 0, buffer, C.byref(room)) else ""
    return about(pid, ask, "")


def id_of_process(pid: int) -> str:
    """Only programs with a package have one that others may ask for: those from the store, and the newer ones of Windows."""
    def ask(process: int) -> str:
        room, buffer = UINT(256), C.create_unicode_buffer(256)
        return buffer.value if kernel32.GetApplicationUserModelId(process, C.byref(room), buffer) == 0 else ""
    return about(pid, ask, "")


def id_of_window(h: int) -> str:
    """What a program has said about this one window: browsers do that for every web page that runs as a program, and so does the frame
    around a program from the store. "" when it has said nothing."""
    com.begin()
    out = PTR()
    if shell32.SHGetPropertyStoreForWindow(h, C.byref(guid(IPropertyStore.IID)), C.byref(out)) < 0:
        return ""
    value = VARIANT()
    try:
        IPropertyStore(out.value).GetValue(C.byref(_key("PKEY_AppUserModel_ID")), C.byref(value))
    except ComError:
        return ""
    return com.take_variant(value, "PropVariantClear") or ""


def fits(p: Program, path: str, app_id: str, title: str = "") -> int:
    """How sure it is that a window with this program file, id and title belongs to a program; 0: it does not."""
    if app_id:
        if app_id == p.id:
            return 100
        if "_crx_" in app_id or "!" in app_id and p.packaged:
            return 0                                # a web page that runs as a program, or another program of the store
        if app_id.startswith(p.id + "."):
            return 90                               # Chrome with another profile: "Chrome.UserData.Profile1"
    if not path or not p.target or "--app-id" in p.arguments:
        return 0
    has, wants = path.lower(), p.target.lower()     # as mere text: this is asked for every window and every program, some thousand times for one wish
    folder, _, wanted = wants.rpartition("\\")
    file = has.rpartition("\\")[2]
    stem, below = file.rpartition(".")[0] or file, has.startswith(folder + "\\")
    if started := re.search(r"--processStart\s+\"?([^\"\s]+)", p.arguments):        # Discord, Slack: an updater starts the program below it
        return 70 if file == started[1].lower() and below else 0
    if stem in HOSTS and title in p.names:
        return 85                                   # "Event Viewer" in the title of an mmc.exe
    if has == wants:
        return 80 if not p.arguments else 0 if stem in HOSTS else 40
    if not below:
        return 0
    if file == wanted:
        return 30                                   # the version stands in the path: app-1.0.9
    name = re.sub(r"\W", "", p.english).lower()     # another file starts it: LineLauncher.exe LINE.exe, steam.exe steamwebhelper.exe
    return 20 if len(name) > 2 and stem.startswith(name) else 0


def owner(path: str, app_id: str, all_: Iterable[Program], title: str = "") -> Program | None:
    """The program of a window, None when none fits."""
    best = max(((fits(p, path, app_id, title), not p.hidden, p) for p in all_), key=lambda f: f[:2], default=(0, False, None))
    return best[2] if best[0] else None


@lru_cache(maxsize=500)
def name_of(path: str, app_id: str) -> str:
    """What the AI and the guard call the program of a window. In English on every computer: the lists of the guard know "Microsoft Edge"."""
    p = owner(path, app_id, _programs.values())
    # A web page that runs as a program has the file of its browser, but an id of its own.
    told = "" if "_crx_" in app_id or p and p.id == app_id else known(path, app_id)[0]
    return told or (p.english if p else "") or described(path) or PureWindowsPath(path).stem or "unknown"


def described(path: str) -> str:
    """The name that the maker has written into a program file: "Google Chrome" in chrome.exe."""
    size = version.GetFileVersionInfoSizeW(path, None) if path else 0
    if not size:
        return ""
    kernel32.SetThreadPreferredUILanguages(MUI_LANGUAGE_NAME, C.create_unicode_buffer("en-US\0"), None)     # programs of Windows are translated
    data, where, length = C.create_string_buffer(size), PTR(), UINT()
    try:
        if not version.GetFileVersionInfoW(path, 0, size, data):
            return ""
        languages = [(0x0409, 0x04B0)]
        if version.VerQueryValueW(data, r"\VarFileInfo\Translation", C.byref(where), C.byref(length)) and length.value >= 4:
            pairs = (C.c_uint16 * (length.value // 2)).from_address(where.value)
            languages = [*zip(pairs[0::2], pairs[1::2]), *languages]
        for language, letters in languages:
            for field in ("FileDescription", "ProductName"):
                if version.VerQueryValueW(data, rf"\StringFileInfo\{language:04x}{letters:04x}\{field}", C.byref(where), C.byref(length)) and length.value > 1:
                    if text := C.wstring_at(where.value or 0).strip():
                        return text
        return ""
    finally:
        kernel32.SetThreadPreferredUILanguages(0, None, None)
