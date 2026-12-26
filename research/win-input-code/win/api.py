"""The functions of Windows that acting and noticing need, through ctypes. Nothing in here has an opinion.

All sizes are written out (c_uint32, not c_ulong), so that the layouts can be checked on Linux too, where a long has 64
bits. Only 64 bit Windows. Handles come back as int, or None for "none".
"""
from __future__ import annotations

import ctypes as C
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
USAGE_PAGE_GENERIC, USAGE_MOUSE, USAGE_KEYBOARD = 1, 2, 6
RIDEV_REMOVE, RIDEV_INPUTSINK = 0x1, 0x100
MOUSE_MOVE_ABSOLUTE, MOUSE_VIRTUAL_DESKTOP = 0x1, 0x2
RI_KEY_BREAK, RI_KEY_E0 = 0x1, 0x2
RI_LEFT_DOWN, RI_RIGHT_DOWN, RI_MIDDLE_DOWN, RI_4_DOWN, RI_5_DOWN, RI_WHEEL, RI_HWHEEL = 0x1, 0x4, 0x10, 0x40, 0x100, 0x400, 0x800


class LASTINPUTINFO(C.Structure):
    _fields_ = [("cbSize", UINT), ("dwTime", DWORD)]


class MSG(C.Structure):
    _fields_ = [("hwnd", HWND), ("message", UINT), ("wParam", WPARAM), ("lParam", LPARAM), ("time", DWORD), ("pt", POINT)]


class WNDCLASSEXW(C.Structure):
    _fields_ = [("cbSize", UINT), ("style", UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", INT), ("cbWndExtra", INT),
                ("hInstance", HANDLE), ("hIcon", HANDLE), ("hCursor", HANDLE), ("hbrBackground", HANDLE), ("lpszMenuName", TEXT),
                ("lpszClassName", TEXT), ("hIconSm", HANDLE)]


WM_NULL, WM_DISPLAYCHANGE, WM_INPUT, WM_WTSSESSION_CHANGE, WM_HOTKEY, WM_APP = 0x0, 0x7E, 0xFF, 0x2B1, 0x312, 0x8000
PM_REMOVE, QS_ALLINPUT, MWMO_INPUTAVAILABLE = 0x1, 0x1CFF, 0x4
WS_POPUP, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000000, 0x80, 0x08000000
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_DESKTOPSWITCH, WINEVENT_OUTOFCONTEXT = 0x3, 0x20, 0x0
WTS_CONSOLE_CONNECT, WTS_CONSOLE_DISCONNECT, WTS_REMOTE_CONNECT, WTS_REMOTE_DISCONNECT = 1, 2, 3, 4
WTS_SESSION_LOCK, WTS_SESSION_UNLOCK, NOTIFY_FOR_THIS_SESSION = 7, 8, 0

# ---------------------------------------------------------------- windows, sessions, rights, power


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
SPI_GETMOUSEWHEELROUTING, MOUSEWHEEL_ROUTING_MOUSE_POS = 0x201C, 2
PROCESS_QUERY_LIMITED_INFORMATION, TOKEN_QUERY, TokenIntegrityLevel = 0x1000, 0x8, 25
WTSSessionInfoEx, WTS_CURRENT_SESSION, WTSActive, WTS_SESSIONSTATE_LOCK = 25, 0xFFFFFFFF, 0, 0
PowerRequestDisplayRequired, PowerRequestSystemRequired, POWER_REQUEST_CONTEXT_SIMPLE_STRING = 0, 1, 0x1
ProcessPowerThrottling, POWER_THROTTLING_EXECUTION_SPEED, POWER_THROTTLING_IGNORE_TIMER_RESOLUTION = 4, 0x1, 0x4
CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x2
PER_MONITOR_AWARE_V2 = -4
MAPVK_VK_TO_VSC_EX = 4
INVALID_HANDLE = C.c_void_p(-1).value
ERROR_ACCESS_DENIED, ERROR_HOTKEY_ALREADY_REGISTERED = 5, 1409

# ---------------------------------------------------------------- functions


def _dll(name: str, functions: dict[str, tuple[Any, ...]]) -> Any:
    """A copy of the library of our own: what other packages say about the same functions does not touch it."""
    dll = C.WinDLL(name, use_last_error=True)
    for function, (result, *arguments) in functions.items():
        f = getattr(dll, function)
        f.restype, f.argtypes = result, arguments
    return dll


user32 = _dll("user32", {
    # sending
    "SendInput": (UINT, UINT, P(INPUT), INT),
    "GetCursorPos": (BOOL, P(POINT)),
    "GetSystemMetrics": (INT, INT),
    "GetAsyncKeyState": (SHORT, INT),
    "GetKeyboardLayout": (HKL, DWORD),
    "GetKeyboardLayoutList": (INT, INT, P(HKL)),
    "VkKeyScanExW": (SHORT, C.c_wchar, HKL),
    "MapVirtualKeyExW": (UINT, UINT, UINT, HKL),
    "SystemParametersInfoW": (BOOL, UINT, UINT, PTR, UINT),
    # noticing
    "RegisterRawInputDevices": (BOOL, P(RAWINPUTDEVICE), UINT, UINT),
    "GetRawInputBuffer": (UINT, PTR, P(UINT), UINT),
    "GetLastInputInfo": (BOOL, P(LASTINPUTINFO)),
    "RegisterHotKey": (BOOL, HWND, INT, UINT, UINT),
    "UnregisterHotKey": (BOOL, HWND, INT),
    "RegisterClassExW": (ATOM, P(WNDCLASSEXW)),
    "CreateWindowExW": (HWND, DWORD, TEXT, TEXT, DWORD, INT, INT, INT, INT, HWND, HANDLE, HANDLE, PTR),
    "DestroyWindow": (BOOL, HWND),
    "DefWindowProcW": (LRESULT, HWND, UINT, WPARAM, LPARAM),
    "PeekMessageW": (BOOL, P(MSG), HWND, UINT, UINT, UINT),
    "DispatchMessageW": (LRESULT, P(MSG)),
    "PostMessageW": (BOOL, HWND, UINT, WPARAM, LPARAM),
    "MsgWaitForMultipleObjectsEx": (DWORD, DWORD, P(HANDLE), DWORD, DWORD, DWORD),
    "SetWinEventHook": (HANDLE, DWORD, DWORD, HANDLE, WINEVENTPROC, DWORD, DWORD, DWORD),
    "UnhookWinEvent": (BOOL, HANDLE),
    # windows
    "GetForegroundWindow": (HWND,),
    "SetForegroundWindow": (BOOL, HWND),
    "SwitchToThisWindow": (None, HWND, BOOL),
    "GetWindowThreadProcessId": (DWORD, HWND, P(DWORD)),
    "GetClassNameW": (INT, HWND, PTR, INT),
    "WindowFromPoint": (HWND, POINT),
    "GetAncestor": (HWND, HWND, UINT),
    "GetLastActivePopup": (HWND, HWND),
    "IsIconic": (BOOL, HWND),
    "IsWindow": (BOOL, HWND),
    "ShowWindowAsync": (BOOL, HWND, INT),
    "SendMessageTimeoutW": (LRESULT, HWND, UINT, WPARAM, LPARAM, UINT, UINT, P(ULONG_PTR)),
    "GetGUIThreadInfo": (BOOL, DWORD, P(GUITHREADINFO)),
    "GetThreadDesktop": (HANDLE, DWORD),
    "GetUserObjectInformationW": (BOOL, HANDLE, INT, PTR, DWORD, P(DWORD)),
    "SetProcessDpiAwarenessContext": (BOOL, HANDLE),
    "GetThreadDpiAwarenessContext": (HANDLE,),
    "AreDpiAwarenessContextsEqual": (BOOL, HANDLE, HANDLE),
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
})

kernel32 = _dll("kernel32", {
    "GetCurrentThreadId": (DWORD,),
    "GetCurrentProcess": (HANDLE,),
    "OpenProcess": (HANDLE, DWORD, BOOL, DWORD),
    "CloseHandle": (BOOL, HANDLE),
    "GetTickCount": (DWORD,),
    "GetModuleHandleW": (HANDLE, TEXT),
    "SetProcessInformation": (BOOL, HANDLE, INT, PTR, DWORD),
    "PowerCreateRequest": (HANDLE, P(REASON_CONTEXT)),
    "PowerSetRequest": (BOOL, HANDLE, INT),
    "PowerClearRequest": (BOOL, HANDLE, INT),
    "GlobalAlloc": (HANDLE, UINT, SIZE),
    "GlobalFree": (HANDLE, HANDLE),
    "GlobalLock": (PTR, HANDLE),
    "GlobalUnlock": (BOOL, HANDLE),
    "GlobalSize": (SIZE, HANDLE),
})

advapi32 = _dll("advapi32", {
    "OpenProcessToken": (BOOL, HANDLE, DWORD, P(HANDLE)),
    "GetTokenInformation": (BOOL, HANDLE, INT, PTR, DWORD, P(DWORD)),
    "GetSidSubAuthorityCount": (P(C.c_ubyte), PTR),
    "GetSidSubAuthority": (P(DWORD), PTR, DWORD),
})

wtsapi32 = _dll("wtsapi32", {
    "WTSRegisterSessionNotification": (BOOL, HWND, DWORD),
    "WTSUnRegisterSessionNotification": (BOOL, HWND),
    "WTSQuerySessionInformationW": (BOOL, HANDLE, DWORD, INT, P(PTR), P(DWORD)),
    "WTSFreeMemory": (None, PTR),
})

winmm = _dll("winmm", {"timeBeginPeriod": (UINT, UINT), "timeEndPeriod": (UINT, UINT)})


def error() -> int:
    """Why the last call failed. Ask at once: every further call may write over it."""
    return C.get_last_error()


def cursor() -> tuple[int, int] | None:
    """None when Windows does not say, for instance while the lock screen or a UAC prompt is there."""
    p = POINT()
    return (p.x, p.y) if user32.GetCursorPos(C.byref(p)) else None


def part_at(x: int, y: int) -> int:
    """What a click at this point reaches: often only a part of a window, and that may belong to another program than the rest."""
    return user32.WindowFromPoint(POINT(x, y)) or 0


def root_at(x: int, y: int) -> int:
    """The whole window at this point."""
    return root(part_at(x, y))


def root(hwnd: int) -> int:
    return (user32.GetAncestor(hwnd, GA_ROOT) or hwnd) if hwnd else 0


def class_of(hwnd: int) -> str:
    """The kind of a window, as its program calls it."""
    name = C.create_unicode_buffer(256)
    return name.value if user32.GetClassNameW(hwnd, name, len(name)) else ""


def front() -> int:
    """The window that has the keyboard, 0 while there is none (that happens for moments when windows change)."""
    return root(user32.GetForegroundWindow() or 0)


def focus() -> int:
    """The part of the window in front that gets the keys, 0 when Windows does not say."""
    info = GUITHREADINFO(C.sizeof(GUITHREADINFO))
    return (info.hwndFocus or 0) if user32.GetGUIThreadInfo(0, C.byref(info)) else 0


def last_input() -> int:
    """When anybody used mouse or keyboard last, ourselves included, in the milliseconds of GetTickCount."""
    info = LASTINPUTINFO(C.sizeof(LASTINPUTINFO), 0)
    user32.GetLastInputInfo(C.byref(info))
    return info.dwTime
