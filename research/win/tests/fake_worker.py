"""The worker process as on Windows, but with a program that does not exist: started by end_to_end.py."""
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), sys.argv[1]]
from fake_windows import Automation, Control                # noqa: E402
import uia_tree                                             # noqa: E402
import uia_worker                                           # noqa: E402
import windows_win                                          # noqa: E402
from uia import T                                           # noqa: E402
from tandem.wire import Conn                                # noqa: E402

W = 0x100
rows = [Control(T.LIST_ITEM, f"ใบเสนอราคา {i}", (0, 100 + 20 * i, 400, 20), SELECTED=i == 2) for i in range(30)]
field = Control(T.EDIT, "ค้นหา", (10, 10, 200, 30), VALUE="", READ_ONLY=False, focus=True)
stuck = Control(T.PANE, "", (900, 0, 100, 100), slow=30)    # touches nobody until a point in it is asked for
root = Control(T.WINDOW, "Sales", (0, 0, 1000, 800), [field, Control(T.LIST, "", (0, 100, 400, 600), rows), Control(T.BUTTON, "ส่ง", (500, 10, 80, 30))])
a = Automation(root, field)
a.does["ElementFromPointBuildCache"] = lambda p, r: __import__("time").sleep(30) if p.x > 900 else root.at(p.x, p.y)
user32 = types.SimpleNamespace(GetForegroundWindow=lambda: W, GetDpiForWindow=lambda h: 192, EnumChildWindows=lambda *a: 1, WindowFromPoint=lambda p: W,
                               SendMessageTimeoutW=lambda *a: 0, SetProcessDpiAwarenessContext=lambda c: 1)
uia_worker.user32 = uia_tree.user32 = windows_win.user32 = user32
for name, f in {"class_of": lambda h: "Notepad", "visible_rect": lambda h: (0, 0, 1000, 800), "popups": lambda h, skip=(): [], "above": lambda h, skip=(): [],
                "hangs": lambda h: False, "top_at": lambda x, y, skip=(): W, "active": lambda: W, "is_program": lambda h: True, "clients": lambda: [W],
                "describe": lambda h: windows_win.Window(W, "Sales", "Notepad", "Notepad", "", 1, "", (0, 0, 1000, 800))}.items():
    setattr(windows_win, name, f)
sys.exit(uia_worker.main(Conn()))
