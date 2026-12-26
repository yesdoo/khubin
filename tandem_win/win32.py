"""The part of Windows that our windows need, straight through ctypes.

Every type has a fixed size here (ctypes.wintypes changes its sizes with the system), every function has its arguments declared:
without that ctypes cuts window handles and pointers to 32 bits. Names and values are Windows' own; tools/check_against_sdk.py
compares all of them with Microsoft's Win32 metadata. On another system the module can be imported, but nothing can be called.
"""
from __future__ import annotations

import ctypes as C
import sys
from typing import Any

from .com import FUNCTION, POINT, RECT

WINDOWS = sys.platform == "win32"

# One letter for each kind of value: h a handle, p a pointer, s a text (UTF-16), u and i 32 bits without and with a sign,
# b yes or no, y a byte, n 16 bits, w and l as wide as a pointer (WPARAM, LPARAM), P a POINT by value, - nothing
LETTERS: dict[str, Any] = {"h": C.c_void_p, "p": C.c_void_p, "s": C.c_wchar_p, "u": C.c_uint32, "i": C.c_int32, "b": C.c_int32, "y": C.c_ubyte,
                           "n": C.c_int16, "w": C.c_size_t, "l": C.c_ssize_t, "P": POINT, "-": None}

SIGNATURES = """
user32    RegisterClassExW n p
user32    CreateWindowExW h ussuiiiihhhp
user32    DefWindowProcW l huwl
user32    ShowWindow b hi
user32    UpdateWindow b h
user32    SetWindowPos b hhiiiiu
user32    GetWindowRect b hp
user32    GetClientRect b hp
user32    IsWindow b h
user32    IsWindowVisible b h
user32    IsIconic b h
user32    IsHungAppWindow b h
user32    SetWindowTextW b hs
user32    SetWindowRgn i hhb
user32    SetLayeredWindowAttributes b huyu
user32    GetWindowLongPtrW l hi
user32    SetWindowLongPtrW l hil
user32    SetPropW b hsh
user32    GetMessageW b phuu
user32    TranslateMessage b p
user32    DispatchMessageW l p
user32    PostMessageW b huwl
user32    PostQuitMessage - i
user32    RegisterWindowMessageW u s
user32    SetTimer w hwup
user32    KillTimer b hw
user32    GetForegroundWindow h
user32    SetForegroundWindow b h
user32    GetWindowThreadProcessId u hp
user32    AttachThreadInput b uub
user32    GetWindow h hu
user32    GetAncestor h hu
user32    GetShellWindow h
user32    SendInput u upi
user32    GetLastInputInfo b p
user32    GetCursorPos b p
user32    GetAsyncKeyState n i
user32    GetSystemMetrics i i
user32    GetSystemMetricsForDpi i iu
user32    MonitorFromPoint h Pu
user32    GetMonitorInfoW b hp
user32    GetDpiForWindow u h
user32    SetProcessDpiAwarenessContext b h
user32    GetThreadDpiAwarenessContext h
user32    AreDpiAwarenessContextsEqual b hh
user32    SystemParametersInfoW b uupu
user32    LoadCursorW h hp
user32    SetCursor h h
user32    LoadImageW h hsuiiu
user32    TrackMouseEvent b p
user32    CreatePopupMenu h
user32    AppendMenuW b huws
user32    TrackPopupMenuEx b huiihp
user32    DestroyMenu b h
user32    OpenClipboard b h
user32    EmptyClipboard b
user32    SetClipboardData h uh
user32    CloseClipboard b
user32    WindowFromPoint h P
user32    SetWinEventHook h uuhpuuu
user32    RegisterHotKey b hiuu
user32    UnregisterHotKey b hi
user32    SetWindowsHookExW h iphu
user32    UnhookWindowsHookEx b h
user32    CallNextHookEx l hiwl
user32    GetDC h h
user32    ReleaseDC i hh
user32    FillRect i hph
gdi32     CreateRectRgn h iiii
gdi32     CombineRgn i hhhi
gdi32     ExtCreateRegion h pup
gdi32     DeleteObject b h
gdi32     CreateSolidBrush h u
gdi32     CreateCompatibleDC h h
gdi32     CreateDIBSection h hpuphu
gdi32     SelectObject h hh
gdi32     SetStretchBltMode i hi
gdi32     StretchBlt b hiiiihiiiiu
gdi32     GdiFlush b
gdi32     DeleteDC b h
dwmapi    DwmSetWindowAttribute i hupu
dwmapi    DwmGetWindowAttribute i hupu
dwmapi    DwmFlush i
shcore    GetDpiForMonitor i hipp
shell32   Shell_NotifyIconW b up
shell32   SetCurrentProcessExplicitAppUserModelID i s
kernel32  GetModuleHandleW h s
kernel32  GetCurrentThreadId u
kernel32  GetTickCount u
kernel32  GlobalAlloc h uw
kernel32  GlobalLock p h
kernel32  GlobalUnlock b h
kernel32  GlobalFree h h
ole32     CoInitializeEx i pu
ole32     CoTaskMemFree - p
"""

# ---- window styles
WS_POPUP, WS_OVERLAPPEDWINDOW, WS_CLIPCHILDREN = 0x80000000, 0x00CF0000, 0x02000000
WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = 0x8, 0x20, 0x80, 0x40000
WS_EX_LAYERED, WS_EX_NOREDIRECTIONBITMAP, WS_EX_NOACTIVATE = 0x80000, 0x200000, 0x8000000
GWL_EXSTYLE, LWA_ALPHA = -20, 2
# ---- showing and moving
SW_HIDE, SW_SHOWNORMAL, SW_SHOWNOACTIVATE, SW_RESTORE = 0, 1, 4, 9
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x1, 0x2, 0x4, 0x10, 0x20
SWP_SHOWWINDOW, SWP_HIDEWINDOW, SWP_NOOWNERZORDER = 0x40, 0x80, 0x200
HWND_TOPMOST = -1
# ---- messages
WM_MOVE, WM_SIZE, WM_ACTIVATE, WM_SETFOCUS, WM_CLOSE, WM_ERASEBKGND, WM_SETTINGCHANGE = 0x3, 0x5, 0x6, 0x7, 0x10, 0x14, 0x1A
WM_SETCURSOR, WM_MOUSEACTIVATE, WM_GETMINMAXINFO, WM_CONTEXTMENU, WM_DISPLAYCHANGE = 0x20, 0x21, 0x24, 0x7B, 0x7E
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP, WM_TIMER = 0x100, 0x101, 0x104, 0x105, 0x113
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSELEAVE, WM_DPICHANGED, WM_NULL, WM_USER, WM_APP = 0x200, 0x201, 0x202, 0x2A3, 0x2E0, 0, 0x400, 0x8000
WA_INACTIVE, MA_NOACTIVATE, SIZE_MINIMIZED = 0, 3, 1
# ---- finding windows
GW_HWNDNEXT, GA_ROOT, WINEVENT_OUTOFCONTEXT, EVENT_SYSTEM_FOREGROUND = 2, 2, 0, 3
# ---- monitors and settings
MONITOR_DEFAULTTOPRIMARY, MONITOR_DEFAULTTONEAREST, MDT_EFFECTIVE_DPI = 1, 2, 0
SM_CXSMICON, SM_CYSMICON, SM_SWAPBUTTON = 49, 50, 23
SPI_GETCLIENTAREAANIMATION = 0x1042
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
# ---- the look
DWMWA_TRANSITIONS_FORCEDISABLED, DWMWA_CLOAKED, DWMWA_USE_IMMERSIVE_DARK_MODE = 3, 14, 20
DWMWA_WINDOW_CORNER_PREFERENCE, DWMWA_BORDER_COLOR, DWMWA_CAPTION_COLOR, DWMWA_TEXT_COLOR, DWMWCP_DONOTROUND = 33, 34, 35, 36, 1
RDH_RECTANGLES, RGN_OR = 1, 2
IDC_ARROW, IDC_HAND, IMAGE_ICON, LR_LOADFROMFILE = 32512, 32649, 1, 0x10
SRCCOPY, CAPTUREBLT, COLORONCOLOR, DIB_RGB_COLORS = 0xCC0020, 0x40000000, 3, 0
# ---- mouse, keyboard, clipboard
VK_LBUTTON, VK_RBUTTON, INPUT_MOUSE, TME_LEAVE, WH_KEYBOARD_LL, HC_ACTION = 1, 2, 0, 2, 13, 0
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 1, 2, 4, 8
CF_UNICODETEXT, GMEM_MOVEABLE = 13, 2
# ---- the notification area
NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETVERSION, NOTIFYICON_VERSION_4 = 0, 1, 2, 4, 4
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_SHOWTIP, NIN_SELECT, NINF_KEY = 1, 2, 4, 0x80, 0x400, 1
MF_STRING, MF_SEPARATOR, TPM_RIGHTBUTTON, TPM_NONOTIFY, TPM_RETURNCMD = 0, 0x800, 2, 0x80, 0x100
# ---- COM
COINIT_APARTMENTTHREADED = 2

WNDPROC = FUNCTION(C.c_ssize_t, C.c_void_p, C.c_uint32, C.c_size_t, C.c_ssize_t)
WINEVENTPROC = FUNCTION(None, C.c_void_p, C.c_uint32, C.c_void_p, C.c_int32, C.c_int32, C.c_uint32, C.c_uint32)
HOOKPROC = FUNCTION(C.c_ssize_t, C.c_int32, C.c_size_t, C.c_ssize_t)


class WNDCLASSEXW(C.Structure):
    _fields_ = [("cbSize", C.c_uint32), ("style", C.c_uint32), ("lpfnWndProc", WNDPROC), ("cbClsExtra", C.c_int32), ("cbWndExtra", C.c_int32),
                ("hInstance", C.c_void_p), ("hIcon", C.c_void_p), ("hCursor", C.c_void_p), ("hbrBackground", C.c_void_p),
                ("lpszMenuName", C.c_wchar_p), ("lpszClassName", C.c_wchar_p), ("hIconSm", C.c_void_p)]


class MSG(C.Structure):
    _fields_ = [("hwnd", C.c_void_p), ("message", C.c_uint32), ("wParam", C.c_size_t), ("lParam", C.c_ssize_t), ("time", C.c_uint32), ("pt", POINT)]


class MONITORINFO(C.Structure):
    _fields_ = [("cbSize", C.c_uint32), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", C.c_uint32)]


class MINMAXINFO(C.Structure):
    _fields_ = [("ptReserved", POINT), ("ptMaxSize", POINT), ("ptMaxPosition", POINT), ("ptMinTrackSize", POINT), ("ptMaxTrackSize", POINT)]


class MOUSEINPUT(C.Structure):
    _fields_ = [("dx", C.c_int32), ("dy", C.c_int32), ("mouseData", C.c_uint32), ("dwFlags", C.c_uint32), ("time", C.c_uint32), ("dwExtraInfo", C.c_size_t)]


class KEYBDINPUT(C.Structure):
    _fields_ = [("wVk", C.c_uint16), ("wScan", C.c_uint16), ("dwFlags", C.c_uint32), ("time", C.c_uint32), ("dwExtraInfo", C.c_size_t)]


class _Input(C.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(C.Structure):
    _anonymous_ = ("Anonymous",)
    _fields_ = [("type", C.c_uint32), ("Anonymous", _Input)]


class LASTINPUTINFO(C.Structure):
    _fields_ = [("cbSize", C.c_uint32), ("dwTime", C.c_uint32)]


class TRACKMOUSEEVENT(C.Structure):
    _fields_ = [("cbSize", C.c_uint32), ("dwFlags", C.c_uint32), ("hwndTrack", C.c_void_p), ("dwHoverTime", C.c_uint32)]


class RGNDATAHEADER(C.Structure):
    _fields_ = [("dwSize", C.c_uint32), ("iType", C.c_uint32), ("nCount", C.c_uint32), ("nRgnSize", C.c_uint32), ("rcBound", RECT)]


class BITMAPINFOHEADER(C.Structure):
    _fields_ = [("biSize", C.c_uint32), ("biWidth", C.c_int32), ("biHeight", C.c_int32), ("biPlanes", C.c_uint16), ("biBitCount", C.c_uint16),
                ("biCompression", C.c_uint32), ("biSizeImage", C.c_uint32), ("biXPelsPerMeter", C.c_int32), ("biYPelsPerMeter", C.c_int32),
                ("biClrUsed", C.c_uint32), ("biClrImportant", C.c_uint32)]


class KBDLLHOOKSTRUCT(C.Structure):
    _fields_ = [("vkCode", C.c_uint32), ("scanCode", C.c_uint32), ("flags", C.c_uint32), ("time", C.c_uint32), ("dwExtraInfo", C.c_size_t)]


class GUID(C.Structure):
    _fields_ = [("Data1", C.c_uint32), ("Data2", C.c_uint16), ("Data3", C.c_uint16), ("Data4", C.c_ubyte * 8)]


class NOTIFYICONDATAW(C.Structure):                         # the texts as numbers, because a wchar_t has another size elsewhere
    _fields_ = [("cbSize", C.c_uint32), ("hWnd", C.c_void_p), ("uID", C.c_uint32), ("uFlags", C.c_uint32), ("uCallbackMessage", C.c_uint32),
                ("hIcon", C.c_void_p), ("szTip", C.c_uint16 * 128), ("dwState", C.c_uint32), ("dwStateMask", C.c_uint32), ("szInfo", C.c_uint16 * 256),
                ("uVersion", C.c_uint32), ("szInfoTitle", C.c_uint16 * 64), ("dwInfoFlags", C.c_uint32), ("guidItem", GUID), ("hBalloonIcon", C.c_void_p)]


def _missing(name: str) -> Any:
    def call(*_: object) -> Any:
        raise OSError(f"{name} exists only on Windows")
    return call


def load(signatures: str) -> None:
    """Make these functions part of this module."""
    dlls: dict[str, Any] = {}
    for line in signatures.strip().splitlines():
        dll, name, gives, *takes = line.split()
        if not WINDOWS:
            globals()[name] = _missing(name)
            continue
        if dll not in dlls:
            dlls[dll] = C.WinDLL(dll, use_last_error=True)
        f = getattr(dlls[dll], name)
        f.restype, f.argtypes = LETTERS[gives], [LETTERS[k] for k in "".join(takes)]
        globals()[name] = f


load(SIGNATURES)


def __getattr__(name: str) -> Any:                          # for type checkers and typing mistakes: the functions above are made by load
    raise AttributeError(f"win32.{name} is not in our table")


def last_error() -> int:
    return C.get_last_error() if WINDOWS else 0


def low(value: int) -> int:
    return value & 0xFFFF


def signed_low(value: int) -> int:
    """The x of a point that is packed into a number. Left of the first monitor it is negative."""
    return C.c_int16(value & 0xFFFF).value


def signed_high(value: int) -> int:
    return C.c_int16(value >> 16 & 0xFFFF).value
