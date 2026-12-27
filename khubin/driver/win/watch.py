"""Hears the mouse and the keys of the person among our own, and which window comes to the front.

It reads raw input. Windows puts that into our queue whatever window is in front and goes on without us, so nobody's mouse
becomes slower, and nothing breaks when Python is busy for a moment. A low level hook would be asked before every single
event: the person's mouse waits for the answer, Windows drops the hook without a word when it takes too long, and while one
is there, what we send no longer goes out in one piece.

It runs in a process in which nothing else computes, see lookout.py: as a thread of the driver it has needed up to 824 ms.

What raw input does not show, to anybody without special rights: what goes to a window with more rights than ours (there we can do
nothing either), what happens on the lock screen, and characters that another program sends without a key (a remote desktop
does that for text from a phone).
"""
from __future__ import annotations

import ctypes as C
import math
import threading
import time
import traceback
from concurrent.futures import Future
from contextlib import suppress
from queue import Empty, SimpleQueue
from typing import Any, Callable

from ..keys import Combo
from ..own import Own
from ..person import Person
from . import windows
from .api import (ERROR_HOTKEY_ALREADY_REGISTERED, EVENT_SYSTEM_DESKTOPSWITCH, EVENT_SYSTEM_FOREGROUND, MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT,
                  MOD_WIN, MOUSE_MOVE_ABSOLUTE, MOUSE_VIRTUAL_DESKTOP, MSG, PM_REMOVE, QS_ALLINPUT, RAWINPUT, RAWINPUTDEVICE, RAWINPUTHEADER, RAWKEYBOARD,
                  RAWMOUSE, RI_4_DOWN, RI_5_DOWN, RI_HWHEEL, RI_KEY_BREAK, RI_LEFT_DOWN, RI_MIDDLE_DOWN, RI_RIGHT_DOWN, RI_WHEEL, RID_INPUT, RIDEV_INPUTSINK,
                  RIDEV_REMOVE, RIM_TYPEKEYBOARD, RIM_TYPEMOUSE, SM_CXSCREEN, SM_CXVIRTUALSCREEN, SM_CYSCREEN, SM_CYVIRTUALSCREEN, UINT, USAGE_KEYBOARD,
                  USAGE_MOUSE, USAGE_PAGE_GENERIC, WINEVENT_OUTOFCONTEXT, WINEVENTPROC, WM_APP, WM_HOTKEY, WM_INPUT, WNDCLASSEXW, WNDPROC, WS_EX_NOACTIVATE,
                  WS_EX_TOOLWINDOW, WS_POPUP, error, kernel32, user32)
from .ledger import Ledger, ledger_of
from .send import MARK, NUMBERS, OURS
from .strokes import MOD_BITS, mod_bits, sided, stroke

AWAKE = 500                     # ms until the thread comes round again even though nothing has come
SLEEPS = 2.0                    # seconds after which it hangs
BUFFER = 8192                   # bytes: some 170 events in one go
MANY = 32                       # so many are read one by one, before the rest is taken in one go
TICK, LATEST = 0.016, 1.0       # seconds: so long the clock on a message of Windows stands still; and one that claims to be older has a wrong time on it
FAILED = 0xFFFFFFFF
PEN_OR_TOUCH = 0xFF515700       # what Windows writes on the mouse events it makes out of a pen or a finger; the last byte varies
BUTTONS = {RI_LEFT_DOWN: 1, RI_MIDDLE_DOWN: 2, RI_RIGHT_DOWN: 3, RI_4_DOWN: 8, RI_5_DOWN: 9}        # the numbers that X11 has for them
VK_ESCAPE, VK_LWIN, VK_RWIN, VK_NONE = 0x1B, 0x5B, 0x5C, 0xFF
HOLDS = {"Shift_L": MOD_SHIFT, "Shift_R": MOD_SHIFT, "Control_L": MOD_CONTROL, "Control_R": MOD_CONTROL, "Alt_L": MOD_ALT, "Super_L": MOD_WIN}
SHORTCUT, NEW_ONE = 1, 2        # our numbers for it, and for one that is only tried
# Here a click with the right button pastes. What the old console, Windows Terminal, PuTTY and Git Bash call their windows.
TERMINALS = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PuTTY", "mintty"}


def happened(stamp: int) -> float:
    """The time on a message, as time.monotonic() counts, and rather too early than too late. On a computer that is busy we hear of a key late."""
    late = (kernel32.GetTickCount() - stamp & 0xFFFFFFFF) / 1000            # it begins again at 0 after 49 days
    return time.monotonic() - late - TICK if late < LATEST else math.inf


class Watch(threading.Thread):
    """See Watch in driver/system.py."""

    def __init__(self, person: Person, own: Own, layout_changed: Callable[[], None], ledger: Ledger | None = None):
        super().__init__(name="watch", daemon=True)
        self._person, self._own, self._ledger = person, own, ledger or ledger_of(person.driver)
        self._at: tuple[int, int] | None = None                     # where a remote desktop has put the pointer last
        self._shortcut: tuple[int, int] | None = None               # virtual key, MOD_ bits
        self._window = 0                # ours, never shown
        self._listening: set[int] = set()
        self._rested = False
        self._awake_at = 0.0
        self._leave = False
        self._ready = threading.Event()
        self._todo: SimpleQueue[tuple[Future, Callable[[], Any]]] = SimpleQueue()
        self._buffer = (C.c_uint64 * (BUFFER // 8 + 8))()           # the end is spare: the last event may be shorter than a RAWINPUT

    # ---- what the driver asks of us, from other threads

    def set_hotkey(self, combo: Combo) -> str:
        s, mods = stroke(combo.key, 0), 0
        for m in combo.mods:
            mods |= HOLDS.get(m, 0)
        if s is None or not mods or not self._ready.wait(3) or not self._window:
            return "bad"
        return self._inside(lambda: self._register(s.vk, mods)).result(3)

    def sees(self) -> bool:
        return self._listening >= {USAGE_KEYBOARD, USAGE_MOUSE} and time.monotonic() - self._awake_at < SLEEPS

    def rest(self, on: bool) -> None:
        """Windows shows no mark while somebody listens, but a good mouse reports 8000 times a second, and nobody has to know what is typed."""
        self._inside(lambda: self._listen(not on))

    def end(self) -> None:
        self._leave = True
        self._inside(lambda: None)

    def _inside(self, work: Callable[[], Any]) -> Future:
        """Windows lets only the thread of a window do some things with it."""
        done: Future = Future()
        self._todo.put((done, work))
        if self._window:
            user32.PostMessageW(self._window, WM_APP, 0, 0)
        return done

    # ---- the thread

    def run(self) -> None:
        try:
            self._open()
        except OSError as e:
            print(f"driver: nobody watches the person: {e}", flush=True)
            return
        finally:
            self._ready.set()
        msg = MSG()
        while not self._leave:
            try:
                self._work_off()
                user32.MsgWaitForMultipleObjectsEx(0, None, AWAKE, QS_ALLINPUT, 0)
                self._awake_at = time.monotonic()
                # Only a message says when it happened; GetRawInputBuffer is for a mouse that is quicker than we are. The two belong together, and the
                # queue must be found empty at the end. GetRawInputBuffer alone leaves Windows believing that there is more: then the wait above
                # returns at once, for ever, and this thread takes a whole processor.
                read = 0
                while user32.PeekMessageW(C.byref(msg), None, 0, 0, PM_REMOVE):
                    if msg.message == WM_INPUT:
                        self._one(msg.lParam, msg.time)
                        read += 1
                        if read % MANY == 0:
                            self._read()
                    user32.DispatchMessageW(C.byref(msg))
            except Exception:                           # without this thread nobody can take over or press Esc: it must go on
                traceback.print_exc()
        self._close()

    def _open(self) -> None:
        self._proc = WNDPROC(self._message)             # Windows calls these for as long as we live: they must not be collected
        self._event_proc = WINEVENTPROC(self._desktop_event)
        instance = kernel32.GetModuleHandleW(None)
        name = f"Khubin.Watch.{kernel32.GetCurrentThreadId()}"
        kind = WNDCLASSEXW(cbSize=C.sizeof(WNDCLASSEXW), lpfnWndProc=self._proc, hInstance=instance, lpszClassName=name)
        if not user32.RegisterClassExW(C.byref(kind)):
            raise OSError(f"no window class (error {error()})")
        self._window = user32.CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, name, None, WS_POPUP, 0, 0, 0, 0, None, None, instance, None) or 0
        if not self._window:
            raise OSError(f"no window (error {error()})")
        self._listen(True)
        self._hooks = [user32.SetWinEventHook(e, e, None, self._event_proc, 0, 0, WINEVENT_OUTOFCONTEXT)
                       for e in (EVENT_SYSTEM_DESKTOPSWITCH, EVENT_SYSTEM_FOREGROUND)]
        self._person.turned_to(windows.active())
        self._awake_at = time.monotonic()

    def _close(self) -> None:
        for h in self._hooks:
            user32.UnhookWinEvent(h)
        user32.DestroyWindow(self._window)              # its shortcut and its raw input go with it

    def _listen(self, on: bool) -> None:
        if on == bool(self._listening):
            return
        for usage in (USAGE_KEYBOARD, USAGE_MOUSE):
            wish = RAWINPUTDEVICE(USAGE_PAGE_GENERIC, usage, *((RIDEV_INPUTSINK, self._window) if on else (RIDEV_REMOVE, None)))
            if user32.RegisterRawInputDevices(C.byref(wish), 1, C.sizeof(wish)):
                (self._listening.add if on else self._listening.discard)(usage)
            else:
                print(f"driver: raw input {usage}: error {error()}", flush=True)
        if on:
            self._forget_keys()
            if self._rested:
                self._person.gaps += 1                  # nobody knows what was typed meanwhile
        self._rested = not on

    def _register(self, vk: int, mods: int) -> str:
        if (vk, mods) == self._shortcut:
            return ""
        if not user32.RegisterHotKey(self._window, NEW_ONE, mods | MOD_NOREPEAT, vk):
            return "taken" if error() == ERROR_HOTKEY_ALREADY_REGISTERED else "bad"
        user32.UnregisterHotKey(self._window, NEW_ONE)          # it was free: now for good, in place of the old one
        user32.UnregisterHotKey(self._window, SHORTCUT)
        user32.RegisterHotKey(self._window, SHORTCUT, mods | MOD_NOREPEAT, vk)
        self._shortcut = vk, mods
        self._ledger.shortcut = mods << 8 | vk
        return ""

    def _work_off(self) -> None:
        with suppress(Empty):
            while True:
                done, work = self._todo.get_nowait()
                try:
                    done.set_result(work())
                except Exception as e:
                    traceback.print_exception(e)
                    done.set_exception(e)

    def _message(self, window: int, message: int, w: int, l: int) -> int:
        try:
            if message == WM_APP:
                self._work_off()
            elif message == WM_HOTKEY:
                # Whoever gets the key of a shortcut may bring a window forward, and may pass that on: our bar needs it for its field.
                if self._own.bars:
                    user32.AllowSetForegroundWindow(windows.process_of(self._own.bars[0]))
                self._person.shortcut()
        except Exception:
            traceback.print_exc()
        return user32.DefWindowProcW(window, message, w, l)     # for WM_INPUT as well: Windows tidies up after it in there

    def _desktop_event(self, hook: int, event: int, window: int, object_: int, child: int, thread: int, at: int) -> None:
        try:
            if event == EVENT_SYSTEM_DESKTOPSWITCH:
                self._forget_keys()
            else:
                self._person.turned_to(windows.active())
        except Exception:
            traceback.print_exc()

    def _forget_keys(self) -> None:
        """What is let go while another desktop has the keyboard, or while nobody listens, we never hear of."""
        self._person.held.clear()

    # ---- raw input

    def _read(self) -> None:
        """All that has piled up, many at a time."""
        while True:
            size = UINT(BUFFER)
            n = user32.GetRawInputBuffer(self._buffer, C.byref(size), C.sizeof(RAWINPUTHEADER))
            if n in (0, FAILED):
                return
            at = 0
            for _ in range(n):
                raw = RAWINPUT.from_buffer(self._buffer, at)
                self._take(raw)
                at += raw.header.dwSize + 7 & ~7        # the next one begins at a multiple of 8

    def _one(self, handle: int, stamp: int) -> None:
        """The event of a message that has been taken out of the queue: GetRawInputBuffer does not know it any more."""
        raw, size = RAWINPUT(), UINT(C.sizeof(RAWINPUT))
        if user32.GetRawInputData(handle, RID_INPUT, C.byref(raw), C.byref(size), C.sizeof(RAWINPUTHEADER)) not in (0, FAILED):
            self._person.at = happened(stamp)
            try:
                self._take(raw)
            finally:
                self._person.at = math.inf

    def _take(self, raw: RAWINPUT) -> None:
        if raw.header.dwType == RIM_TYPEMOUSE:
            if raw.mouse.ulExtraInformation & OURS == MARK:
                self._ours(raw.mouse.ulExtraInformation & 0xFFFF)
            else:
                self._mouse(raw.mouse)
        elif raw.header.dwType == RIM_TYPEKEYBOARD:
            self._key(raw.keyboard, not raw.header.hDevice)

    def _ours(self, number: int) -> None:
        """They come back in the order in which they went out."""
        if number < NUMBERS:                    # else it was our ui
            self._ledger.back = number

    def _mouse(self, m: RAWMOUSE) -> None:
        flags = m.usButtonFlags
        if pressed := next((n for bit, n in BUTTONS.items() if flags & bit), 0):
            at = self._person.screen.pointer()
            if pressed == 3 and windows.class_of(window := self._person.screen.client_at(*at)) in TERMINALS:
                self._person.count(window)
            self._person.button(pressed, *at)
        elif flags & (RI_WHEEL | RI_HWHEEL):
            self._person.wheel()
        elif m.ulExtraInformation & 0xFFFFFF00 != PEN_OR_TOUCH and (m.lLastX or m.lLastY):      # a finger that glides counted when it came down
            self._person.moved(self._way(m))

    def _way(self, m: RAWMOUSE) -> float:
        """A mouse tells how far it went, in steps of its own that are about a pixel; a remote desktop tells where the pointer shall be."""
        if not m.usFlags & MOUSE_MOVE_ABSOLUTE:
            return math.hypot(m.lLastX, m.lLastY)
        size = (SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN) if m.usFlags & MOUSE_VIRTUAL_DESKTOP else (SM_CXSCREEN, SM_CYSCREEN)
        before, self._at = self._at, (m.lLastX * user32.GetSystemMetrics(size[0]) // 65536, m.lLastY * user32.GetSystemMetrics(size[1]) // 65536)
        return math.dist(before or self._at, self._at)

    def _key(self, k: RAWKEYBOARD, injected: bool) -> None:
        """injected: from no device. So come the keys of a remote desktop as well, and some touchpads: this alone says nothing about who it was."""
        vk, pressed = sided(k.VKey), not k.Flags & RI_KEY_BREAK
        if k.ExtraInformation & OURS == MARK:
            self._ours(k.ExtraInformation & 0xFFFF)
        elif vk >= VK_NONE:
            pass                                        # the second half of a key that Windows makes two of
        elif injected and self._ledger.is_ours(vk, pressed, kernel32.GetTickCount()):
            self._ledger.back = self._ledger.number
        elif pressed and self._shortcut == (vk, mod_bits(self._person.held)):
            pass                                        # WM_HOTKEY tells it
        else:
            self._person.key(vk, pressed, "escape" if vk == VK_ESCAPE else "super" if vk in (VK_LWIN, VK_RWIN) else "modifier" if vk in MOD_BITS else "")
