"""Only for a try on a machine where driver/win is not there yet: answers like the driver and does nothing but what the ui needs."""
import ctypes, sys
from khubin.wire import Conn
def main():
    conn, frame = Conn(), 0
    u = ctypes.windll.user32; u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    size = [u.GetSystemMetrics(0), u.GetSystemMetrics(1)]
    from PIL import ImageGrab
    import io
    from khubin.driver.keys import parse
    for m, _ in conn.messages():
        n, p = m.get("m"), m.get("p") or {}
        if "e" in m: continue
        if n == "hello": conn.answer(m["id"], {"screen": size, "scale": 1, "wm": "stand-in", "a11y": False, "layouts": ["us"]})
        elif n == "where": conn.answer(m["id"], {"id": 0, "x": 0, "y": 0, "w": size[0], "h": size[1], "scale": 1})
        elif n == "hotkey":
            k = p["open"].split("+"); mods = sum({"alt": 1, "ctrl": 2, "shift": 4, "super": 8}[x] for x in k[:-1])
            if u.RegisterHotKey(None, 1, mods, ord(k[-1].upper())): u.UnregisterHotKey(None, 1); conn.answer(m["id"], {}); print("shortcut", p["open"], file=sys.stderr, flush=True)
            else: conn.fail(m["id"], "taken")
        elif n == "look":
            frame += 1; b = io.BytesIO(); ImageGrab.grab().convert("RGB").save(b, "JPEG")
            conn.answer(m["id"], {"frame": frame, "size": size, "k": 1, "pointer": [1, 1], "active": None, "windows": [], "elements": [], "where": {"id": 0, "x": 0, "y": 0, "w": size[0], "h": size[1], "scale": 1}}, b.getvalue())
        elif n == "allowed": conn.answer(m["id"], {"screen": True, "control": True})
        else: conn.answer(m["id"], {})
    return 0
if __name__ == "__main__": raise SystemExit(main())
