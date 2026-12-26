"""The functions of Windows that the driver calls, each with its types: without them ctypes would cut every handle to 32 bit.

`tests/check_tables.py` compares this list with Microsoft's metadata. Nothing is loaded before the first call, so that the modules
that import this can be read, and mostly tested, on any system.
"""
from __future__ import annotations

import ctypes as C
from typing import Any

from com import FUNC, INT, POINT, PTR, RECT, UINT, WSTR

LONG_PTR, ULONG_PTR, WORD = C.c_ssize_t, C.c_size_t, C.c_uint16

EnumProc = FUNC(INT, PTR, LONG_PTR)


class GUITHREADINFO(C.Structure):
    _fields_ = [("cbSize", UINT), ("flags", UINT), ("hwndActive", PTR), ("hwndFocus", PTR), ("hwndCapture", PTR),
                ("hwndMenuOwner", PTR), ("hwndMoveSize", PTR), ("hwndCaret", PTR), ("rcCaret", RECT)]


class MOUSEINPUT(C.Structure):
    _fields_ = [("dx", INT), ("dy", INT), ("mouseData", UINT), ("dwFlags", UINT), ("time", UINT), ("dwExtraInfo", ULONG_PTR)]


class INPUT(C.Structure):
    """Only the part for the mouse, which is the largest one. That for a key (type 1) lies over it: its code over dx, its flags over dy."""
    _fields_ = [("type", UINT), ("mi", MOUSEINPUT)]


class SHELLEXECUTEINFO(C.Structure):
    _fields_ = [("cbSize", UINT), ("fMask", UINT), ("hwnd", PTR), ("lpVerb", WSTR), ("lpFile", WSTR), ("lpParameters", WSTR),
                ("lpDirectory", WSTR), ("nShow", INT), ("hInstApp", PTR), ("lpIDList", PTR), ("lpClass", WSTR), ("hkeyClass", PTR),
                ("dwHotKey", UINT), ("hIcon", PTR), ("hProcess", PTR)]


class PROCESSENTRY32(C.Structure):
    _fields_ = [("dwSize", UINT), ("cntUsage", UINT), ("th32ProcessID", UINT), ("th32DefaultHeapID", ULONG_PTR), ("th32ModuleID", UINT),
                ("cntThreads", UINT), ("th32ParentProcessID", UINT), ("pcPriClassBase", INT), ("dwFlags", UINT), ("szExeFile", C.c_wchar * 260)]


FUNCTIONS: dict[str, dict[str, tuple[Any, list]]] = {
    "user32": {
        "SetProcessDpiAwarenessContext": (INT, [PTR]),
        "EnumWindows": (INT, [EnumProc, LONG_PTR]),
        "EnumChildWindows": (INT, [PTR, EnumProc, LONG_PTR]),
        "FindWindowExW": (PTR, [PTR, PTR, WSTR, WSTR]),
        "GetForegroundWindow": (PTR, []),
        "SetForegroundWindow": (INT, [PTR]),
        "AllowSetForegroundWindow": (INT, [UINT]),
        "GetLastActivePopup": (PTR, [PTR]),
        "GetAncestor": (PTR, [PTR, UINT]),
        "GetWindow": (PTR, [PTR, UINT]),
        "GetShellWindow": (PTR, []),
        "GetDlgItem": (PTR, [PTR, INT]),
        "GetWindowLongPtrW": (LONG_PTR, [PTR, INT]),
        "GetWindowRect": (INT, [PTR, PTR]),
        "GetWindowTextW": (INT, [PTR, PTR, INT]),
        "GetClassNameW": (INT, [PTR, PTR, INT]),
        "GetWindowThreadProcessId": (UINT, [PTR, PTR]),
        "GetGUIThreadInfo": (INT, [UINT, PTR]),
        "IsWindow": (INT, [PTR]),
        "IsWindowVisible": (INT, [PTR]),
        "IsIconic": (INT, [PTR]),
        "IsHungAppWindow": (INT, [PTR]),
        "GetDpiForWindow": (UINT, [PTR]),
        "ShowWindowAsync": (INT, [PTR, INT]),
        "WindowFromPoint": (PTR, [POINT]),
        "SendMessageTimeoutW": (LONG_PTR, [PTR, UINT, ULONG_PTR, LONG_PTR, UINT, UINT, PTR]),
        "SendInput": (UINT, [UINT, PTR, INT]),
        "SetCursorPos": (INT, [INT, INT]),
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
        "GetConsoleTitleW": (UINT, [PTR, UINT]),
        "SetConsoleCtrlHandler": (INT, [PTR, INT]),
        "SetThreadPreferredUILanguages": (INT, [UINT, PTR, PTR]),
        "LoadLibraryExW": (PTR, [WSTR, PTR, UINT]),
        "FreeLibrary": (INT, [PTR]),
        "GetFileAttributesW": (UINT, [WSTR]),
    },
    "advapi32": {
        "OpenProcessToken": (INT, [PTR, UINT, PTR]),
        "GetTokenInformation": (INT, [PTR, INT, PTR, UINT, PTR]),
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
        "SHGetLocalizedName": (INT, [WSTR, PTR, UINT, PTR]),
        "ShellExecuteExW": (INT, [PTR]),
        "SetCurrentProcessExplicitAppUserModelID": (INT, [WSTR]),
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


user32, dwmapi, kernel32, advapi32, version, shell32, shlwapi, winmm = map(Library, FUNCTIONS)


def text_from(call: Any, *before: Any, room: int = 512) -> str:
    """What a function writes into a buffer that it gets together with its length, as most of them do."""
    buffer = C.create_unicode_buffer(room)
    call(*before, buffer, room)
    return buffer.value
