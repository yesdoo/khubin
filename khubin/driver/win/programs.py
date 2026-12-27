"""Installed programs and their windows: which belongs to which, which one the person has chosen for something, and starting them.

For `Desktop` in this folder: the functions with the names of System in driver/system.py. Any thread may call them. `called` tells what the
driver's own list of windows has to say about one, so that every part of Khubin has the same name for a program.
"""
from __future__ import annotations

import ctypes as C
import os
import re
import sys
import threading
from pathlib import PureWindowsPath
from typing import TYPE_CHECKING, Callable, Sequence

from .. import a11y
from ..apps import local
from . import names_com as com
from .names_api import FILETIME, SHELLEXECUTEINFO, kernel32, shell32, shlwapi, user32
from .names_com import INT, LOCAL, PTR, UINT, VARIANT, Bstr, ComError, IUnknown, bstr_variant, create, guid, method
from .names_terminals import LOOKS, TERMINAL, shells_of, tabs_of
from .names_windows import class_of, program_of
from .programs_list import Program, about, id_of_process, id_of_window, in_apartment, known, name_of, owner, path_of, programs

if TYPE_CHECKING:
    from ..system import Window

__all__ = ["called", "cpu_seconds", "default_for", "in_front_of_terminal", "is_browser", "is_terminal", "owners", "programs", "runs_code", "start"]

PATIENCE = 1.5          # seconds in which something that cannot be started says so. A question of Windows to the person may take any time
EXPLORER = "Microsoft.Windows.Explorer"
# How one more window is asked for: the file ("" for that of the program itself) and its options. The others are simply started once more. Not the
# Explorer: its entry in the list only brings the window forward that is there (seen on Windows 11 25H2 and Server 2025).
NEW_WINDOW = {**dict.fromkeys(("chrome", "msedge", "brave", "vivaldi", "opera", "chromium"), ("", "--new-window")), "firefox": ("", "-new-window about:newtab"),
              "code": ("", "--new-window"), "explorer": ("", "")}
# The sorts of files that driver/apps_names.py names, as Windows calls them.
TYPES = {"text/plain": ".txt", "text/calendar": ".ics", "application/pdf": ".pdf", "image/png": ".png", "video/mp4": ".mp4",
         "application/vnd.oasis.opendocument.spreadsheet": ".xlsx", "application/vnd.oasis.opendocument.text": ".docx",
         "application/vnd.oasis.opendocument.presentation": ".pptx"}
IS_PROTOCOL, EXECUTABLE, APP_ID = 0x1000, 2, 21                 # ASSOCF_IS_PROTOCOL, ASSOCSTR_EXECUTABLE, ASSOCSTR_APPID
NO_ASYNC, NO_UI, LOG_USAGE = 0x100, 0x400, 0x04000000           # SEE_MASK_...
# What would run instead of being shown. AssocIsDangerous knows the usual ones and those the administrator has added.
RUNS = {".exe", ".com", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".msi", ".msp", ".msix", ".appx", ".scr", ".pif",
        ".cpl", ".msc", ".jar", ".reg", ".lnk", ".url", ".appref-ms", ".application", ".library-ms", ".search-ms", ".settingcontent-ms", ".gadget", ".inf",
        ".py", ".pyw", ".pyz", ".sh", ".iso", ".img", ".vhd", ".vhdx", ".diagcab", ".chm", ".website", ".xll", ".wll", ".msixbundle", ".appxbundle", ".appinstaller"}


# ------------------------------------------------------------------ which one


def called(window: int) -> tuple[str, tuple[str, str]]:
    """What a window's program is called, in English on every computer ("File Explorer"), and what tells whose it is (its id for the taskbar and its
    file): for Window.app and Window.names. An old console window is called after what runs in it, so it says besides that it is one. A window of
    Windows Terminal is called after both, or nobody would stay out of the Command Prompt in there: "Terminal (Command Prompt)"."""
    pid = program_of(window)
    path, app_id = path_of(pid), id_of_window(window) or id_of_process(pid)
    app = name_of(path, app_id)
    if class_of(window) == "ConsoleWindowClass" and app not in ("Command Prompt", "Windows PowerShell", "PowerShell"):
        app += " (console)"
    elif class_of(window) == TERMINAL and (shells := _shells(window)):
        app += f" ({', '.join(shells)})"
    return app, (app_id, path)


def _shells(window: int) -> list[str]:
    """What has been started in the tabs of a window, by the names that people know: "Command Prompt"."""
    found = []
    for tab, pid in tabs_of(window):
        path = path_of(pid)
        if path.lower().endswith("\\openconsole.exe"):
            if (tab, pid) not in _hosted and (shell := _ask_consoles(lambda c: c.shell(tab, pid))):
                _hosted[tab, pid] = shell
            path = _hosted.get((tab, pid), "")
        found.append(known(path, "")[0])
    return sorted(set(filter(None, found)))


def owners(w: Window, all_: dict[str, Program]) -> set[str]:
    """The ids of the programs a window can belong to. In a window of a terminal there is also what runs in its tabs: what was started as the
    Command Prompt shows up in Windows Terminal."""
    app_id, path = w.names if len(w.names) == 2 else called(w.id)[1]
    found = [owner(path, app_id, all_.values(), w.title)]
    if is_terminal(w):
        for path in map(path_of, shells_of(w.id)):
            if path.lower().endswith("\\openconsole.exe"):     # see names_terminals.tabs_of: then only the title tells, "Administrator: Command Prompt"
                found += [p for p in all_.values() if "TerminalEmulator" in p.categories and w.title.rpartition(": ")[2] in p.names]
            else:
                found.append(owner(path, "", all_.values()))
    return {p.id for p in found if p}


def is_browser(w: Window) -> bool:
    all_ = programs()
    return any("WebBrowser" in all_[id_].categories for id_ in owners(w, all_) if id_ in all_)


def default_for(what: str) -> str:
    """The id of the program the person has chosen for a kind of address ("https"), a sort of file ("text/plain") or a file, "" when there is none.
    Windows is asked, never its registry: where it keeps the choice has changed more than once."""
    a_file = bool(os.path.splitdrive(what)[0])
    if what == "inode/directory" or a_file and os.path.isdir(what):
        return EXPLORER
    what = os.path.splitext(what)[1] if a_file else TYPES.get(what, what)
    if not what or "/" in what:
        return ""
    flags, all_ = 0 if what.startswith(".") else IS_PROTOCOL, programs()
    if (id_ := _association(flags, APP_ID, what)) in all_:
        return id_
    p = owner(_association(flags, EXECUTABLE, what), id_, all_.values())
    return p.id if p else ""


def _association(flags: int, which: int, of: str) -> str:
    room, buffer = UINT(1024), C.create_unicode_buffer(1024)
    return buffer.value if shlwapi.AssocQueryStringW(flags, which, of, None, buffer, C.byref(room)) == 0 else ""


def runs_code(path: str) -> bool:
    drive, rest = os.path.splitdrive(path)
    if ":" in rest or drive.startswith(("\\\\", "//")):
        return True                                 # a second file hidden behind the first ("letter.docx:x.exe"), or one of another computer
    extension = os.path.splitext(rest.rstrip(" ."))[1].lower()
    return bool(extension) and (extension in RUNS | set(os.environ.get("PATHEXT", "").lower().split(";")) or bool(shlwapi.AssocIsDangerous(extension)))


# ------------------------------------------------------------------ starting


class _Dispatch(IUnknown):
    IID = "00020400-0000-0000-c000-000000000046"
    __slots__ = ()


class IShellWindows(_Dispatch):
    IID = "85cb6900-4d95-11cf-960c-0080c7f4ee85"
    __slots__ = ()
    FindWindowSW = method(15, PTR, PTR, INT, PTR, INT, gives=lambda: _Dispatch)


class IServiceProvider(IUnknown):
    IID = "6d5140c1-7436-11ce-8034-00aa006009fa"
    __slots__ = ()
    QueryService = method(3, PTR, PTR, gives=lambda: IShellBrowser)


class IShellBrowser(IUnknown):
    IID = "000214e2-0000-0000-c000-000000000046"
    __slots__ = ()
    QueryActiveShellView = method(15, gives=lambda: IShellView)


class IShellView(IUnknown):
    IID = "000214e3-0000-0000-c000-000000000046"
    __slots__ = ()
    GetItemObject = method(15, UINT, PTR, gives=lambda: _Dispatch)


class IShellFolderViewDual(_Dispatch):
    IID = "e7a1af80-4d96-11cf-960c-0080c7f4ee85"
    __slots__ = ()
    get_Application = method(7, gives=lambda: _Dispatch)


class IShellDispatch2(_Dispatch):
    IID = "a4c6892c-3ba9-11d2-9dea-00c04fb16162"
    __slots__ = ()
    ShellExecute = method(31, PTR, PTR, PTR, PTR, PTR)          # the last four are VARIANTs: see names_com.VARIANT


CLSID_ShellWindows, SID_STopLevelBrowser = "9ba05972-f6a8-11cf-a442-00a0c90a8f39", "4c96be40-915c-11cf-99d3-00aa004ae837"
THE_DESKTOP, WITH_OBJECT = 8, 1                                 # SWC_DESKTOP, SWFO_NEEDDISPATCH


def start(p: Program, addresses: Sequence[str] = (), new: bool = False, failed: Callable[[], None] = lambda: None) -> None:
    """See System.start. Whoever wants the new window to have the keyboard has had the last input: Windows gives it to nobody else."""
    file, arguments = _command(p, addresses, new)
    if os.path.splitdrive(file)[0] and not os.path.exists(file):
        raise FileNotFoundError(file)               # else the Explorer asks the person what to do about it

    def late(e: OSError) -> None:
        print(f"apps: {p.id} could not be started: {e}", file=sys.stderr, flush=True)
        failed()

    user32.AllowSetForegroundWindow(0xFFFFFFFF)     # until the next key or click of the person
    in_apartment(_execute, file, arguments, patience=PATIENCE, late=late)


def _command(p: Program, addresses: Sequence[str], new: bool) -> tuple[str, str]:
    if addresses:
        what = local(addresses[0]) or addresses[0]
        kind = what if os.path.splitdrive(what)[0] else what.partition(":")[0]
        if not p.target or default_for(kind) == p.id:
            return what, ""                         # Windows gives it to the program that the person has chosen
        return p.target, f'{p.arguments} "{what}"'.strip()          # neither an address that was checked nor a path can have a quotation mark in it
    if new and p.id.lower().startswith("microsoft.windowsterminal"):
        return "wt.exe", "-w new"
    if new and (more := NEW_WINDOW.get(p.runs)):
        return p.target, f"{p.arguments} {more[1]}".strip()         # which profile, for instance
    return "shell:AppsFolder\\" + p.id, ""


def _execute(file: str, arguments: str) -> None:
    """What a double click does. The Explorer is asked to do it, as if the person had: then it is not our child, does not end with us, and has
    nothing of our environment, our rights or our folder. Without an Explorer we do it ourselves."""
    try:
        windows = create(CLSID_ShellWindows, IShellWindows, LOCAL)
        nowhere, handle = VARIANT(), INT()
        desktop = windows.FindWindowSW(C.byref(nowhere), C.byref(nowhere), THE_DESKTOP, C.byref(handle), WITH_OBJECT)
        if desktop is None:
            raise ComError(0x80004005, "the desktop")
        browser = desktop.query(IServiceProvider).QueryService(C.byref(guid(SID_STopLevelBrowser)), C.byref(guid(IShellBrowser.IID)))
        view = browser.QueryActiveShellView().GetItemObject(0, C.byref(guid(_Dispatch.IID)))
        shell = view.query(IShellFolderViewDual).get_Application().query(IShellDispatch2)
    except (OSError, AttributeError) as e:
        print(f"apps: the Explorer is not to be had ({e}); starting it ourselves", file=sys.stderr, flush=True)
        return _execute_here(file, arguments)
    home = os.path.expanduser("~")
    with Bstr.of(file) as name, bstr_variant(arguments) as options, bstr_variant(home) as folder, bstr_variant("") as verb:
        shell.ShellExecute(name, options, folder, verb, C.byref(com.variant(1)))


def _execute_here(file: str, arguments: str) -> None:
    info = SHELLEXECUTEINFO(cbSize=C.sizeof(SHELLEXECUTEINFO), fMask=NO_ASYNC | NO_UI | LOG_USAGE, lpFile=file, lpParameters=arguments or None,
                            lpDirectory=os.path.expanduser("~"), nShow=1)
    if not shell32.ShellExecuteExW(C.byref(info)):
        raise OSError(C.get_last_error(), f"{file}: error {C.get_last_error()} of Windows")


# ------------------------------------------------------------------ terminals, processes


class Consoles(a11y.A11y):
    def runs(self, window: int) -> str | None:
        found = self._call("runs", 250, window=window)
        return found if isinstance(found, str) else None

    def shell(self, tab: int, pid: int) -> str:
        return self._call("shell", 250, tab=tab, pid=pid) or ""


_consoles: Consoles | None = None
_hosted: dict[tuple[int, int], str] = {}                        # tabs whose window belongs to OpenConsole.exe -> the shell in it
_starting = threading.Lock()


def is_terminal(w: Window) -> bool:
    return bool(LOOKS.match(class_of(w.id)))


def in_front_of_terminal(w: Window) -> str | None:
    """See System.in_front_of_terminal."""
    return _ask_consoles(lambda c: c.runs(w.id))


def _ask_consoles(what: Callable[[Consoles], str | None]) -> str | None:
    """A process of its own looks into the console: whoever has joined one is ended together with it when the person closes the window. It is started with
    the first terminal."""
    global _consoles
    with _starting:
        if _consoles is None:
            _consoles = Consoles([sys.executable, "-m", "khubin.driver.win.names_terminals"])
            _consoles.start()
    return what(_consoles)


def cpu_seconds(pid: int) -> float:
    def ask(process: int) -> float:
        born, gone, kernel, user = (FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(process, *map(C.byref, (born, gone, kernel, user))) or gone.ticks:
            return 0.0                              # somebody may still hold on to one that has ended
        return (kernel.ticks + user.ticks) / 1e7
    return about(pid, ask, 0.0)
