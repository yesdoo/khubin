"""Compares every structure and every constant of win/api.py with the headers of Windows, on Linux.

    python checks/headers.py <python with ziglang>        e.g. a venv with `pip install ziglang`

It writes a C file full of _Static_assert and lets Zig's C compiler, which brings the headers of mingw-w64, translate it for
Windows on x64 and on ARM64. No Windows is needed, and nothing is run."""
from __future__ import annotations

import ctypes as C
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class Nothing:                          # stands for a library: only the declarations are wanted here
    def __init__(self, *a: object, **k: object) -> None: ...
    def __getattr__(self, name: str) -> "Nothing":
        self.__dict__[name] = f = Nothing()
        return f


C.WinDLL = Nothing                      # type: ignore[attr-defined]
C.get_last_error = lambda: 0            # type: ignore[attr-defined]
from win import api, clipboard, strokes, watch  # noqa: E402

STRUCTS = {"POINT": "", "RECT": "", "MOUSEINPUT": "", "KEYBDINPUT": "", "HARDWAREINPUT": "", "RAWINPUTDEVICE": "", "RAWINPUTHEADER": "", "RAWKEYBOARD": "",
           "LASTINPUTINFO": "", "MSG": "", "WNDCLASSEXW": "", "GUITHREADINFO": "", "SID_AND_ATTRIBUTES": "", "PROCESS_POWER_THROTTLING_STATE": ""}
# our name of a field -> how C reaches it
SPECIAL = {"INPUT": {"type": "type", "mi": "mi", "ki": "ki", "hi": "hi"},
           "RAWMOUSE": {"usFlags": "usFlags", "ulButtons": "ulButtons", "usButtonFlags": "usButtonFlags", "usButtonData": "usButtonData",
                        "ulRawButtons": "ulRawButtons", "lLastX": "lLastX", "lLastY": "lLastY", "ulExtraInformation": "ulExtraInformation"},
           "RAWINPUT": {"header": "header", "mouse": "data.mouse", "keyboard": "data.keyboard"},
           "REASON_CONTEXT": {"Version": "Version", "Flags": "Flags", "SimpleReasonString": "Reason.SimpleReasonString", "Detailed": "Reason.Detailed"}}
OTHER_NAMES = {
    "RI_LEFT_DOWN": "RI_MOUSE_LEFT_BUTTON_DOWN", "RI_RIGHT_DOWN": "RI_MOUSE_RIGHT_BUTTON_DOWN", "RI_MIDDLE_DOWN": "RI_MOUSE_MIDDLE_BUTTON_DOWN",
    "RI_4_DOWN": "RI_MOUSE_BUTTON_4_DOWN", "RI_5_DOWN": "RI_MOUSE_BUTTON_5_DOWN", "RI_WHEEL": "RI_MOUSE_WHEEL", "RI_HWHEEL": "RI_MOUSE_HWHEEL",
    "PER_MONITOR_AWARE_V2": "(long long)DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2", "INVALID_HANDLE": "(unsigned long long)INVALID_HANDLE_VALUE",
    "POWER_THROTTLING_EXECUTION_SPEED": "PROCESS_POWER_THROTTLING_EXECUTION_SPEED",
    "POWER_THROTTLING_IGNORE_TIMER_RESOLUTION": "PROCESS_POWER_THROTTLING_IGNORE_TIMER_RESOLUTION",
    "USAGE_PAGE_GENERIC": "HID_USAGE_PAGE_GENERIC", "USAGE_MOUSE": "HID_USAGE_GENERIC_MOUSE", "USAGE_KEYBOARD": "HID_USAGE_GENERIC_KEYBOARD"}
VIRTUAL_KEYS = {"Return": "VK_RETURN", "Escape": "VK_ESCAPE", "Tab": "VK_TAB", "space": "VK_SPACE", "BackSpace": "VK_BACK", "Delete": "VK_DELETE", "Insert": "VK_INSERT",
                "Up": "VK_UP", "Down": "VK_DOWN", "Left": "VK_LEFT", "Right": "VK_RIGHT", "Home": "VK_HOME", "End": "VK_END", "Prior": "VK_PRIOR", "Next": "VK_NEXT",
                "Caps_Lock": "VK_CAPITAL", "Num_Lock": "VK_NUMLOCK", "Scroll_Lock": "VK_SCROLL", "Print": "VK_SNAPSHOT", "Pause": "VK_PAUSE", "Menu": "VK_APPS",
                "Control_L": "VK_LCONTROL", "Control_R": "VK_RCONTROL", "Alt_L": "VK_LMENU", "ISO_Level3_Shift": "VK_RMENU", "Shift_L": "VK_LSHIFT", "Shift_R": "VK_RSHIFT",
                "Super_L": "VK_LWIN", "Super_R": "VK_RWIN", "XF86AudioPlay": "VK_MEDIA_PLAY_PAUSE", "XF86AudioNext": "VK_MEDIA_NEXT_TRACK", "XF86AudioPrev": "VK_MEDIA_PREV_TRACK",
                "XF86AudioStop": "VK_MEDIA_STOP", "XF86AudioRaiseVolume": "VK_VOLUME_UP", "XF86AudioLowerVolume": "VK_VOLUME_DOWN", "XF86AudioMute": "VK_VOLUME_MUTE",
                "XF86Back": "VK_BROWSER_BACK", "XF86Forward": "VK_BROWSER_FORWARD", "XF86Refresh": "VK_BROWSER_REFRESH", "XF86Search": "VK_BROWSER_SEARCH",
                "XF86HomePage": "VK_BROWSER_HOME", "XF86Mail": "VK_LAUNCH_MAIL", "XF86Calculator": "VK_LAUNCH_APP2", "F1": "VK_F1", "F12": "VK_F12", "F13": "VK_F13",
                "F24": "VK_F24", "KP_0": "VK_NUMPAD0", "KP_9": "VK_NUMPAD9"}
US_KEYS = {"-": "VK_OEM_MINUS", "=": "VK_OEM_PLUS", "[": "VK_OEM_4", "]": "VK_OEM_6", ";": "VK_OEM_1", "'": "VK_OEM_7", "`": "VK_OEM_3", "\\": "VK_OEM_5", ",": "VK_OEM_COMMA",
           ".": "VK_OEM_PERIOD", "/": "VK_OEM_2"}
WATCH = ("VK_ESCAPE", "VK_LWIN", "VK_RWIN")


def asserts() -> list[str]:
    out = []

    def same(what: str, value: int) -> None:
        out.append(f'_Static_assert(({what}) == {value}{"ULL" if value > 0x7FFFFFFF else ""}, "{what} is not {value}");'.replace('""', '"'))

    for name in (*STRUCTS, *SPECIAL):
        s = getattr(api, name)
        same(f"sizeof({name})", C.sizeof(s))
        for ours, theirs in (SPECIAL.get(name) or {f: f for f, *_ in s._fields_}).items():
            same(f"offsetof({name}, {theirs})", getattr(s, ours).offset)
            same(f"sizeof((({name} *)0)->{theirs})", getattr(s, ours).size)
    # what lies behind an anonymous part has its place relative to that part in some versions of ctypes: check the parts by hand
    head = api.WTSINFOEX_HEAD
    for ours, theirs in (("SessionId", "SessionId"), ("SessionState", "SessionState"), ("SessionFlags", "SessionFlags")):
        same(f"offsetof(WTSINFOEXW, Data.WTSInfoExLevel1.{theirs})", getattr(head, ours).offset)
    same("sizeof(TOKEN_MANDATORY_LABEL)", C.sizeof(api.SID_AND_ATTRIBUTES))
    for name, value in vars(api).items():
        if isinstance(value, int) and not name.startswith("_"):
            same(OTHER_NAMES.get(name, name), value)
    for name, theirs in VIRTUAL_KEYS.items():
        same(theirs, strokes.NAMED[name].vk)
    for name, theirs in US_KEYS.items():
        same(theirs, strokes.US[name].vk)
    for name in WATCH:
        same(name, getattr(watch, name))
    for vk, bits in strokes.MOD_BITS.items():
        same({0x10: "VK_SHIFT", 0x11: "VK_CONTROL", 0x12: "VK_MENU", 0x5B: "VK_LWIN", 0x5C: "VK_RWIN"}[vk], vk)
        same({0x10: "MOD_SHIFT", 0x11: "MOD_CONTROL", 0x12: "MOD_ALT", 0x5B: "MOD_WIN", 0x5C: "MOD_WIN"}[vk], bits)
    for theirs, value in (("CF_TEXT", 1), ("CF_OEMTEXT", 7), ("CF_LOCALE", 16), ("CF_DIBV5", 17), ("CF_BITMAP", 2), ("CF_METAFILEPICT", 3), ("CF_PALETTE", 9),
                          ("CF_ENHMETAFILE", 14), ("CF_OWNERDISPLAY", 0x80), ("CF_DSPBITMAP", 0x82), ("CF_DSPMETAFILEPICT", 0x83), ("CF_DSPENHMETAFILE", 0x8E),
                          ("CF_PRIVATEFIRST", 0x200), ("CF_GDIOBJLAST", 0x3FF), ("CF_DIB", clipboard.DIB)):
        same(theirs, value)
    return out


SOURCE = """#define UNICODE
#define _WIN32_WINNT 0x0A00
#define NTDDI_VERSION 0x0A00000C
#include <windows.h>
#include <wtsapi32.h>
#include <stddef.h>
#ifndef HID_USAGE_PAGE_GENERIC
#include <hidusage.h>
#endif
#ifndef PROCESS_POWER_THROTTLING_IGNORE_TIMER_RESOLUTION
#define PROCESS_POWER_THROTTLING_IGNORE_TIMER_RESOLUTION 4
#pragma message("NOT IN THESE HEADERS: PROCESS_POWER_THROTTLING_IGNORE_TIMER_RESOLUTION")
#endif
#ifndef MOUSEWHEEL_ROUTING_MOUSE_POS
#define MOUSEWHEEL_ROUTING_MOUSE_POS 2
#pragma message("NOT IN THESE HEADERS: MOUSEWHEEL_ROUTING_MOUSE_POS")
#endif
%s
int main(void) { return 0; }
"""


def main() -> int:
    python, lines = sys.argv[1], asserts()
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder, "check.c")
        source.write_text(SOURCE % "\n".join(lines))
        for target in ("x86_64-windows-gnu", "aarch64-windows-gnu"):
            done = subprocess.run([python, "-m", "ziglang", "cc", "-target", target, "-ferror-limit=0", "-c", str(source), "-o", str(Path(folder, "check.obj"))],
                                  capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "HOME": folder, "ZIG_GLOBAL_CACHE_DIR": folder + "/cache"})
            print(f"{target}: {len(lines)} comparisons, {'all the same' if done.returncode == 0 else 'DIFFERENT'}")
            print("\n".join(line for line in done.stderr.splitlines() if "error:" in line or "NOT IN THESE" in line))
            if done.returncode:
                return 1
    return 0


sys.exit(main())
