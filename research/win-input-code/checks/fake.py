"""An imitation of the part of Windows that win/ uses, to try the logic on Linux. Import it before `win`.

It behaves the way the documentation and other people's tests on real Windows say (see the dossier), so it proves that our code is
consistent with that picture, not that the picture is right. Every call goes through a real ctypes function: a wrong type of an
argument, a struct instead of a pointer or a missing cast fails here as it would there.
"""
from __future__ import annotations

import ctypes as C
import sys
import threading
import time
from collections import deque
from typing import Any, Callable

ME, OTHERS = 1000, 2000                     # process ids
MEDIUM, HIGH = 0x2000, 0x3000
DENIED = 5
US, THAI, GERMAN = 0x04090409, 0x041E041E, 0x04070407
THAI_KEYS = {"ก": 0x44, "ด": 0x46, "/": 0x32, "-": 0x33, "ๅ": 0x31}      # as on the Kedmanee keyboard; "/" is on the key of the 2


class Function:
    def __init__(self, windows: "Windows", name: str):
        self._windows, self._name, self.restype, self.argtypes, self._call = windows, name, None, (), None

    def __call__(self, *args: Any) -> Any:
        w, name = self._windows, self._name
        if len(args) != len(self.argtypes):
            raise TypeError(f"{name} takes {len(self.argtypes)} arguments, not {len(args)}")
        do, failed = getattr(w, name), []

        def safe(*a: Any) -> Any:
            try:
                return do(*a)
            except BaseException as e:
                failed.append(e)
                return 0 if self.restype is not None else None

        if self._call is None:
            try:
                self._call = C.CFUNCTYPE(self.restype, *self.argtypes)
            except TypeError:
                self._call = False
        try:
            wrapped = self._call(safe) if self._call else safe
        except TypeError:                           # ctypes makes no callback that gives back a pointer
            wrapped = safe
        w.calls.append(name)
        result = wrapped(*args)
        if failed:
            raise failed[0]
        return result


class Windows:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.bell = threading.Condition(self.lock)
        self.calls: deque[str] = deque(maxlen=100000)
        self.reset()

    def reset(self) -> None:
        with self.lock:
            self.error = 0
            self.desk = (0, 0, 1920, 1080)          # left, top, width, height of all screens together
            self.cursor = (100, 100)
            self.held_back = False                  # somebody holds the pointer (ClipCursor)
            self.resent = False                     # an input method takes every key and sends it again as its own
            self.swapped = False
            self.routing = 2
            self.down: set[int] = set()
            self.sent: list[list[dict]] = []        # each SendInput, as a list of what was in it
            self.tick = 1_000_000
            self.last = self.tick
            self.input_desktop = True
            self.locked, self.active = False, True
            self.layout, self.layouts = US, [US]
            self.levels = {ME: MEDIUM, OTHERS: MEDIUM}
            self.windows: dict[int, dict] = {}      # topmost first: rect, pid, small, above (an owned question)
            self.front = 0
            self.provider = 0                       # which process has sent the last input
            self.menu = False
            self.raw: dict[int, int] = {}           # usage -> window
            self.queue: deque[tuple[int, bytes]] = deque()          # thread, event: each thread sees only what is for its own windows
            self.owner: dict[int, int] = {}
            self.messages: deque[tuple] = deque()
            self.procs: dict[int, Any] = {}
            self.events: dict[int, tuple[int, Any]] = {}
            self.hotkeys: dict[tuple[int, int], tuple[int, int]] = {}
            self.taken: set[tuple[int, int]] = set()
            self.clip: list[tuple[int, bytes]] = []
            self.clip_open = False
            self.sequence = 1
            self.formats = {}
            self.memory: dict[int, Any] = {}
            self.wishes: dict[int, set[int]] = {}
            self.exact = 0
            self.not_yet = 0                        # so often the service for sessions says that it is not there
            self.throttle: list[tuple] = []
            self.dpi = 0
            self.next = 0x10000
            self.after_send: Callable[[], None] | None = None

    def new(self) -> int:
        self.next += 0x10
        return self.next

    def window(self, x: int, y: int, w: int, h: int, pid: int = OTHERS, **more: Any) -> int:
        hwnd = self.new()
        self.windows = {hwnd: {"rect": (x, y, w, h), "pid": pid, "small": False, "question": 0, **more}, **self.windows}
        return hwnd

    def part(self, hwnd: int, pid: int) -> int:
        """All of what is in a window belongs to another program."""
        child = self.new()
        self.windows[child] = {"rect": (0, 0, 0, 0), "pid": pid, "small": True, "question": 0, "root": hwnd}
        self.windows[hwnd]["part"] = child
        return child

    # ---------------------------------------------------------------- what people and other programs do

    def _raw(self, usage: int, blob: Any) -> None:
        if usage in self.raw and self._level(self.front) <= self.levels[ME]:
            size = api.RAWINPUTHEADER.dwType.size * 0 + C.sizeof(api.RAWINPUTHEADER) + (24 if usage == 2 else 16)
            blob.header.dwSize = size
            self.queue.append((self.owner[self.raw[usage]], bytes(blob)[:size]))
        self.last = self.tick
        self.bell.notify_all()

    def _level(self, hwnd: int) -> int:
        return self.levels[self.windows[hwnd]["pid"]] if hwnd in self.windows else 0

    def person_mouse(self, dx: int = 0, dy: int = 0, flags: int = 0, data: int = 0, device: int | None = 7, extra: int = 0, absolute: bool = False) -> None:
        with self.lock:
            self.tick += 1
            r = api.RAWINPUT()
            r.header.dwType, r.header.hDevice = 0, device
            r.mouse.usFlags, r.mouse.lLastX, r.mouse.lLastY = 3 if absolute else 0, dx, dy
            r.mouse.usButtonFlags, r.mouse.usButtonData, r.mouse.ulExtraInformation = flags, data & 0xFFFF, extra
            if absolute:
                self.cursor = self.desk[0] + (dx * self.desk[2] >> 16), self.desk[1] + (dy * self.desk[3] >> 16)
            else:
                self.cursor = self.cursor[0] + dx, self.cursor[1] + dy
            self._raw(2, r)

    def person_key(self, vk: int, pressed: bool = True, device: int | None = 8, extra: int = 0) -> None:
        with self.lock:
            self.tick += 1
            r = api.RAWINPUT()
            r.header.dwType, r.header.hDevice = 1, device
            r.keyboard.VKey, r.keyboard.Flags, r.keyboard.ExtraInformation = strokes.sided(vk), 0 if pressed else 1, extra
            (self.down.add if pressed else self.down.discard)(vk)
            mods = sum({v for v in (1 * bool(self.down & {0xA4, 0xA5}), 2 * bool(self.down & {0xA2, 0xA3}), 4 * bool(self.down & {0xA0, 0xA1}), 8 * bool(self.down & {0x5B, 0x5C}))})
            if pressed and (mods, vk) in self.hotkeys:
                window, number = self.hotkeys[mods, vk]
                self.messages.append((window, api.WM_HOTKEY, number, 0))
                self.bell.notify_all()
                self.provider = ME
            self._raw(6, r)

    def packet(self) -> None:
        """Another program sends a character without a key: raw input says nothing of it, the clock does."""
        with self.lock:
            self.tick += 500
            self.last = self.tick
            self.bell.notify_all()

    def switch_desktop(self, ours: bool) -> None:
        with self.lock:
            self.input_desktop = ours
            for event, proc in list(self.events.values()):
                if event == api.EVENT_SYSTEM_DESKTOPSWITCH:
                    proc(1, event, 0, 0, 0, 0, 0)

    def bring(self, hwnd: int) -> None:
        """Another window comes to the front, by somebody else's hand."""
        with self.lock:
            self.front = hwnd
            for event, proc in list(self.events.values()):
                if event == api.EVENT_SYSTEM_FOREGROUND:
                    proc(1, event, hwnd, 0, 0, 0, 0)

    def tell_session(self, code: int) -> None:
        with self.lock:
            for window in self.procs:
                self.messages.append((window, api.WM_WTSSESSION_CHANGE, code, 1))
            self.bell.notify_all()

    # ---------------------------------------------------------------- user32: sending

    def SendInput(self, n: int, events: Any, size: int) -> int:
        with self.lock:
            if size != 40 or not n:
                self.error = 87
                return 0
            if not self.input_desktop:
                self.error = DENIED
                return 0
            self.tick += 1
            if self._level(self.front) > self.levels[ME]:
                return n                            # thrown away, and nobody is told
            self.last, self.provider, batch = self.tick, ME, []
            for i in range(n):
                e = events[i]
                if e.type == 0:
                    m = e.mi
                    batch.append({"mouse": m.dwFlags, "data": C.c_int32(m.mouseData).value, "x": m.dx, "y": m.dy, "mark": m.dwExtraInfo})
                    if m.dwFlags & api.MOUSEEVENTF_MOVE and not self.held_back:
                        assert m.dwFlags & api.MOUSEEVENTF_ABSOLUTE and m.dwFlags & api.MOUSEEVENTF_VIRTUALDESK
                        self.cursor = self.desk[0] + (m.dx * self.desk[2] >> 16), self.desk[1] + (m.dy * self.desk[3] >> 16)
                    batch[-1]["at"] = self.cursor
                    r = api.RAWINPUT()
                    r.header.dwType, r.mouse.usFlags, r.mouse.lLastX, r.mouse.lLastY = 0, 3, m.dx, m.dy
                    r.mouse.usButtonFlags = {2: 1, 4: 2, 8: 4, 0x10: 8, 0x20: 0x10, 0x40: 0x20, 0x800: 0x400, 0x1000: 0x800}.get(m.dwFlags & 0x1FFE, 0)
                    r.mouse.ulExtraInformation = m.dwExtraInfo & 0xFFFFFFFF
                    self._raw(2, r)
                else:
                    k, up = e.ki, bool(e.ki.dwFlags & api.KEYEVENTF_KEYUP)
                    batch.append({"vk": k.wVk, "scan": k.wScan, "flags": k.dwFlags, "up": up, "mark": k.dwExtraInfo})
                    if k.dwFlags & api.KEYEVENTF_UNICODE:
                        assert k.wVk == 0 and not k.dwFlags & ~6
                        continue                    # no raw input for these: Wine's test of input.c on real Windows
                    (self.down.discard if up else self.down.add)(k.wVk)
                    r = api.RAWINPUT()
                    r.header.dwType, r.keyboard.VKey, r.keyboard.MakeCode, r.keyboard.Flags = 1, strokes.sided(k.wVk), k.wScan, int(up)
                    r.keyboard.ExtraInformation = 0 if self.resent else k.dwExtraInfo & 0xFFFFFFFF
                    self._raw(6, r)
            self.sent.append(batch)
            then, self.after_send = self.after_send, None
        if then:
            then()
        return n

    def GetCursorPos(self, p: Any) -> int:
        p[0].x, p[0].y = self.cursor
        return int(self.input_desktop)

    def GetSystemMetrics(self, i: int) -> int:
        return {0: 1920, 1: 1080, 23: int(self.swapped), 76: self.desk[0], 77: self.desk[1], 78: self.desk[2], 79: self.desk[3]}[i]

    def GetAsyncKeyState(self, vk: int) -> int:
        return -32768 if vk in self.down else 0

    def GetKeyboardLayout(self, thread: int) -> int:
        return self.layout

    def GetKeyboardLayoutList(self, n: int, found: Any) -> int:
        for i, h in enumerate(self.layouts[:n]):
            found[i] = h
        return len(self.layouts)

    def VkKeyScanExW(self, ch: str, layout: int) -> int:
        if layout == THAI:
            return THAI_KEYS.get(ch, -1)
        if layout == GERMAN and ch in "/@":
            return {"/": 0x137, "@": 0x651}[ch]                 # Shift+7; AltGr+Q
        s = strokes.US.get(ch)
        return s.vk | s.shift << 8 if s else -1

    def MapVirtualKeyExW(self, vk: int, kind: int, layout: int) -> int:
        assert kind == 4
        return next((s.scan for s in (*strokes.US.values(), *strokes.NAMED.values()) if s.vk == vk), 0)

    def SystemParametersInfoW(self, what: int, a: int, p: Any, b: int) -> int:
        C.cast(p, C.POINTER(C.c_uint32))[0] = self.routing
        return 1

    # ---------------------------------------------------------------- user32: noticing

    def RegisterRawInputDevices(self, p: Any, n: int, size: int) -> int:
        assert size == 16
        with self.lock:
            for i in range(n):
                d = p[i]
                assert d.usUsagePage == 1
                if d.dwFlags & api.RIDEV_REMOVE:
                    assert not d.hwndTarget         # the documentation: it fails otherwise
                    self.raw.pop(d.usUsage, None)
                else:
                    assert d.dwFlags == api.RIDEV_INPUTSINK and d.hwndTarget
                    self.raw[d.usUsage] = d.hwndTarget
        return 1

    def GetRawInputBuffer(self, p: Any, size: Any, header: int) -> int:
        assert header == 24
        with self.lock:
            at, n, me = 0, 0, threading.get_ident()
            for entry in [e for e in self.queue if e[0] == me]:
                blob = entry[1]
                if at + len(blob) > size[0]:
                    break
                self.queue.remove(entry)
                C.memmove(p + at, blob, len(blob))
                at += len(blob) + 7 & ~7
                n += 1
            return n

    def GetLastInputInfo(self, p: Any) -> int:
        assert p[0].cbSize == 8
        p[0].dwTime = self.last
        return 1

    def GetTickCount(self) -> int:
        return self.tick

    def RegisterHotKey(self, window: int, number: int, mods: int, vk: int) -> int:
        with self.lock:
            if (mods & 0xF, vk) in self.taken or (mods & 0xF, vk) in self.hotkeys:
                self.error = 1409
                return 0
            self.hotkeys[mods & 0xF, vk] = window, number
            return 1

    def UnregisterHotKey(self, window: int, number: int) -> int:
        with self.lock:
            for k in [k for k, v in self.hotkeys.items() if v == (window, number)]:
                del self.hotkeys[k]
        return 1

    def RegisterClassExW(self, p: Any) -> int:
        assert p[0].cbSize == 80 and p[0].lpszClassName
        self.kind = api.WNDPROC(C.cast(p[0].lpfnWndProc, C.c_void_p).value)       # Windows keeps the address, not our structure
        return 1

    def CreateWindowExW(self, *a: Any) -> int:
        hwnd = self.new()
        self.procs[hwnd], self.owner[hwnd] = self.kind, threading.get_ident()
        return hwnd

    def DestroyWindow(self, hwnd: int) -> int:
        with self.lock:
            self.procs.pop(hwnd, None)
            self.raw = {usage: window for usage, window in self.raw.items() if window != hwnd}
        return 1

    def DefWindowProcW(self, *a: Any) -> int:
        return 0

    def PostMessageW(self, hwnd: int, message: int, w: int, l: int) -> int:
        with self.lock:
            self.messages.append((hwnd, message, w, l))
            self.bell.notify_all()
        return 1

    def PeekMessageW(self, p: Any, hwnd: int, low: int, high: int, remove: int) -> int:
        assert not low <= api.WM_INPUT <= high, "it would take raw input out of the queue"
        with self.lock:
            for i, (window, message, w, l) in enumerate(self.messages):
                if low <= message <= high and self.owner.get(window) == threading.get_ident():
                    del self.messages[i]
                    p[0].hwnd, p[0].message, p[0].wParam, p[0].lParam = window, message, w, l
                    return 1
        return 0

    def DispatchMessageW(self, p: Any) -> int:
        proc = self.procs.get(p[0].hwnd)
        return proc(p[0].hwnd, p[0].message, p[0].wParam, p[0].lParam) if proc else 0

    def MsgWaitForMultipleObjectsEx(self, n: int, handles: Any, ms: int, mask: int, flags: int) -> int:
        with self.bell:
            me, until = threading.get_ident(), time.monotonic() + ms / 1000
            while not any(t == me for t, _ in self.queue) and not any(self.owner.get(m[0]) == me for m in self.messages) and (left := until - time.monotonic()) > 0:
                self.bell.wait(left)
        return 0

    def SetWinEventHook(self, low: int, high: int, module: Any, proc: Any, *a: Any) -> int:
        h = self.new()
        self.events[h] = low, api.WINEVENTPROC(C.cast(proc, C.c_void_p).value)
        return h

    def UnhookWinEvent(self, h: int) -> int:
        return int(self.events.pop(h, None) is not None)

    # ---------------------------------------------------------------- user32: windows

    def _at(self, x: int, y: int) -> int:
        return next((w.get("part", h) for h, w in self.windows.items() if not w["small"] and w["rect"][0] <= x < w["rect"][0] + w["rect"][2] and w["rect"][1] <= y < w["rect"][1] + w["rect"][3]), 0)

    def GetForegroundWindow(self) -> int:
        return self.front

    def SetForegroundWindow(self, hwnd: int) -> int:
        with self.lock:
            if self.provider != ME or self.menu:
                return 0
            self.front = hwnd
            return 1

    def SwitchToThisWindow(self, hwnd: int, alt: int) -> None:
        if not self.menu:
            self.front = hwnd

    def GetWindowThreadProcessId(self, hwnd: int, p: Any) -> int:
        if p:
            p[0] = self.windows.get(hwnd, {"pid": 0})["pid"]
        return 77

    def WindowFromPoint(self, p: Any) -> int:
        return self._at(p.x, p.y)

    def GetClassNameW(self, hwnd: int, p: Any, n: int) -> int:
        return self._write(self.windows.get(hwnd, {}).get("kind", ""), p)

    def GetAncestor(self, hwnd: int, kind: int) -> int:
        return self.windows.get(hwnd, {}).get("root", hwnd)

    def GetLastActivePopup(self, hwnd: int) -> int:
        return self.windows[hwnd]["question"] or hwnd

    def IsIconic(self, hwnd: int) -> int:
        return int(self.windows[hwnd]["small"])

    def IsWindow(self, hwnd: int) -> int:
        return int(hwnd in self.windows)

    def ShowWindowAsync(self, hwnd: int, how: int) -> int:
        self.windows[hwnd]["small"] = False
        return 1

    def SendMessageTimeoutW(self, *a: Any) -> int:
        return 1

    def GetGUIThreadInfo(self, thread: int, p: Any) -> int:
        assert p[0].cbSize == 72
        p[0].flags = 0x4 if self.menu else 0
        p[0].hwndFocus = self.windows.get(self.front, {}).get("part", self.front)
        return 1

    def GetThreadDesktop(self, thread: int) -> int:
        return 55

    def GetUserObjectInformationW(self, h: int, what: int, p: Any, n: int, size: Any) -> int:
        assert what == 6 and n == 4
        C.cast(p, C.POINTER(C.c_int32))[0] = int(self.input_desktop)
        return 1

    def SetProcessDpiAwarenessContext(self, value: int) -> int:
        if self.dpi:
            self.error = DENIED                     # it has been said already, by the manifest or by us
            return 0
        self.dpi = C.c_int64(value or 0).value
        return 1

    def GetThreadDpiAwarenessContext(self) -> int:
        return C.c_uint64(self.dpi).value

    def AreDpiAwarenessContextsEqual(self, a: int, b: int) -> int:
        return int(a == b)

    # ---------------------------------------------------------------- clipboard

    def OpenClipboard(self, hwnd: int) -> int:
        if self.clip_open:
            return 0
        self.clip_open = True
        return 1

    def CloseClipboard(self) -> int:
        self.clip_open = False
        return 1

    def EmptyClipboard(self) -> int:
        self.clip.clear()
        self.sequence += 1
        return 1

    def EnumClipboardFormats(self, after: int) -> int:
        all_ = [f for f, _ in self.clip]
        i = all_.index(after) + 1 if after else 0
        return all_[i] if i < len(all_) else 0

    def GetClipboardData(self, f: int) -> int:
        data = dict(self.clip)[f]
        if not data:
            return 0
        h = self.GlobalAlloc(2, len(data))
        C.memmove(self.memory[h], data, len(data))
        return h

    def SetClipboardData(self, f: int, h: int) -> int:
        assert self.clip_open
        self.clip.append((f, self.memory.pop(h).raw))
        self.sequence += 1
        return h

    def RegisterClipboardFormatW(self, name: str) -> int:
        return self.formats.setdefault(name, 0xC000 + len(self.formats))

    def GetClipboardFormatNameW(self, f: int, p: Any, n: int) -> int:
        return self._write(next((k for k, v in self.formats.items() if v == f), ""), p)

    @staticmethod
    def _write(text: str, p: Any) -> int:
        for i, ch in enumerate(text + "\0"):
            C.cast(p, C.POINTER(C.c_wchar))[i] = ch
        return len(text)

    def GetClipboardSequenceNumber(self) -> int:
        return self.sequence

    # ---------------------------------------------------------------- kernel32, advapi32, wtsapi32, winmm

    def GetCurrentThreadId(self) -> int:
        return threading.get_native_id()

    def GetCurrentProcess(self) -> int:
        return C.c_uint64(-1).value

    def OpenProcess(self, access: int, inherit: int, pid: int) -> int:
        assert access == 0x1000
        if self.levels.get(pid, 0) is None:
            self.error = DENIED
            return 0
        return 0x5000 + pid if pid in self.levels else 0

    def OpenProcessToken(self, process: int, access: int, p: Any) -> int:
        p[0] = 0x9000 + (ME if process == C.c_uint64(-1).value else process - 0x5000)
        return 1

    def GetTokenInformation(self, token: int, what: int, p: int, n: int, size: Any) -> int:
        assert what == 25 and n >= 28
        C.cast(p, C.POINTER(C.c_uint64))[0] = p + 16
        C.memmove(p + 16, bytes([1, 1, 0, 0, 0, 0, 0, 16]) + self.levels[token - 0x9000].to_bytes(4, "little"), 12)      # S-1-16-...
        return 1

    def GetSidSubAuthorityCount(self, sid: Any) -> Any:
        return C.cast(sid + 1, C.POINTER(C.c_ubyte))

    def GetSidSubAuthority(self, sid: Any, i: int) -> Any:
        return C.cast(sid + 8 + 4 * i, C.POINTER(C.c_uint32))

    def CloseHandle(self, h: int) -> int:
        self.wishes.pop(h, None)
        return 1

    def GetModuleHandleW(self, name: Any) -> int:
        return 0x400000

    def SetProcessInformation(self, h: int, what: int, p: Any, n: int) -> int:
        assert what == 4 and n == 12
        self.throttle.append(tuple(C.cast(p, C.POINTER(C.c_uint32))[:3]))
        return 1

    def PowerCreateRequest(self, p: Any) -> int:
        assert p[0].Flags == 1 and p[0].SimpleReasonString
        h = self.new()
        self.wishes[h] = set()
        return h

    def PowerSetRequest(self, h: int, kind: int) -> int:
        self.wishes[h].add(kind)
        return 1

    def PowerClearRequest(self, h: int, kind: int) -> int:
        self.wishes[h].discard(kind)
        return 1

    def GlobalAlloc(self, flags: int, n: int) -> int:
        h = self.new()
        self.memory[h] = C.create_string_buffer(n)
        return h

    def GlobalLock(self, h: int) -> int:
        return C.addressof(self.memory[h])

    def GlobalUnlock(self, h: int) -> int:
        return 0

    def GlobalSize(self, h: int) -> int:
        return len(self.memory[h])

    def GlobalFree(self, h: int) -> int:
        self.memory.pop(h, None)
        return 0

    def WTSRegisterSessionNotification(self, hwnd: int, what: int) -> int:
        self.not_yet -= 1
        return int(self.not_yet < 0)

    def WTSUnRegisterSessionNotification(self, hwnd: int) -> int:
        return 1

    def WTSQuerySessionInformationW(self, server: Any, session: int, what: int, p: Any, n: Any) -> int:
        assert session == 0xFFFFFFFF and what == 25
        self.info = api.WTSINFOEX_HEAD(1, 0, 1, 0 if self.active else 4, 0 if self.locked else 1)
        p[0], n[0] = C.addressof(self.info), 232
        return 1

    def WTSFreeMemory(self, p: Any) -> None:
        return None

    def timeBeginPeriod(self, ms: int) -> int:
        self.exact += 1
        return 0

    def timeEndPeriod(self, ms: int) -> int:
        self.exact -= 1
        return 0


windows = Windows()


class Library:
    def __init__(self, name: str, use_last_error: bool = False):
        assert use_last_error

    def __getattr__(self, name: str) -> Function:
        assert hasattr(Windows, name), name
        self.__dict__[name] = f = Function(windows, name)
        return f


C.WinDLL = Library                                      # type: ignore[attr-defined]
C.get_last_error = lambda: windows.error                # type: ignore[attr-defined]
sys.dont_write_bytecode = True
from win import api, strokes  # noqa: E402
