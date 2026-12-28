"""An imitation of the part of Windows that mouse and keyboard need, to try the logic of driver/win on every computer.

It behaves the way the documentation and our own runs on real machines say, so it proves that our code is consistent with that picture,
not that the picture is right: for that there is tests/real/win. Every call goes through a real ctypes function: a wrong type of an
argument, a struct instead of a pointer or a missing cast fails here as it would there. `install()` puts it in the place of Windows.
"""
from __future__ import annotations

import ctypes as C
import struct
import threading
import time
from collections import deque
from typing import Any, Callable

from khubin.driver.system import inside
from khubin.driver.win import api, strokes
from khubin.driver.win.capture.layouts import MonitorInfo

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


class Program:
    """How a program gets its text. Windows has one single place for the character of a key without a key; that of the key fetched last lies
    there, and the program asks for it when it works a key off. `burst`: it fetches all keys that are there before it works off any of them, as
    Notepad of Windows 11 seems to do. `busy`: it looks for nothing at the moment. `late`: so many seconds after it has fetched something it
    works it off, although it answers all the time."""

    def __init__(self, burst: bool, busy: Callable[[], bool] = lambda: False, late: float = 0) -> None:
        self.burst, self.busy, self.place, self.late, self.since = burst, busy, 0, late, 0.0
        self.queue: deque[tuple[bool, int]] = deque()               # pressed, character
        self.fetched: list[bool] = []
        self.box: Any = None
        self.units: list[int] = []

    def look(self) -> bool:
        """One call of PeekMessage: it answers what others have sent, then it gets the next key or finds that there is none."""
        if self.busy():
            return False
        found = bool(self.queue)
        if found:
            pressed, self.place = self.queue.popleft()
            self.fetched.append(pressed)
            self.since = time.monotonic()
        if (not found or not self.burst) and time.monotonic() - self.since >= self.late:
            self._work()
        return True

    def _work(self) -> None:
        self.units += [self.place for pressed in self.fetched if pressed]
        self.fetched.clear()

    @property
    def text(self) -> str:
        return b"".join(u.to_bytes(2, "little") for u in self.units).decode("utf-16-le", "replace")


class Box:
    """A text box of Windows that can be read. `rich`: a line end counts as one, and is handed out as two. `change`: what it makes of a character."""

    def __init__(self, text: str = "", rich: bool = True, change: Callable[[str], str] = lambda c: c, pastes: bool = True, secret: int = 0) -> None:
        self.text, self.rich, self.change, self.pastes, self.secret = text.encode("utf-16-le"), rich, change, pastes, secret
        self.marked = (len(self.text) // 2,) * 2

    def put(self, text: str, pasted: bool = False) -> None:
        if not pasted:
            text = self.change(text)
        raw = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r" if self.rich else "\r\n").encode("utf-16-le", "surrogatepass")
        a, b = self.marked
        self.text = self.text[:2 * a] + raw + self.text[2 * b:]
        self.marked = (a + len(raw) // 2,) * 2

    def answer(self, message: int, w: int, l: int, p: Any) -> int:
        told = self.text.decode("utf-16-le", "surrogatepass")
        told = (told.replace("\r", "\r\n") if self.rich else told).encode("utf-16-le", "surrogatepass")
        if message == 0xB0:
            for place, value in zip((w, l), self.marked):
                C.c_uint32.from_address(place).value = value
        elif message == 0xB1:
            self.marked = (w, l)
        elif message == 0xD2:
            p[0] = self.secret
        elif message == 0xE:
            p[0] = len(told) // 2
        elif message == 0xD:
            assert not self.secret and w >= len(told) // 2 + 1
            C.memmove(l, told + b"\0\0", len(told) + 2)
            p[0] = len(told) // 2
        else:
            raise AssertionError(hex(message))
        return 1


class Windows:
    """The desktop. `windows`, topmost first, have a rect, a pid and what else is said about them: kind (their class), title, style, ex."""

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
            self.down: set[int] = set()
            self.sent: list[list[dict]] = []        # each SendInput, as a list of what was in it
            self.tick = 1_000_000
            self.input_desktop = True
            self.locked, self.active, self.saver = False, True, False
            self.layout, self.layouts = US, [US]
            self.levels = {ME: MEDIUM, OTHERS: MEDIUM}
            self.windows: dict[int, dict] = {}      # topmost first: rect, pid, small, above (an owned question)
            self.front = 0
            self.provider = 0                       # which process has sent the last input
            self.menu = False
            self.raw: dict[int, int] = {}           # usage -> window
            self.queue: deque[tuple[int, bytes, int]] = deque()     # thread, event, time: each thread sees only what is for its own windows
            self.rings: set[int] = set()            # threads for which Windows believes that there is raw input. GetRawInputBuffer does not change that
            self.taken_out: dict[int, bytes] = {}   # raw input whose message has left the queue
            self.waits = 0
            self.monitors = {0x111: (0, 0, 1920, 1080, 96)}         # handle: x, y, w, h, dpi
            self.files: dict[int, str] = {}
            self.regions: dict[int, Any] = {}
            self.allowed: list[int] = []
            self.program: Program | None = None     # what has the keyboard, if somebody wants to know what arrives there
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
            self.throttle: list[tuple] = []
            self.dpi = 0
            self.next = 0x10000
            self.after_send: Callable[[], None] | None = None

    def new(self) -> int:
        self.next += 0x10
        return self.next

    def window(self, x: int, y: int, w: int, h: int, pid: int = OTHERS, **more: Any) -> int:
        hwnd = self.new()
        usual = {"small": False, "question": 0, "kind": "Program", "title": "A window", "style": 0xCF0000, "ex": 0}
        self.windows = {hwnd: {"rect": (x, y, w, h), "pid": pid, **usual, **more}, **self.windows}
        return hwnd

    def part(self, hwnd: int, pid: int) -> int:
        """All of what is in a window belongs to another program."""
        child = self.new()
        self.windows[child] = {"rect": (0, 0, 0, 0), "pid": pid, "small": True, "question": 0, "root": hwnd, "kind": "Part", "title": "", "style": 0, "ex": 0}
        self.windows[hwnd]["part"] = child
        return child

    # ---------------------------------------------------------------- what people and other programs do

    def _raw(self, usage: int, blob: Any) -> None:
        if usage in self.raw and self._level(self.front) <= self.levels[ME]:
            size = api.RAWINPUTHEADER.dwType.size * 0 + C.sizeof(api.RAWINPUTHEADER) + (24 if usage == 2 else 16)
            blob.header.dwSize = size
            self.queue.append((self.owner[self.raw[usage]], bytes(blob)[:size], self.tick))
            self.rings.add(self.owner[self.raw[usage]])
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
            mods = sum(bit for bit, either in ((1, {0xA4, 0xA5}), (2, {0xA2, 0xA3}), (4, {0xA0, 0xA1}), (8, {0x5B, 0x5C})) if self.down & either)
            if pressed and (mods, vk) in self.hotkeys:
                window, number = self.hotkeys[mods, vk]
                self.messages.append((window, api.WM_HOTKEY, number, 0))
                self.bell.notify_all()
                self.provider = ME
            self._raw(6, r)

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
            self.provider, batch = ME, []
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
                        if self.program and self.program.box:
                            if not up:
                                self.program.box.put(chr(k.wScan))
                        elif self.program:
                            self.program.queue.append((not up, k.wScan))
                        continue                    # no raw input for these: Wine's test of input.c on real Windows, and our own first run
                    (self.down.discard if up else self.down.add)(k.wVk)
                    if self.program and self.program.box and not up:
                        box = self.program.box
                        if k.wVk in (0x0D, 0x09):
                            box.put({0x0D: "\n", 0x09: "\t"}[k.wVk], True)
                        elif k.wVk == 0x56 and 0xA2 in self.down and box.pastes:
                            box.put(dict(self.clip)[13].decode("utf-16-le").rstrip("\0"), True)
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

    def GetRawInputData(self, handle: int, what: int, p: Any, size: Any, header: int) -> int:
        assert what == 0x10000003 and header == 24
        with self.lock:
            blob = self.taken_out.pop(handle)
        assert size[0] >= len(blob)
        C.memmove(p, blob, len(blob))
        return len(blob)

    def GetTickCount(self) -> int:
        return self.tick & 0xFFFFFFFF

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
        self.procs[hwnd], self.owner[hwnd] = None if a[1] == "Static" else self.kind, threading.get_ident()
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
            if message == 0x102 and self.program and self.program.box:
                self.program.box.put(chr(w), True)          # it carries its own character: nothing garbles it
                return 1
            self.messages.append((hwnd, message, w, l))
            self.bell.notify_all()
        return 1

    def PeekMessageW(self, p: Any, hwnd: int, low: int, high: int, remove: int) -> int:
        """Whoever leaves WM_INPUT out never lets Windows forget that there was some: see SDL, issue 9409."""
        me, all_ = threading.get_ident(), low == high == 0
        with self.lock:
            for i, (window, message, w, l) in enumerate(self.messages):
                if (all_ or low <= message <= high) and self.owner.get(window) == me:
                    if remove:
                        del self.messages[i]
                    p[0].hwnd, p[0].message, p[0].wParam, p[0].lParam = window, message, w, l
                    return 1
            if all_ or low <= api.WM_INPUT <= high:
                if entry := next((e for e in self.queue if e[0] == me), None):
                    handle = self.new()
                    if remove:
                        self.queue.remove(entry)
                        self.taken_out[handle] = entry[1]
                    p[0].hwnd, p[0].message, p[0].wParam, p[0].lParam = next(iter(self.raw.values()), 0), api.WM_INPUT, 1, handle
                    p[0].time = entry[2] & 0xFFFFFFFF
                    return 1
                self.rings.discard(me)
        return 0

    def DispatchMessageW(self, p: Any) -> int:
        proc = self.procs.get(p[0].hwnd)
        return proc(p[0].hwnd, p[0].message, p[0].wParam, p[0].lParam) if proc else 0

    def MsgWaitForMultipleObjectsEx(self, n: int, handles: Any, ms: int, mask: int, flags: int) -> int:
        with self.bell:
            self.waits += 1
            me, until = threading.get_ident(), time.monotonic() + ms / 1000
            while me not in self.rings and not any(self.owner.get(m[0]) == me for m in self.messages):
                if (left := until - time.monotonic()) <= 0:
                    return 258                      # WAIT_TIMEOUT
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
        there = (h for h, w in self.windows.items() if not w["small"] and not w.get("hidden") and not w["ex"] & 0x20 and inside(w["rect"], x, y))
        return next((self.windows[h].get("part", h) for h in there), 0)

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

    def QueryFullProcessImageNameW(self, process: int, how: int, p: Any, n: Any) -> int:
        return self._write(self.files.get(process - 0x5000, "C:\\Programs\\program.exe"), p)

    def CoIncrementMTAUsage(self, p: Any) -> int:
        return 0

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

    def SendMessageTimeoutW(self, hwnd: int, message: int, w: int, l: int, how: int, ms: int, p: Any) -> int:
        if not self.program:
            return int(message == 0)
        if self.program.box and message != 0:
            return self.program.box.answer(message, w, l, p)
        with self.lock:
            answered = self.program.look()
            if message == 0xB0:                     # EM_GETSEL
                assert "edit" in self.windows[hwnd]["kind"].lower()
                for place in (w, l):
                    C.c_uint32.from_address(place).value = len(self.program.units)
            elif message in (0xD, 0xE):
                told = b"".join(u.to_bytes(2, "little") for u in self.program.units)
                p[0] = len(told) // 2
                if message == 0xD:
                    C.memmove(l, told, len(told))
        if not answered:
            time.sleep(ms / 1000)
        return int(answered)

    def GetGUIThreadInfo(self, thread: int, p: Any) -> int:
        assert p[0].cbSize == 72
        p[0].flags = 0x4 if self.menu else 0
        p[0].hwndFocus = self.windows.get(self.front, {}).get("part", self.front)
        return 1

    # ---- for the list of windows, and monitors

    def EnumWindows(self, each: Any, data: int) -> int:
        for h in [h for h, w in self.windows.items() if "root" not in w]:
            if not each(h, 0):
                break
        return 1

    def EnumChildWindows(self, parent: int, each: Any, data: int) -> int:
        for h in [h for h, w in self.windows.items() if w.get("root") == parent]:
            if not each(h, 0):
                break
        return 1

    def IsWindowVisible(self, hwnd: int) -> int:
        return int(hwnd in self.windows and not self.windows[hwnd].get("hidden"))

    def GetWindowTextW(self, hwnd: int, p: Any, n: int) -> int:
        return self._write(self.windows[hwnd]["title"], p)

    def GetWindowLongPtrW(self, hwnd: int, what: int) -> int:
        w = self.windows.get(hwnd, {})
        return w.get({-16: "style", -20: "ex"}[what], 0)

    def GetWindow(self, hwnd: int, what: int) -> int:
        assert what == 4
        return self.windows.get(hwnd, {}).get("owner", 0)

    def GetWindowRect(self, hwnd: int, p: Any) -> int:
        x, y, w, h = self.windows[hwnd]["rect"]
        edge = 7 if self.windows[hwnd]["style"] & 0x40000 else 0                    # the border that nobody sees
        p[0].left, p[0].top, p[0].right, p[0].bottom = x - edge, y, x + w + edge, y + h + edge
        return 1

    def CreateRectRgn(self, *place: int) -> int:
        h = self.new()
        self.regions[h] = []
        return h

    def GetWindowRgn(self, hwnd: int, region: int) -> int:
        self.regions[region] = self.windows[hwnd].get("region")
        return 0 if self.regions[region] is None else 3

    def GetRegionData(self, region: int, size: int, p: Any) -> int:
        rects = self.regions[region]
        if p:
            C.memmove(p, struct.pack("<8I", 32, 1, len(rects), 0, 0, 0, 0, 0) + b"".join(struct.pack("<4i", x, y, x + w, y + h) for x, y, w, h in rects), size)
        return 32 + 16 * len(rects)

    def DeleteObject(self, h: int) -> int:
        self.regions.pop(h)
        return 1

    def DwmGetWindowAttribute(self, hwnd: int, what: int, p: Any, n: int) -> int:
        if what == 14:
            C.cast(p, C.POINTER(C.c_uint32))[0] = self.windows[hwnd].get("cloaked", 0)
        else:
            assert what == 9 and n == 16
            x, y, w, h = self.windows[hwnd]["rect"]
            C.cast(p, C.POINTER(api.RECT))[0] = api.RECT(x, y, x + w, y + h)
        return 0

    def GetClipCursor(self, p: Any) -> int:
        x, y, w, h = (0, 0, 200, 200) if self.held_back else self.desk
        p[0].left, p[0].top, p[0].right, p[0].bottom = x, y, x + w, y + h
        return 1

    def EnumDisplayMonitors(self, dc: Any, rect: Any, each: Any, data: int) -> int:
        for h in self.monitors:
            each(h, 0, 0, 0)
        return 1

    def GetMonitorInfoW(self, h: int, p: int) -> int:
        if h not in self.monitors:
            return 0
        info, (x, y, w, high, _) = MonitorInfo.from_address(p), self.monitors[h]
        assert info.cbSize == 104
        info.rcMonitor, info.dwFlags = api.RECT(x, y, x + w, y + high), int(x == y == 0)
        return 1

    def GetDpiForMonitor(self, h: int, kind: int, x: Any, y: Any) -> int:
        x[0] = y[0] = self.monitors[h][4]
        return 0

    def MonitorFromPoint(self, p: Any, how: int) -> int:
        return next((h for h, (x, y, w, high, _) in self.monitors.items() if x <= p.x < x + w and y <= p.y < y + high), next(iter(self.monitors), 0))

    def AllowSetForegroundWindow(self, pid: int) -> int:
        self.allowed.append(pid)
        return 1

    def GetThreadDesktop(self, thread: int) -> int:
        return 55

    def GetUserObjectInformationW(self, h: int, what: int, p: Any, n: int, size: Any) -> int:
        assert what == 6 and n == 4
        C.cast(p, C.POINTER(C.c_int32))[0] = int(self.input_desktop)
        return 1

    def SystemParametersInfoW(self, what: int, n: int, p: Any, how: int) -> int:
        assert (what, n, how) == (0x72, 0, 0)
        C.cast(p, C.POINTER(C.c_int32))[0] = int(self.saver)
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

    def SetPriorityClass(self, h: int, what: int) -> int:
        assert h == C.c_uint64(-1).value and what == 0x8000
        return 1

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


def install(monkeypatch: Any) -> Windows:
    windows.reset()
    for name, functions in api.TABLE.items():
        library = getattr(api, name)
        for function, (result, *arguments) in functions.items():
            if hasattr(Windows, function):
                f = Function(windows, function)
                f.restype, f.argtypes = result, arguments
                monkeypatch.setitem(vars(library), function, f)
    monkeypatch.setattr(api.sys, "platform", "win32")
    monkeypatch.setattr(C, "get_last_error", lambda: windows.error, raising=False)
    return windows
