"""The programs that are installed on Windows, classic ones and those from the store: their names, how to start them, and which of them
a window belongs to. The counterpart of driver/apps_files.py and of the system's part of driver/apps.py.

Windows keeps one list of all of them, the folder AppsFolder that Start shows. Every entry has an id: that of the taskbar
(AppUserModelID), such as "Chrome" or "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App", or one made from the place of the file.
`shell:AppsFolder\\<id>` starts every kind of them.

Everything of the shell runs in short-lived threads with an apartment of their own, because many of its parts ask for that.
"""
from __future__ import annotations

import ctypes as C
import os
import re
import threading
import time
from functools import lru_cache
from pathlib import PureWindowsPath
from typing import Any, Callable, Iterable, NamedTuple

import com
from com import APARTMENT, NO_DDE, PROPERTYKEY, PTR, UINT, WSTR, VARIANT, ComError, IUnknown, TaskString, check, create, guid, method
from winapi import SHELLEXECUTEINFO, kernel32, shell32, shlwapi, version

IDS = {"ApplicationActivationManager": "45ba127d-10a8-46ea-8ab7-56ea9078943c", "FOLDERID_AppsFolder": "1e87508d-89c2-42f0-8a7e-645a0f50ca58",
       "FOLDERID_Programs": "a77f5d77-2e2b-44c3-a6a2-aba601054a51", "FOLDERID_CommonPrograms": "0139d44e-6afe-49f2-8690-3dafcae6ffb8",
       "BHID_EnumItems": "94f60519-2850-4924-aa5a-d15e84868039",
       "FOLDERID_Desktop": "b4bfcc3a-db2c-424c-b029-7fe99a87c641", "FOLDERID_Documents": "fdd39ad0-238f-46af-adb4-6c85480369c7",
       "FOLDERID_Downloads": "374de290-123f-4565-9164-39c4925e467b", "FOLDERID_Pictures": "33e28130-4e1e-4676-835a-98395c3bc3bb",
       "FOLDERID_Music": "4bd8d571-6d19-48d3-be97-422220080e43", "FOLDERID_Videos": "18989b1d-99b5-455b-841c-ab7c74e4ddfc"}
KEYS = {"PKEY_AppUserModel_ID": ("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3", 5), "PKEY_Link_TargetParsingPath": ("b9b4b3fc-2b51-4a42-b5d8-324146afcf25", 2),
        "PKEY_Link_Arguments": ("436f2667-14e2-4feb-b30a-146c53b5b674", 100)}
NUMBERS = {"SIGDN_NORMALDISPLAY": 0, "SIGDN_PARENTRELATIVEPARSING": 0x80018001, "SEE_MASK_NOASYNC": 0x100, "SEE_MASK_FLAG_NO_UI": 0x400,
           "SEE_MASK_FLAG_LOG_USAGE": 0x04000000, "ASSOCF_IS_PROTOCOL": 0x1000, "ASSOCSTR_EXECUTABLE": 2, "ASSOCSTR_FRIENDLYAPPNAME": 4,
           "ASSOCSTR_APPID": 21, "AO_NOERRORUI": 2, "MUI_LANGUAGE_NAME": 8}


class Program(NamedTuple):
    """The fields that driver/apps_names.py reads, and what Windows needs to start it."""
    id: str                         # its entry in AppsFolder
    name: str                       # as Start shows it, in the person's language
    names: tuple[str, ...]          # the same, and what else it is called: its English name
    english: str                    # one stable name for the AI, the guard and the list of forbidden programs
    target: str                     # the program file; "" for one from the store
    arguments: str
    categories: frozenset[str]      # words of the freedesktop menu, for the kinds in apps_names.py
    hidden: bool                    # not a program: a manual, a web page, an uninstaller
    kinds: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    terminal: bool = False

    @property
    def runs(self) -> str:
        return PureWindowsPath(self.target).stem

    @property
    def key(self) -> str:
        """What it is called in KNOWN, and by the kinds in apps_names.py: the same on every computer."""
        return family_of(self.id) if self.packaged else self.runs.lower() or self.id.lower()

    @property
    def exec(self) -> str:
        return self.target or self.id

    @property
    def wm_class(self) -> str:
        return ""

    @property
    def packaged(self) -> bool:
        return "!" in self.id


# ------------------------------------------------------------------ what Windows does not tell

# Programs of Windows itself, whose names are translated: the family of the package (or the id, or the file) -> English name, categories.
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
# How one more window is asked for: the file ("" for that of the program itself) and its options. The others are simply started once more. Not the
# Explorer: its entry in the list only brings the window forward that is there (seen on Windows 11 25H2 and Server 2025).
NEW_WINDOW = {**dict.fromkeys(("chrome", "msedge", "brave", "vivaldi", "opera", "chromium"), ("", "--new-window")), "firefox": ("", "-new-window about:newtab"),
              "code": ("", "--new-window"), "microsoft.windowsterminal": ("wt.exe", "-w new"), "explorer": ("", "")}
# These run many things. With options in the shortcut, one of their windows says nothing about which: every console of the administration is an mmc.exe.
HOSTS = set("mmc rundll32 javaw java pythonw python pyw py cmd powershell pwsh msiexec explorer control wscript cscript mshta conhost wsl bash".split())
NO_PROGRAM = re.compile(r"\buninstall|ถอนการติดตั้ง|\breadme\b|\brelease notes\b|\blicen[cs]e\b|\bmanual\b|\bdocumentation\b|\bwebsite\b", re.I)
DOCUMENT = re.compile(r"\.(?:html?|url|pdf|txt|chm|hlp|rtf|md|docx?|ini|log)$|^https?:", re.I)


def family_of(id_: str) -> str:
    """The name of a package without its version and its maker's number, or the whole id of a classic program."""
    return id_.partition("!")[0].rsplit("_", 1)[0].lower()


def known(target: str, id_: str, arguments: str = "") -> tuple[str, str]:
    """English name and categories. With arguments the same file is something else: a web page that runs as a program, a prompt for developers.
    But Chrome and Edge write into their own shortcuts by now where these lie, and which profile they are for."""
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


class IApplicationActivationManager(IUnknown):
    IID = "2e941141-7f97-4756-ba1d-9decde894a3d"
    __slots__ = ()
    ActivateApplication = method(3, WSTR, WSTR, UINT, gives=UINT)


@lru_cache
def _key(name: str) -> PROPERTYKEY:
    return com.key(*KEYS[name])


def in_apartment(work: Callable[..., Any], *args: Any) -> Any:
    """Run something of the shell in a thread of its own, as its parts want it. All its objects are gone when that thread ends."""
    box: list = []

    def run() -> None:
        try:
            com.begin(APARTMENT | NO_DDE)
            box.append((work(*args), None))
        except Exception as e:
            e.__traceback__ = None                  # it would keep the objects alive beyond this thread
            box.append((None, e))
        com.OS.CoUninitialize()

    t = threading.Thread(target=run, name="shell", daemon=True)
    t.start()
    t.join()
    value, error = box[0]
    if error:
        raise error
    return value


# ------------------------------------------------------------------ all of them


_lock = threading.Lock()
_programs: dict[str, Program] = {}
_read_at = -1e9
FRESH = 60.0            # seconds after which the list is read again when somebody asks


def programs(fresh: bool = False) -> dict[str, Program]:
    """Everything that Start knows, by id, always the same object until it is read again. Reading takes some tenths of a second. So what is known
    is told at once, and when it is old, it is read again meanwhile. `fresh`: wait for that, before saying that there is no such program."""
    global _read_at
    if fresh or not _programs:
        return _read_again()
    if time.monotonic() - _read_at > FRESH:
        _read_at = time.monotonic()
        threading.Thread(target=_read_again, name="programs", daemon=True).start()
    return _programs


def _read_again() -> dict[str, Program]:
    global _programs, _read_at
    with _lock:
        _programs, _read_at = in_apartment(_read), time.monotonic()
        name_of.cache_clear()
        return _programs


def _read() -> dict[str, Program]:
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
        id_ = item.text("PKEY_AppUserModel_ID") or item.GetDisplayName(NUMBERS["SIGDN_PARENTRELATIVEPARSING"])
        if id_ and name:
            found[id_] = entry(id_, name, target, arguments, english.get(id_) or english.get(target.lower() + "|" + arguments, ""))
    order = {k: n for n, k in enumerate(KNOWN)}     # of two that do the same, the newer one of Windows: Terminal before Command Prompt
    return dict(sorted(found.items(), key=lambda f: (order.get(f[1].key, len(order)), f[1].name.lower())))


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
    """Where one of the folders is that Windows knows by an id. A person may have moved "Documents" to another drive."""
    out = PTR()
    return com.take_task_string(out.value) if shell32.SHGetKnownFolderPath(C.byref(guid(IDS[name])), 0, None, C.byref(out)) >= 0 else ""


def _shortcuts() -> Iterable[str]:
    for name in ("FOLDERID_Programs", "FOLDERID_CommonPrograms"):
        for where, _, files in os.walk(folder_of(name)):
            yield from (os.path.join(where, f) for f in files if f.lower().endswith(".lnk"))


# ------------------------------------------------------------------ what a process and a window say about their program


def path_of(pid: int) -> str:
    process = kernel32.OpenProcess(0x1000, 0, pid)          # PROCESS_QUERY_LIMITED_INFORMATION: works for elevated ones too
    if not process:
        return ""
    try:
        room, buffer = UINT(2048), C.create_unicode_buffer(2048)
        return buffer.value if kernel32.QueryFullProcessImageNameW(process, 0, buffer, C.byref(room)) else ""
    finally:
        kernel32.CloseHandle(process)


def for_a_console(path: str) -> bool:
    """Does this program file ask for a console, as cmd, python and node do? That is a number in its head (IMAGE_SUBSYSTEM_WINDOWS_CUI). Its window is then
    one of Windows Terminal when that is the person's choice, which it is on a new Windows 11."""
    try:
        with open(path.strip('"'), "rb") as f:
            head = f.read(4096)
    except OSError:
        return False
    at = int.from_bytes(head[0x3C:0x40], "little")
    return head[at:at + 4] == b"PE\0\0" and head[at + 0x5C:at + 0x5E] == b"\3\0"


def id_of_process(pid: int) -> str:
    """Only programs with a package have one that others may ask for: those from the store, and the newer ones of Windows."""
    process = kernel32.OpenProcess(0x1000, 0, pid)
    if not process:
        return ""
    try:
        room, buffer = UINT(256), C.create_unicode_buffer(256)
        return buffer.value if kernel32.GetApplicationUserModelId(process, C.byref(room), buffer) == 0 else ""
    finally:
        kernel32.CloseHandle(process)


def id_of_window(h: int) -> str:
    """What a program has said about this one window: browsers do that for every web page that runs as a program, and so does the frame
    around a program from the store. The calling thread must have begun with COM."""
    out = PTR()
    if shell32.SHGetPropertyStoreForWindow(h, C.byref(guid(IPropertyStore.IID)), C.byref(out)) < 0:
        return ""
    value = VARIANT()
    try:
        IPropertyStore(out.value).GetValue(C.byref(_key("PKEY_AppUserModel_ID")), C.byref(value))
    except ComError:
        return ""
    return com.take_variant(value, "PropVariantClear") or ""


def fits(p: Program, path: str, app_id: str) -> int:
    """How sure it is that a window with this program file and id belongs to a program; 0: it does not."""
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
    if has == wants:
        return 80 if not p.arguments else 0 if stem in HOSTS else 40
    if not below:
        return 0
    if file == wanted:
        return 30                                   # the version stands in the path: app-1.0.9
    name = re.sub(r"\W", "", p.english).lower()     # another file starts it: LineLauncher.exe LINE.exe, steam.exe steamwebhelper.exe
    return 20 if len(name) > 2 and stem.startswith(name) else 0


def owner(path: str, app_id: str, all_: Iterable[Program]) -> Program | None:
    """The program of a window, None when none fits."""
    best = max(((fits(p, path, app_id), not p.hidden, p) for p in all_), key=lambda f: f[:2], default=(0, False, None))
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
    kernel32.SetThreadPreferredUILanguages(NUMBERS["MUI_LANGUAGE_NAME"], C.create_unicode_buffer("en-US\0"), None)     # programs of Windows are translated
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


# ------------------------------------------------------------------ starting


class NotStarted(OSError):
    """`code`: the number of the error of Windows. 1223: the person has said no to the question of Windows."""

    def __init__(self, what: str, code: int):
        super().__init__(f"{what}: error {code}")
        self.code = code


def shell_execute(file: str, arguments: str = "", folder: str = "") -> None:
    """What a double click does. Call it through `in_apartment`. It asks for administrator's rights when the program needs them, on a
    screen of its own that nobody but the person can use."""
    info = SHELLEXECUTEINFO(cbSize=C.sizeof(SHELLEXECUTEINFO), fMask=NUMBERS["SEE_MASK_NOASYNC"] | NUMBERS["SEE_MASK_FLAG_NO_UI"] | NUMBERS["SEE_MASK_FLAG_LOG_USAGE"],
                            lpFile=file, lpParameters=arguments or None, lpDirectory=folder or None, nShow=1)
    if not shell32.ShellExecuteExW(C.byref(info)):
        raise NotStarted(file, C.get_last_error())


def start(p: Program, new: bool = False) -> int:
    """Start a program, `new`: one more window of it. Returns its process where Windows tells it (store programs), else 0. The caller has let
    the next window come forward: windows_win.let_next_come_forward."""
    if new and (more := NEW_WINDOW.get(p.runs.lower()) or NEW_WINDOW.get(family_of(p.id))):
        try:
            in_apartment(shell_execute, more[0] or p.target, " ".join(o for o in ("" if more[0] else p.arguments, more[1]) if o))      # which profile, for instance
            return 0
        except NotStarted:
            pass                                    # the short name of a store program can be switched off
    if p.packaged:
        try:
            return in_apartment(_activate, p.id)
        except ComError:
            pass                                    # some entries of the list have an id with "!" and are none; the way below knows them all
    in_apartment(shell_execute, "shell:AppsFolder\\" + p.id)
    return 0


def _activate(id_: str) -> int:
    return create(IDS["ApplicationActivationManager"], IApplicationActivationManager, com.INPROC | com.LOCAL).ActivateApplication(
        id_, None, NUMBERS["AO_NOERRORUI"])


def open_address(url: str) -> None:
    """An address that has been checked (`checked` in driver/apps.py), in the program the person has chosen for it."""
    in_apartment(shell_execute, url)


def open_path(path: str) -> None:
    in_apartment(shell_execute, path)


# ------------------------------------------------------------------ the person's own choice


# The types that driver/apps_names.py names, as Windows calls them.
TYPES = {"text/plain": ".txt", "text/calendar": ".ics", "application/pdf": ".pdf", "image/png": ".png", "video/mp4": ".mp4",
         "application/vnd.oasis.opendocument.spreadsheet": ".xlsx", "application/vnd.oasis.opendocument.text": ".docx",
         "application/vnd.oasis.opendocument.presentation": ".pptx"}


def default_for(type_: str) -> str:
    """The id of the program that the person has chosen for a type of file or address, "" when it is not known. Windows is asked, never
    its registry: where it keeps the choice has changed more than once."""
    if type_ == "inode/directory":
        return "Microsoft.Windows.Explorer"
    protocol = type_.startswith("x-scheme-handler/")
    what = type_.rpartition("/")[2] if protocol else TYPES.get(type_, type_)
    flags = NUMBERS["ASSOCF_IS_PROTOCOL"] if protocol else 0
    all_ = programs()
    if (id_ := _association(flags, NUMBERS["ASSOCSTR_APPID"], what)) in all_:
        return id_
    p = owner(_association(flags, NUMBERS["ASSOCSTR_EXECUTABLE"], what), id_, all_.values())
    return p.id if p else ""


def _association(flags: int, what: int, of: str) -> str:
    room, buffer = UINT(1024), C.create_unicode_buffer(1024)
    return buffer.value if shlwapi.AssocQueryStringW(flags, what, of, None, buffer, C.byref(room)) == 0 else ""


# ------------------------------------------------------------------ files

# What would run instead of being shown. AssocIsDangerous knows the usual ones and those the administrator has added.
RUNS = {".exe", ".com", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".msi", ".msp", ".msix", ".appx", ".scr", ".pif",
        ".cpl", ".msc", ".jar", ".reg", ".lnk", ".url", ".appref-ms", ".application", ".library-ms", ".search-ms", ".settingcontent-ms", ".gadget", ".inf",
        ".py", ".pyw", ".pyz", ".sh", ".iso", ".img", ".vhd", ".vhdx", ".diagcab", ".chm", ".website", ".xll", ".wll"}


def own_folders() -> list[str]:
    """The person's own folder, and the ones of theirs that they have moved to another place."""
    moved = [folder_of("FOLDERID_" + n) for n in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos")]
    return [f for f in (os.path.expanduser("~"), *moved) if f]


def may_open(path: str, homes: Iterable[str] | None = None) -> str:
    """Why a file is not opened, "" when it may be. Only what the person sees in their own folders, and nothing that would run."""
    real = os.path.realpath(path)
    if real.startswith("\\\\") or ":" in os.path.splitdrive(real)[1]:
        return "files of other computers and hidden streams are not opened"
    home = next((h for h in map(os.path.realpath, homes or own_folders()) if (os.path.normcase(real) + os.sep).startswith(os.path.normcase(h) + os.sep)), "")
    if not home:
        return "only files in the home folder are opened"
    if not os.path.exists(real):
        return "there is no such file"
    at = home
    for part in os.path.relpath(real, home).split(os.sep):
        at = os.path.join(at, part)
        attributes = kernel32.GetFileAttributesW(at)
        if part not in (".", "") and (part.startswith(".") or attributes != 0xFFFFFFFF and attributes & 0x6):       # hidden, system: AppData is
            return "hidden files are not opened"
    extension = os.path.splitext(real.rstrip(" ."))[1].lower()
    runs = RUNS | set(os.environ.get("PATHEXT", "").lower().split(";"))
    if extension and not os.path.isdir(real) and (extension in runs or shlwapi.AssocIsDangerous(extension)):
        return "programs are not started this way"
    return ""
