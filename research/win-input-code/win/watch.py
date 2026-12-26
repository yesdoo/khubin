"""Notices the person on Windows: their mouse and keys among our own, Esc twice, the shortcut, their clicks; and what happens to
the desktop: a UAC prompt, the lock screen, another screen size.

It reads raw input. Windows puts that into our queue whatever window is in front and goes on without us, so nobody's mouse
becomes slower, and nothing breaks when Python is busy for a moment. A low level hook would be asked before every single
event: the person's mouse waits for the answer, Windows drops the hook without a word when it takes too long, and while one
is there, what we send no longer goes out in one piece.

What raw input does not show, to anybody without special rights: what goes to a window with higher rights (there we can do
nothing either), what happens on the secure desktop, and characters that another program sends without a key
(KEYEVENTF_UNICODE; a remote desktop does that for text from a phone). For the last there is `clock`, see _unexplained.
"""
from __future__ import annotations

import ctypes as C
import math
import threading
import time
import traceback
from collections import deque
from concurrent.futures import Future
from queue import SimpleQueue
from typing import Any, Callable

from tandem.driver import keys
from tandem.driver.stop import Stop

from .api import (ERROR_HOTKEY_ALREADY_REGISTERED, EVENT_SYSTEM_DESKTOPSWITCH, EVENT_SYSTEM_FOREGROUND, MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, MOD_WIN,
                  MOUSE_MOVE_ABSOLUTE, MOUSE_VIRTUAL_DESKTOP, MSG, MWMO_INPUTAVAILABLE, NOTIFY_FOR_THIS_SESSION, PM_REMOVE, QS_ALLINPUT, RAWINPUT, RAWINPUTDEVICE,
                  RAWINPUTHEADER, RAWKEYBOARD, RAWMOUSE, RI_4_DOWN, RI_5_DOWN, RI_HWHEEL, RI_KEY_BREAK, RI_LEFT_DOWN, RI_MIDDLE_DOWN, RI_RIGHT_DOWN, RI_WHEEL,
                  RIDEV_INPUTSINK, RIDEV_REMOVE, RIM_TYPEKEYBOARD, RIM_TYPEMOUSE, SM_CXSCREEN, SM_CXVIRTUALSCREEN, SM_CYSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN,
                  SM_YVIRTUALSCREEN, UINT, USAGE_KEYBOARD, USAGE_MOUSE, USAGE_PAGE_GENERIC, WINEVENT_OUTOFCONTEXT, WINEVENTPROC, WM_APP, WM_DISPLAYCHANGE, WM_HOTKEY,
                  WM_INPUT, WM_WTSSESSION_CHANGE, WNDCLASSEXW, WNDPROC, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_POPUP, class_of, cursor, error, front, kernel32,
                  last_input, root, root_at, user32, wtsapi32)
from .send import MARK, Sender
from .strokes import MOD_BITS, mod_bits, sided, stroke

NUDGE = 6                       # css px within NUDGE_TIME that do not count as taking the mouse
NUDGE_TIME = 0.4
TWICE = 1.0                     # seconds for Esc Esc
SILENT = 100                    # ms after our own last event; what comes later was somebody else
BUFFER = 8192                   # bytes: some 170 events in one go
PEN_OR_TOUCH = 0xFF515700       # what Windows writes on the mouse events it makes out of a pen or a finger; the last byte varies
BUTTONS = {RI_LEFT_DOWN: 1, RI_MIDDLE_DOWN: 2, RI_RIGHT_DOWN: 3, RI_4_DOWN: 8, RI_5_DOWN: 9}        # the numbers that X11 has for them
VK_ESCAPE, VK_LWIN, VK_RWIN, VK_NONE = 0x1B, 0x5B, 0x5C, 0xFF
HOLDS = {"Shift_L": MOD_SHIFT, "Shift_R": MOD_SHIFT, "Control_L": MOD_CONTROL, "Control_R": MOD_CONTROL, "Alt_L": MOD_ALT, "Super_L": MOD_WIN}
HOTKEY = 1                      # our number for the shortcut
OURS = 0xFFFF0000               # the part of the mark that says that it is ours
# Here a click with the right or the middle button pastes. What the old console, Windows Terminal, PuTTY and Git Bash call their windows.
TERMINALS = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PuTTY", "mintty"}


class Watcher(threading.Thread):
    def __init__(self, sender: Sender, stop: Stop, own: Any, scale: float, tell: Callable[..., None], changed: Callable[[str], None], clock: bool = False):
        """own: `windows`, the handles of our own ones. changed: called with "desktop", "session" or "display" when something about
        them may be different now. clock: also mind input that only the clock of Windows shows."""
        super().__init__(name="watch", daemon=True)
        self._sender, self._halt, self._own, self.scale, self._tell, self._changed, self._clock = sender, stop, own, scale, tell, changed, clock      # _stop is taken: by Thread
        self.armed = False
        self.moved_at = 0.0             # when the person last moved the mouse
        self._moves = True              # whether moving the mouse counts, or only clicks and keys
        self._clicks = False
        self._after = False             # after a takeover: say from time to time that the hand is still there
        self._told = 0.0
        self._terminal = False          # one is in front, or was before the person went to our bar
        self._way: deque[tuple[float, float]] = deque()             # when, how far
        self._far = 0.0                 # all of it together: a good mouse reports 8000 times a second, too often for adding it up anew
        self._at: tuple[int, int] | None = None                     # where a remote desktop has put the pointer last
        self._escaped = 0.0
        self._held: set[int] = set()
        self._alone = 0                 # the Win key, as long as nothing else has been pressed since
        self.modifier_at = -math.inf    # when the person last pressed Ctrl, Win or the like
        self.hotkey: tuple[int, int] | None = None                  # virtual key, MOD_ bits
        self._known_tick = 0            # the last input that we have had a sign of, or have sent
        self.typed: dict[int, int] = {}                             # window -> how many keys the person has pressed there
        self.window = 0                 # ours, never shown
        self.failure = ""               # why we cannot see the person, if so. Then nothing may be done with their mouse
        self.ready = threading.Event()
        self._session = self._leave = False
        self._todo: SimpleQueue[tuple[Future, Callable[[], Any]]] = SimpleQueue()
        self._buffer = (C.c_uint64 * (BUFFER // 8 + 8))()           # the end is spare: the last event may be shorter than a RAWINPUT

    # ---- what the driver asks of us, from other threads

    def arm(self, on: bool, moves: bool = True) -> Future:
        """It counts once the Future is done, within a millisecond. Wait for that before the first step of the AI; when it does not
        come within a second, nobody watches, and nothing may be done."""
        return self._inside(lambda: self._arm(on, moves))

    @property
    def clicks(self) -> bool:
        return self._clicks

    @clicks.setter
    def clicks(self, on: bool) -> None:
        self._clicks = on
        self._inside(self._listen)

    def set_hotkey(self, text: str) -> str:
        """Returns "" or what is wrong: bad, taken."""
        try:
            combo, = keys.parse(text)
        except ValueError:
            return "bad"
        s, mods = stroke(combo.key, 0), 0
        for m in combo.mods:
            mods |= HOLDS.get(m, 0)
        if s is None or not mods or self.failure:
            return "bad"
        return self._inside(lambda: self._register(s.vk, mods)).result(3)

    def end(self) -> None:
        self._leave = True
        self._inside(lambda: None)

    def _inside(self, work: Callable[[], Any]) -> Future:
        """Windows lets only the thread of a window do some things with it."""
        done: Future = Future()
        self._todo.put((done, work))
        if self.window:
            user32.PostMessageW(self.window, WM_APP, 0, 0)
        return done

    # ---- the thread

    def run(self) -> None:
        try:
            self._open()
        except OSError as e:
            self.failure = str(e)
            return
        finally:
            self.ready.set()
        msg = MSG()
        while not self._leave:
            try:
                while not self._todo.empty():
                    self._do(*self._todo.get())
                if not self._session:                   # right after somebody has signed in, the service for it may not be there yet
                    self._session = bool(wtsapi32.WTSRegisterSessionNotification(self.window, NOTIFY_FOR_THIS_SESSION))
                user32.MsgWaitForMultipleObjectsEx(0, None, 50 if self._clock and self.armed else 1000, QS_ALLINPUT, MWMO_INPUTAVAILABLE)
                self._read()
                # WM_INPUT must stay in the queue: a message that is taken out is lost for GetRawInputBuffer
                while (user32.PeekMessageW(C.byref(msg), None, 0, WM_INPUT - 1, PM_REMOVE)
                       or user32.PeekMessageW(C.byref(msg), None, WM_INPUT + 1, 0xFFFF, PM_REMOVE)):
                    user32.DispatchMessageW(C.byref(msg))
                if self._clock and self.armed:
                    self._unexplained()
            except Exception:                           # without this thread nobody can take over or press Esc: it must go on
                traceback.print_exc()
        self._close()

    def _open(self) -> None:
        """Our window is an ordinary one that is never shown. One of the kind "for messages only" would not hear of a new screen
        size."""
        self._proc = WNDPROC(self._message)             # Windows calls these for as long as we live: they must not be collected
        self._event_proc = WINEVENTPROC(self._desktop_event)
        instance = kernel32.GetModuleHandleW(None)
        name = f"TandemWatch{kernel32.GetCurrentThreadId()}"
        kind = WNDCLASSEXW(C.sizeof(WNDCLASSEXW), 0, self._proc, 0, 0, instance, None, None, None, None, name, None)
        if not user32.RegisterClassExW(C.byref(kind)):
            raise OSError(f"no window class (error {error()})")
        self.window = user32.CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, name, None, WS_POPUP, 0, 0, 0, 0, None, None, instance, None) or 0
        if not self.window:
            raise OSError(f"no window (error {error()})")
        self._listening: set[int] = set()
        self._listen()
        if USAGE_KEYBOARD not in self._listening:
            raise OSError(f"Windows does not tell us about the keyboard (error {error()})")
        self._events = [user32.SetWinEventHook(e, e, None, self._event_proc, 0, 0, WINEVENT_OUTOFCONTEXT) for e in (EVENT_SYSTEM_DESKTOPSWITCH, EVENT_SYSTEM_FOREGROUND)]
        self._in_front(front())

    def _close(self) -> None:
        for h in self._events:
            user32.UnhookWinEvent(h)
        wtsapi32.WTSUnRegisterSessionNotification(self.window)
        user32.DestroyWindow(self.window)               # its shortcut and its raw input go with it

    def _listen(self) -> None:
        """The keyboard always; the mouse only while somebody wants to know: a good one reports up to 8000 times a second."""
        for usage, on in ((USAGE_KEYBOARD, True), (USAGE_MOUSE, self.armed or self._after or self._clicks or self._terminal)):
            if on == (usage in self._listening):
                continue
            wish = RAWINPUTDEVICE(USAGE_PAGE_GENERIC, usage, *((RIDEV_INPUTSINK, self.window) if on else (RIDEV_REMOVE, None)))
            if user32.RegisterRawInputDevices(C.byref(wish), 1, C.sizeof(wish)):
                (self._listening.add if on else self._listening.discard)(usage)

    def _register(self, vk: int, mods: int) -> str:
        if (vk, mods) == self.hotkey:
            return ""
        if not user32.RegisterHotKey(self.window, HOTKEY + 1, mods | MOD_NOREPEAT, vk):
            return "taken" if error() == ERROR_HOTKEY_ALREADY_REGISTERED else "bad"
        user32.UnregisterHotKey(self.window, HOTKEY + 1)        # it was free: now for good, in place of the old one
        user32.UnregisterHotKey(self.window, HOTKEY)
        user32.RegisterHotKey(self.window, HOTKEY, mods | MOD_NOREPEAT, vk)
        self.hotkey = vk, mods
        return ""

    @staticmethod
    def _do(done: Future, work: Callable[[], Any]) -> None:
        try:
            done.set_result(work())
        except Exception as e:
            done.set_exception(e)

    def _message(self, window: int, message: int, w: int, l: int) -> int:
        try:
            if message == WM_HOTKEY:
                self._tell("hotkey", name="open")
            elif message == WM_WTSSESSION_CHANGE:
                self._forget_keys()
                self._changed("session")
            elif message == WM_DISPLAYCHANGE:
                self._changed("display")
        except Exception:
            traceback.print_exc()
        return user32.DefWindowProcW(window, message, w, l)

    def _desktop_event(self, hook: int, event: int, window: int, object_: int, child: int, thread: int, at: int) -> None:
        try:
            if event == EVENT_SYSTEM_DESKTOPSWITCH:
                self._forget_keys()
                self._changed("desktop")
            else:
                self._in_front(root(window))
                self._changed("front")
        except Exception:
            traceback.print_exc()

    def _in_front(self, window: int) -> None:
        if window and window not in self._own.windows:
            self._own.last_front = window
            self._terminal = class_of(window) in TERMINALS
            self._listen()

    def _forget_keys(self) -> None:
        """What is let go while another desktop has the keyboard, we never hear of."""
        self._held.clear()
        self._alone = 0

    def _arm(self, on: bool, moves: bool) -> None:
        if on and self._halt.ended_by_person:
            return                      # it has crossed their takeover on the way; the core will hear of that in a moment
        self._moves, self._far = moves, 0.0
        self._way.clear()
        if on:
            self._after, self._known_tick = False, last_input()
        self.armed = on
        self._listen()

    # ---- raw input

    def _read(self) -> None:
        while True:
            size = UINT(BUFFER)
            n = user32.GetRawInputBuffer(self._buffer, C.byref(size), C.sizeof(RAWINPUTHEADER))
            if n in (0, 0xFFFFFFFF):
                return
            at = 0
            for _ in range(n):
                raw = RAWINPUT.from_buffer(self._buffer, at)
                injected = not raw.header.hDevice       # a touchpad has no device either: this alone says nothing about who it was
                if raw.header.dwType == RIM_TYPEMOUSE:
                    self._mouse(raw.mouse, injected)
                elif raw.header.dwType == RIM_TYPEKEYBOARD:
                    self._key(raw.keyboard, injected)
                at += raw.header.dwSize + 7 & ~7        # the next one begins at a multiple of 8

    def _mouse(self, m: RAWMOUSE, injected: bool) -> None:
        if injected and m.ulExtraInformation & OURS == MARK:
            self._sender.came_back(m.ulExtraInformation)
            return
        self._known_tick = last_input()
        flags = m.usButtonFlags
        if pressed := next((n for bit, n in BUTTONS.items() if flags & bit), 0):
            self._alone = 0
            at = cursor()
            window = root_at(*at) if at else 0
            if at and self._clicks and window not in self._own.windows:
                self._tell("person_click", x=at[0], y=at[1], button=pressed)
            if pressed in (2, 3) and class_of(window) in TERMINALS:
                self._has_typed(window)
            self._person("button")
        elif flags & (RI_WHEEL | RI_HWHEEL):
            self._person("scroll")
        elif m.ulExtraInformation & 0xFFFFFF00 == PEN_OR_TOUCH:
            pass                                        # a finger that glides; it counted when it came down
        elif m.lLastX or m.lLastY:
            self._moved(m)

    def _moved(self, m: RAWMOUSE) -> None:
        """A hand on the mouse, unless it is a tremor. A mouse tells how far it went, in steps of its own that are about a pixel; a
        remote desktop tells where the pointer shall be."""
        if m.usFlags & MOUSE_MOVE_ABSOLUTE:
            whole = m.usFlags & MOUSE_VIRTUAL_DESKTOP
            size = [user32.GetSystemMetrics(i) for i in ((SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN) if whole else (SM_CXSCREEN, SM_CYSCREEN))]
            corner = [user32.GetSystemMetrics(i) for i in (SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN)] if whole else [0, 0]
            at = corner[0] + m.lLastX * size[0] // 65536, corner[1] + m.lLastY * size[1] // 65536
            before, self._at = self._at or at, at
            step = math.hypot(at[0] - before[0], at[1] - before[1])
        else:
            step = math.hypot(m.lLastX, m.lLastY)
        self.moved_at = now = time.monotonic()
        self._way.append((now, step))
        self._far += step
        while self._way[0][0] < now - NUDGE_TIME:
            self._far -= self._way.popleft()[1]
        if self._far >= NUDGE * self.scale:
            self._person("move")

    def _key(self, k: RAWKEYBOARD, injected: bool) -> None:
        vk, pressed = sided(k.VKey), not k.Flags & RI_KEY_BREAK
        if injected and k.ExtraInformation & OURS == MARK:
            self._sender.came_back(k.ExtraInformation)
            return
        if vk >= VK_NONE:
            return
        if injected and self._sender.echo.is_ours(vk, pressed):
            self._sender.came_back()
            return
        self._known_tick = last_input()
        if not pressed:
            self._held.discard(vk)
            if vk == self._alone:                       # Windows opens the Start menu now, which would get whatever we type
                self._alone = 0
                self._person("key")
            return
        repeated = vk in self._held
        self._held.add(vk)
        if len(self._held) > 12:
            self._held = {vk}                           # releases got lost, for instance over a remote desktop
        self._alone = vk if vk in (VK_LWIN, VK_RWIN) else 0
        if self.hotkey == (vk, mod_bits(self._held)):
            return                                      # WM_HOTKEY tells it
        now = time.monotonic()
        if vk == VK_ESCAPE:
            if repeated:                                # it is still held: that neither counts as the second nor spoils the first
                return
            if now - self._escaped <= TWICE:
                self._escaped = 0.0
                self._halt.person()
                self._tell("esc2")
                return
            self._escaped = now
        elif vk in MOD_BITS:
            self.modifier_at = self.modifier_at if repeated else now
            return                                      # it does nothing yet: the beginning of a shortcut, perhaps of ours
        else:
            self._escaped = 0.0
            self._has_typed(front())
        self._person("key")

    def _has_typed(self, window: int) -> None:
        """What stands on the command line of a terminal may be theirs, even if they wrote it before they asked for anything."""
        if window not in self._own.windows:
            self.typed[window] = self.typed.pop(window, 0) + 1
            if len(self.typed) > 100:
                self.typed.pop(next(iter(self.typed)), None)        # the one that was used least lately

    def _unexplained(self) -> None:
        """Windows says that there was input after our last event, and nobody has shown it to us: characters from a remote desktop,
        or something that went to a window out of our reach."""
        tick = last_input()
        if tick == self._known_tick:
            return
        since = (tick - self._sender.at) & 0xFFFFFFFF
        if SILENT < since < 0x80000000:                 # the clock runs over every 49.7 days
            self._known_tick = tick
            self._person("key")

    # ---- the person

    def _person(self, kind: str) -> None:
        if not self.armed and not self._after or self.armed and kind == "move" and not self._moves:
            return
        if self._in_our_bar(kind):
            return
        now = time.monotonic()
        if self.armed:
            self._halt.person()                         # first of all: the hands of the AI stop here
            self.armed, self._after, self._told = False, True, now
            self._tell("takeover", kind=kind)
        elif now - self._told >= 0.2 or kind != "move":
            self._told = now
            self._tell("person", kind=kind)

    def _in_our_bar(self, kind: str) -> bool:
        if not self._own.windows:
            return False
        if kind == "key":
            return front() in self._own.windows
        at = cursor()
        return at is not None and root_at(*at) in self._own.windows
