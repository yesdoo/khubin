"""The functions of Windows that the driver calls, each with its types: without them ctypes would cut every handle to 32 bit.

`tests/driver/win/check_tables.py` compares this list with Microsoft's metadata. Nothing is loaded before the first call, so that the modules
that import this can be read, and mostly tested, on any system.
"""
from __future__ import annotations

import ctypes as C
from typing import Any

from .names_com import COORD, FUNC, INT, POINT, PTR, RECT, UINT, WSTR

LONG_PTR, ULONG_PTR, WORD = C.c_ssize_t, C.c_size_t, C.c_uint16

EnumProc = FUNC(INT, PTR, LONG_PTR)


class SHELLEXECUTEINFO(C.Structure):
    _fields_ = [("cbSize", UINT), ("fMask", UINT), ("hwnd", PTR), ("lpVerb", WSTR), ("lpFile", WSTR), ("lpParameters", WSTR),
                ("lpDirectory", WSTR), ("nShow", INT), ("hInstApp", PTR), ("lpIDList", PTR), ("lpClass", WSTR), ("hkeyClass", PTR),
                ("dwHotKey", UINT), ("hIcon", PTR), ("hProcess", PTR)]


class PROCESSENTRY32(C.Structure):
    _fields_ = [("dwSize", UINT), ("cntUsage", UINT), ("th32ProcessID", UINT), ("th32DefaultHeapID", ULONG_PTR), ("th32ModuleID", UINT),
                ("cntThreads", UINT), ("th32ParentProcessID", UINT), ("pcPriClassBase", INT), ("dwFlags", UINT), ("szExeFile", C.c_wchar * 260)]


class CONSOLE_SCREEN_BUFFER_INFO(C.Structure):
    _fields_ = [("size", COORD), ("cursor", COORD), ("attributes", WORD), ("window", C.c_int16 * 4), ("largest", COORD)]


class FILETIME(C.Structure):
    _fields_ = [("low", UINT), ("high", UINT)]

    @property
    def ticks(self) -> int:
        """Of 100 nanoseconds."""
        return self.high << 32 | self.low


FUNCTIONS: dict[str, dict[str, tuple[Any, list]]] = {
    "user32": {
        "SetProcessDpiAwarenessContext": (INT, [PTR]),
        "EnumWindows": (INT, [EnumProc, LONG_PTR]),
        "EnumChildWindows": (INT, [PTR, EnumProc, LONG_PTR]),
        "FindWindowExW": (PTR, [PTR, PTR, WSTR, WSTR]),
        "GetForegroundWindow": (PTR, []),
        "AllowSetForegroundWindow": (INT, [UINT]),
        "GetAncestor": (PTR, [PTR, UINT]),
        "GetDlgItem": (PTR, [PTR, INT]),
        "GetWindow": (PTR, [PTR, UINT]),
        "GetWindowLongPtrW": (LONG_PTR, [PTR, INT]),
        "GetWindowRect": (INT, [PTR, PTR]),
        "GetWindowTextW": (INT, [PTR, PTR, INT]),
        "GetClassNameW": (INT, [PTR, PTR, INT]),
        "GetWindowThreadProcessId": (UINT, [PTR, PTR]),
        "IsWindowVisible": (INT, [PTR]),
        "IsIconic": (INT, [PTR]),
        "IsHungAppWindow": (INT, [PTR]),
        "GetDpiForWindow": (UINT, [PTR]),
        "WindowFromPoint": (PTR, [POINT]),
        "SendMessageTimeoutW": (LONG_PTR, [PTR, UINT, ULONG_PTR, LONG_PTR, UINT, UINT, PTR]),
    },
    "dwmapi": {"DwmGetWindowAttribute": (INT, [PTR, UINT, PTR, UINT])},
    "kernel32": {
        "OpenProcess": (PTR, [UINT, INT, UINT]),
        "CloseHandle": (INT, [PTR]),
        "QueryFullProcessImageNameW": (INT, [PTR, UINT, PTR, PTR]),
        "GetApplicationUserModelId": (UINT, [PTR, PTR, PTR]),
        "GetProcessTimes": (INT, [PTR, PTR, PTR, PTR, PTR]),
        "CreateToolhelp32Snapshot": (PTR, [UINT, UINT]),
        "Process32FirstW": (INT, [PTR, PTR]),
        "Process32NextW": (INT, [PTR, PTR]),
        "AttachConsole": (INT, [UINT]),
        "FreeConsole": (INT, []),
        "GetConsoleProcessList": (UINT, [PTR, UINT]),
        "GetConsoleWindow": (PTR, []),
        "GetConsoleTitleW": (UINT, [PTR, UINT]),
        "CreateFileW": (PTR, [WSTR, UINT, UINT, PTR, UINT, UINT, PTR]),
        "GetConsoleScreenBufferInfo": (INT, [PTR, PTR]),
        "ReadConsoleOutputCharacterW": (INT, [PTR, PTR, UINT, COORD, PTR]),
        "SetConsoleCtrlHandler": (INT, [PTR, INT]),
        "SetThreadPreferredUILanguages": (INT, [UINT, PTR, PTR]),
    },
    "version": {
        "GetFileVersionInfoSizeW": (UINT, [WSTR, PTR]),
        "GetFileVersionInfoW": (INT, [WSTR, UINT, UINT, PTR]),
        "VerQueryValueW": (INT, [PTR, WSTR, PTR, PTR]),
    },
    "shell32": {
        "SHGetKnownFolderItem": (INT, [PTR, INT, PTR, PTR, PTR]),
        "SHGetKnownFolderPath": (INT, [PTR, UINT, PTR, PTR]),
        "SHCreateItemFromParsingName": (INT, [WSTR, PTR, PTR, PTR]),
        "SHGetPropertyStoreForWindow": (INT, [PTR, PTR, PTR]),
        "ShellExecuteExW": (INT, [PTR]),
    },
    "shlwapi": {
        "AssocQueryStringW": (INT, [UINT, INT, WSTR, WSTR, PTR, PTR]),
        "AssocIsDangerous": (INT, [WSTR]),
    },
    "winmm": {"timeBeginPeriod": (UINT, [UINT])},
}


class Library:
    def __init__(self, name: str):
        self._name = name

    def __getattr__(self, function: str) -> Any:
        result, takes = FUNCTIONS[self._name][function]
        f = getattr(C.WinDLL(self._name, use_last_error=True), function)
        f.restype, f.argtypes = result, takes
        setattr(self, function, f)
        return f


user32, dwmapi, kernel32, version, shell32, shlwapi, winmm = map(Library, FUNCTIONS)


def text_from(call: Any, *before: Any, room: int = 512) -> str:
    """What a function writes into a buffer that it gets together with its length, as most of them do."""
    buffer = C.create_unicode_buffer(room)
    call(*before, buffer, room)
    return buffer.value
