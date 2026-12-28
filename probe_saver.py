"""Only for this trial: what does the driver say while a screen saver runs, with and without a password behind it?"""
import ctypes as C, subprocess, time, winreg
from ctypes import wintypes
from khubin.driver.win import reach, windows
from khubin.driver.win.api import DWORD, PTR, WTSINFOEX_HEAD, WTS_CURRENT_SESSION, WTSSessionInfoEx, wtsapi32
u = C.WinDLL("user32", use_last_error=True)
u.OpenInputDesktop.restype = C.c_void_p; u.GetUserObjectInformationW.argtypes = [C.c_void_p, C.c_int, C.c_void_p, wintypes.DWORD, C.c_void_p]; u.CloseDesktop.argtypes = [C.c_void_p]
def desktop():
    d = u.OpenInputDesktop(0, False, 1)
    if not d: return f"error {C.get_last_error()}"
    name = C.create_unicode_buffer(99); u.GetUserObjectInformationW(d, 2, name, 198, None); u.CloseDesktop(d); return name.value
def flag():
    info, size = PTR(), DWORD()
    if not wtsapi32.WTSQuerySessionInformationW(None, WTS_CURRENT_SESSION, WTSSessionInfoEx, C.byref(info), C.byref(size)): return None
    h = WTSINFOEX_HEAD.from_address(info.value); out = h.SessionState, h.SessionFlags; wtsapi32.WTSFreeMemory(info); return out
def runs():
    b = C.c_int(); u.SystemParametersInfoW(0x72, 0, C.byref(b), 0); return bool(b.value)          # SPI_GETSCREENSAVERRUNNING
def watch(seconds):
    t, last = time.monotonic(), None
    while time.monotonic() - t < seconds:
        now = {"by": reach.locked(), "flag": flag(), "desktop": desktop(), "saver": runs(), "front": windows.class_of(windows.front())}
        if now != last: print(f"  {time.monotonic() - t:6.2f}", now, flush=True)
        last = now; time.sleep(0.1)
def saver(secure):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as k:
        for name, value in (("SCRNSAVE.EXE", r"C:\Windows\System32\scrnsave.scr"), ("ScreenSaveActive", "1"), ("ScreenSaverIsSecure", "1" if secure else "0"), ("ScreenSaveTimeOut", "600")):
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
    u.SystemParametersInfoW(0x11, 1, None, 3)                                                    # SPI_SETSCREENSAVEACTIVE
    u.SystemParametersInfoW(0x77, int(secure), None, 3)                                          # SPI_SETSCREENSAVESECURE
    print("start", "with a password" if secure else "without one", u.PostMessageW(u.GetForegroundWindow() or 0xFFFF, 0x112, 0xF140, 0), flush=True)
def key():
    for up in (0, 2): u.keybd_event(0x10, 0, up, 0)
print("at first"); watch(1)
saver(False); watch(6); key(); print("a key"); watch(3); u.mouse_event(1, 90, 90, 0, 0); print("the mouse"); watch(3)
saver(True); watch(20); key(); print("a key"); watch(4)
