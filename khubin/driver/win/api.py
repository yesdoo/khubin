"""The functions of Windows that the driver needs, through ctypes, each with its types: without them ctypes would cut every handle to 32
bits. So nothing is called that does not stand in this table. Nothing in here has an opinion.

All sizes are written out (c_uint32, not c_ulong), so that the layouts can be checked on Linux too, where a long has 64 bits. Only 64 bit
Windows. Handles come back as int, or None for "none". Nothing is loaded before the first call, so all of this can be read, and tested, elsewhere.
"""
from __future__ import annotations

import ctypes as C
import sys
from typing import Any

BOOL = LONG = INT = C.c_int32
DWORD = UINT = ULONG = C.c_uint32
WORD = USHORT = ATOM = C.c_uint16
SHORT = C.c_int16
HANDLE = HWND = HKL = PTR = C.c_void_p
SIZE = ULONG_PTR = WPARAM = C.c_size_t
LPARAM = LRESULT = C.c_ssize_t
TEXT = C.c_wchar_p
P = C.POINTER
FUNC = getattr(C, "WINFUNCTYPE", C.CFUNCTYPE)           # on 64 bit Windows there is only one calling convention

WNDPROC = FUNC(LRESULT, HWND, UINT, WPARAM, LPARAM)
WINEVENTPROC = FUNC(None, HANDLE, DWORD, HWND, LONG, LONG, DWORD, DWORD)
WNDENUMPROC = FUNC(BOOL, HWND, LPARAM)
MONITORENUMPROC = FUNC(BOOL, HANDLE, HANDLE, PTR, LPARAM)


class POINT(C.Structure):
    _fields_ = [("x", LONG), ("y", LONG)]


class RECT(C.Structure):
    _fields_ = [("left", LONG), ("top", LONG), ("right", LONG), ("bottom", LONG)]


# ---------------------------------------------------------------- sending


class MOUSEINPUT(C.Structure):
    _fields_ = [("dx", LONG), ("dy", LONG), ("mouseData", DWORD), ("dwFlags", DWORD), ("time", DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(C.Structure):
    _fields_ = [("wVk", WORD), ("wScan", WORD), ("dwFlags", DWORD), ("time", DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(C.Structure):
    _fields_ = [("uMsg", DWORD), ("wParamL", WORD), ("wParamH", WORD)]


class _INPUT(C.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(C.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", DWORD), ("u", _INPUT)]


INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x1, 0x2, 0x4, 0x8, 0x10
MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x20, 0x40, 0x800, 0x1000
MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_ABSOLUTE = 0x4000, 0x8000
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, KEYEVENTF_SCANCODE = 0x1, 0x2, 0x4, 0x8
WHEEL_DELTA = 120

# ---------------------------------------------------------------- noticing


class RAWINPUTDEVICE(C.Structure):
    _fields_ = [("usUsagePage", USHORT), ("usUsage", USHORT), ("dwFlags", DWORD), ("hwndTarget", HWND)]


class RAWINPUTHEADER(C.Structure):
    _fields_ = [("dwType", DWORD), ("dwSize", DWORD), ("hDevice", HANDLE), ("wParam", WPARAM)]


class _BUTTONS(C.Structure):
    _fields_ = [("usButtonFlags", USHORT), ("usButtonData", USHORT)]


class _ULBUTTONS(C.Union):
    _anonymous_ = ("s",)
    _fields_ = [("ulButtons", ULONG), ("s", _BUTTONS)]


class RAWMOUSE(C.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("usFlags", USHORT), ("u", _ULBUTTONS), ("ulRawButtons", ULONG), ("lLastX", LONG), ("lLastY", LONG),
                ("ulExtraInformation", ULONG)]


class RAWKEYBOARD(C.Structure):
    _fields_ = [("MakeCode", USHORT), ("Flags", USHORT), ("Reserved", USHORT), ("VKey", USHORT), ("Message", UINT),
                ("ExtraInformation", ULONG)]


class _RAWDATA(C.Union):
    _fields_ = [("mouse", RAWMOUSE), ("keyboard", RAWKEYBOARD)]


class RAWINPUT(C.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("header", RAWINPUTHEADER), ("data", _RAWDATA)]


RIM_TYPEMOUSE, RIM_TYPEKEYBOARD = 0, 1
RID_INPUT = 0x10000003
USAGE_PAGE_GENERIC, USAGE_MOUSE, USAGE_KEYBOARD = 1, 2, 6
RIDEV_REMOVE, RIDEV_INPUTSINK = 0x1, 0x100
MOUSE_MOVE_ABSOLUTE, MOUSE_VIRTUAL_DESKTOP = 0x1, 0x2
RI_KEY_BREAK, RI_KEY_E0 = 0x1, 0x2
RI_LEFT_DOWN, RI_RIGHT_DOWN, RI_MIDDLE_DOWN, RI_4_DOWN, RI_5_DOWN, RI_WHEEL, RI_HWHEEL = 0x1, 0x4, 0x10, 0x40, 0x100, 0x400, 0x800


class MSG(C.Structure):
    _fields_ = [("hwnd", HWND), ("message", UINT), ("wParam", WPARAM), ("lParam", LPARAM), ("time", DWORD), ("pt", POINT)]


class WNDCLASSEXW(C.Structure):
    _fields_ = [("cbSize", UINT), ("style", UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", INT), ("cbWndExtra", INT),
                ("hInstance", HANDLE), ("hIcon", HANDLE), ("hCursor", HANDLE), ("hbrBackground", HANDLE), ("lpszMenuName", TEXT),
                ("lpszClassName", TEXT), ("hIconSm", HANDLE)]


WM_NULL, WM_INPUT, WM_TIMER, WM_HOTKEY, WM_APP = 0x0, 0xFF, 0x113, 0x312, 0x8000
WM_GETTEXT, WM_GETTEXTLENGTH, WM_CHAR, EM_GETSEL, EM_SETSEL, EM_GETPASSWORDCHAR = 0xD, 0xE, 0x102, 0xB0, 0xB1, 0xD2
PM_NOREMOVE, PM_REMOVE, QS_ALLINPUT = 0x0, 0x1, 0x1CFF
HWND_MESSAGE = -3
WS_POPUP, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000000, 0x80, 0x08000000
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_DESKTOPSWITCH, WINEVENT_OUTOFCONTEXT = 0x3, 0x20, 0x0

# ---------------------------------------------------------------- windows, sessions, rights, power, the clipboard


class GUITHREADINFO(C.Structure):
    _fields_ = [("cbSize", DWORD), ("flags", DWORD), ("hwndActive", HWND), ("hwndFocus", HWND), ("hwndCapture", HWND),
                ("hwndMenuOwner", HWND), ("hwndMoveSize", HWND), ("hwndCaret", HWND), ("rcCaret", RECT)]


class SID_AND_ATTRIBUTES(C.Structure):          # TOKEN_MANDATORY_LABEL is nothing but one of these
    _fields_ = [("Sid", PTR), ("Attributes", DWORD)]


class WTSINFOEX_HEAD(C.Structure):
    """The beginning of WTSINFOEXW. After the level, an 8 byte boundary."""
    _fields_ = [("Level", DWORD), ("_", DWORD), ("SessionId", ULONG), ("SessionState", INT), ("SessionFlags", LONG)]


class _DETAILED(C.Structure):
    _fields_ = [("LocalizedReasonModule", HANDLE), ("LocalizedReasonId", ULONG), ("ReasonStringCount", ULONG), ("ReasonStrings", PTR)]


class _REASON(C.Union):
    _fields_ = [("Detailed", _DETAILED), ("SimpleReasonString", TEXT)]


class REASON_CONTEXT(C.Structure):
    _anonymous_ = ("Reason",)
    _fields_ = [("Version", ULONG), ("Flags", DWORD), ("Reason", _REASON)]


class PROCESS_POWER_THROTTLING_STATE(C.Structure):
    _fields_ = [("Version", ULONG), ("ControlMask", ULONG), ("StateMask", ULONG)]


GUI_INMENUMODE, GUI_SYSTEMMENUMODE, GUI_POPUPMENUMODE = 0x4, 0x8, 0x10
SMTO_ABORTIFHUNG, SW_RESTORE, GA_ROOT, UOI_IO = 0x2, 9, 2, 6
SM_CXSCREEN, SM_CYSCREEN, SM_SWAPBUTTON, SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 0, 1, 23, 76, 77, 78, 79
PROCESS_QUERY_LIMITED_INFORMATION, TOKEN_QUERY, TokenIntegrityLevel = 0x1000, 0x8, 25
WTSSessionInfoEx, WTS_CURRENT_SESSION, WTSActive, WTS_SESSIONSTATE_LOCK = 25, 0xFFFFFFFF, 0, 0
PowerRequestDisplayRequired, PowerRequestSystemRequired, POWER_REQUEST_CONTEXT_SIMPLE_STRING = 0, 1, 0x1
ProcessPowerThrottling, POWER_THROTTLING_EXECUTION_SPEED, POWER_THROTTLING_IGNORE_TIMER_RESOLUTION = 4, 0x1, 0x4
ABOVE_NORMAL_PRIORITY_CLASS = 0x8000
CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x2
PER_MONITOR_AWARE_V2 = -4
MAPVK_VK_TO_VSC_EX = 4
INVALID_HANDLE = C.c_void_p(-1).value
ERROR_ACCESS_DENIED, ERROR_HOTKEY_ALREADY_REGISTERED = 5, 1409

# ---------------------------------------------------------------- functions

TABLE: dict[str, dict[str, tuple[Any, ...]]] = {        # library: function: (gives, takes...)
    "user32": {
        # sending
        "SendInput": (UINT, UINT, P(INPUT), INT),
        "GetCursorPos": (BOOL, P(POINT)),
        "GetClipCursor": (BOOL, P(RECT)),
        "GetSystemMetrics": (INT, INT),
        "GetAsyncKeyState": (SHORT, INT),
        "GetKeyboardLayout": (HKL, DWORD),
        "GetKeyboardLayoutList": (INT, INT, P(HKL)),
        "VkKeyScanExW": (SHORT, C.c_wchar, HKL),
        "MapVirtualKeyExW": (UINT, UINT, UINT, HKL),
        # noticing
        "RegisterRawInputDevices": (BOOL, P(RAWINPUTDEVICE), UINT, UINT),
        "GetRawInputBuffer": (UINT, PTR, P(UINT), UINT),
        "GetRawInputData": (UINT, HANDLE, UINT, PTR, P(UINT), UINT),
        "RegisterHotKey": (BOOL, HWND, INT, UINT, UINT),
        "UnregisterHotKey": (BOOL, HWND, INT),
        "RegisterClassExW": (ATOM, P(WNDCLASSEXW)),
        "CreateWindowExW": (HWND, DWORD, TEXT, TEXT, DWORD, INT, INT, INT, INT, HWND, HANDLE, HANDLE, PTR),
        "DestroyWindow": (BOOL, HWND),
        "DefWindowProcW": (LRESULT, HWND, UINT, WPARAM, LPARAM),
        "PeekMessageW": (BOOL, P(MSG), HWND, UINT, UINT, UINT),
        "GetMessageW": (BOOL, P(MSG), HWND, UINT, UINT),
        "DispatchMessageW": (LRESULT, P(MSG)),
        "PostMessageW": (BOOL, HWND, UINT, WPARAM, LPARAM),
        "PostQuitMessage": (None, INT),
        "SetTimer": (WPARAM, HWND, WPARAM, UINT, PTR),
        "KillTimer": (BOOL, HWND, WPARAM),
        "MsgWaitForMultipleObjectsEx": (DWORD, DWORD, P(HANDLE), DWORD, DWORD, DWORD),
        "SetWinEventHook": (HANDLE, DWORD, DWORD, HANDLE, WINEVENTPROC, DWORD, DWORD, DWORD),
        "UnhookWinEvent": (BOOL, HANDLE),
        # windows
        "EnumWindows": (BOOL, WNDENUMPROC, LPARAM),
        "EnumChildWindows": (BOOL, HWND, WNDENUMPROC, LPARAM),
        "FindWindowExW": (HWND, HWND, HWND, TEXT, TEXT),
        "GetForegroundWindow": (HWND,),
        "SetForegroundWindow": (BOOL, HWND),
        "AllowSetForegroundWindow": (BOOL, DWORD),
        "SwitchToThisWindow": (None, HWND, BOOL),
        "GetWindowThreadProcessId": (DWORD, HWND, P(DWORD)),
        "GetClassNameW": (INT, HWND, PTR, INT),
        "GetWindowTextW": (INT, HWND, PTR, INT),
        "GetWindowLongPtrW": (LPARAM, HWND, INT),
        "GetWindowRect": (BOOL, HWND, P(RECT)),
        "GetWindowRgn": (INT, HWND, HANDLE),
        "GetWindow": (HWND, HWND, UINT),
        "GetDlgItem": (HWND, HWND, INT),
        "WindowFromPoint": (HWND, POINT),
        "GetAncestor": (HWND, HWND, UINT),
        "GetLastActivePopup": (HWND, HWND),
        "IsIconic": (BOOL, HWND),
        "IsWindow": (BOOL, HWND),
        "IsWindowVisible": (BOOL, HWND),
        "ShowWindowAsync": (BOOL, HWND, INT),
        "SendMessageTimeoutW": (LRESULT, HWND, UINT, WPARAM, LPARAM, UINT, UINT, P(ULONG_PTR)),
        "GetGUIThreadInfo": (BOOL, DWORD, P(GUITHREADINFO)),
        "GetThreadDesktop": (HANDLE, DWORD),
        "GetUserObjectInformationW": (BOOL, HANDLE, INT, PTR, DWORD, P(DWORD)),
        "SetWindowDisplayAffinity": (BOOL, HWND, DWORD),
        "GetWindowDisplayAffinity": (BOOL, HWND, P(DWORD)),
        # the screen
        "SetProcessDpiAwarenessContext": (BOOL, HANDLE),
        "GetThreadDpiAwarenessContext": (HANDLE,),
        "AreDpiAwarenessContextsEqual": (BOOL, HANDLE, HANDLE),
        "EnumDisplayMonitors": (BOOL, HANDLE, PTR, MONITORENUMPROC, LPARAM),
        "GetMonitorInfoW": (BOOL, HANDLE, PTR),
        "MonitorFromPoint": (HANDLE, POINT, DWORD),
        "GetDC": (HANDLE, HWND),
        "ReleaseDC": (INT, HWND, HANDLE),
        "GetDisplayConfigBufferSizes": (LONG, UINT, P(UINT), P(UINT)),
        "QueryDisplayConfig": (LONG, UINT, P(UINT), PTR, P(UINT), PTR, PTR),
        "DisplayConfigGetDeviceInfo": (LONG, PTR),
        # clipboard
        "OpenClipboard": (BOOL, HWND),
        "CloseClipboard": (BOOL,),
        "EmptyClipboard": (BOOL,),
        "SetClipboardData": (HANDLE, UINT, HANDLE),
        "GetClipboardData": (HANDLE, UINT),
        "EnumClipboardFormats": (UINT, UINT),
        "RegisterClipboardFormatW": (UINT, TEXT),
        "GetClipboardFormatNameW": (INT, UINT, PTR, INT),
        "GetClipboardSequenceNumber": (DWORD,),
    },
    "kernel32": {
        "GetCurrentThreadId": (DWORD,),
        "GetCurrentProcess": (HANDLE,),
        "OpenProcess": (HANDLE, DWORD, BOOL, DWORD),
        "CloseHandle": (BOOL, HANDLE),
        "GetProcessTimes": (BOOL, HANDLE, P(C.c_uint64), P(C.c_uint64), P(C.c_uint64), P(C.c_uint64)),
        "GetSystemTimeAsFileTime": (None, P(C.c_uint64)),
        "QueryFullProcessImageNameW": (BOOL, HANDLE, DWORD, PTR, P(DWORD)),
        "GetTickCount": (DWORD,),
        "GetModuleHandleW": (HANDLE, TEXT),
        "SetProcessInformation": (BOOL, HANDLE, INT, PTR, DWORD),
        "SetPriorityClass": (BOOL, HANDLE, DWORD),
        "PowerCreateRequest": (HANDLE, P(REASON_CONTEXT)),
        "PowerSetRequest": (BOOL, HANDLE, INT),
        "PowerClearRequest": (BOOL, HANDLE, INT),
        "GlobalAlloc": (HANDLE, UINT, SIZE),
        "GlobalFree": (HANDLE, HANDLE),
        "GlobalLock": (PTR, HANDLE),
        "GlobalUnlock": (BOOL, HANDLE),
        "GlobalSize": (SIZE, HANDLE),
    },
    "gdi32": {
        "CreateCompatibleDC": (HANDLE, HANDLE),
        "DeleteDC": (BOOL, HANDLE),
        "CreateDIBSection": (HANDLE, HANDLE, PTR, UINT, P(PTR), HANDLE, DWORD),
        "SelectObject": (HANDLE, HANDLE, HANDLE),
        "DeleteObject": (BOOL, HANDLE),
        "BitBlt": (BOOL, HANDLE, INT, INT, INT, INT, HANDLE, INT, INT, DWORD),
        "GdiFlush": (BOOL,),
        "CreateRectRgn": (HANDLE, INT, INT, INT, INT),
        "GetRegionData": (DWORD, HANDLE, DWORD, PTR),
    },
    "dwmapi": {"DwmFlush": (LONG,), "DwmGetWindowAttribute": (LONG, HWND, DWORD, PTR, DWORD)},
    "shcore": {"GetDpiForMonitor": (LONG, HANDLE, INT, P(UINT), P(UINT))},
    "ole32": {"CoIncrementMTAUsage": (LONG, P(PTR))},
    "winmm": {"timeBeginPeriod": (UINT, UINT), "timeEndPeriod": (UINT, UINT)},
    "advapi32": {
        "OpenProcessToken": (BOOL, HANDLE, DWORD, P(HANDLE)),
        "GetTokenInformation": (BOOL, HANDLE, INT, PTR, DWORD, P(DWORD)),
        "GetSidSubAuthorityCount": (P(C.c_ubyte), PTR),
        "GetSidSubAuthority": (P(DWORD), PTR, DWORD),
    },
    "wtsapi32": {
        "WTSQuerySessionInformationW": (BOOL, HANDLE, DWORD, INT, P(PTR), P(DWORD)),
        "WTSFreeMemory": (None, PTR),
    },
}
# These answer at once out of what Windows has in memory. ctypes keeps Python's lock during such a call: whoever gives it away gets it back only
# when the other threads let him, and the list of windows takes some hundred of these calls. Not for anything that waits for another program.
QUICK = frozenset({
    "GetCursorPos", "GetSystemMetrics", "GetAsyncKeyState", "GetForegroundWindow", "GetWindowThreadProcessId", "GetClassNameW", "GetWindowLongPtrW",
    "GetWindowRect", "GetWindow", "GetAncestor", "IsIconic", "IsWindow", "IsWindowVisible", "DwmGetWindowAttribute", "GetTickCount", "GetMonitorInfoW"})


class _Library:
    def __init__(self, name: str) -> None:
        self._name = name

    def __getattr__(self, function: str) -> Any:        # only once for each: it is kept afterwards
        result, *arguments = TABLE[self._name][function]
        if sys.platform != "win32":
            raise OSError(f"{function} is there only on Windows")
        # An object of our own, so that what other packages say about the same functions does not touch it; and only from System32 (0x800).
        f = getattr((C.PyDLL if function in QUICK else C.WinDLL)(self._name + ".dll", use_last_error=True, winmode=0x800), function)
        f.restype, f.argtypes = result, arguments
        setattr(self, function, f)
        return f


user32, kernel32, gdi32, dwmapi, shcore, ole32, winmm, advapi32, wtsapi32 = map(_Library, TABLE)


def error() -> int:
    """Why the last call failed. Ask at once: every further call may write over it."""
    return C.get_last_error() if sys.platform == "win32" else 0
