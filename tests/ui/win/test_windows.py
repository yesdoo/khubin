"""What our windows on Windows decide by themselves, without a Windows."""
import ctypes as C
from types import SimpleNamespace

import pytest

from khubin.host.win_api import Api
from khubin.ui.bar import rounded
from khubin.ui.system import Rect
from khubin.ui.win import keys, window
from khubin.ui.win import win32 as w
from khubin.ui.win.com import RECT
from khubin.ui.win.view import HEADERS, HOST


def test_every_function_that_is_called_is_in_the_table():
    import re
    from pathlib import Path
    names = set(w.api._lines)
    for f in Path(w.__file__).parent.glob("*.py"):
        for name in re.findall(r"\bw\.([A-Z]\w+)\b", f.read_text("utf-8")):
            assert name in names or name in vars(w), f"{f.name}: {name}"


def test_a_line_of_the_table_becomes_a_declaration(monkeypatch):
    class Dll:
        def __init__(self, name, use_last_error):
            self.name = name
            self.GetThing = type("F", (), {})()
    monkeypatch.setattr(C, "WinDLL", Dll, raising=False)
    api = Api("user32 GetThing b hs\nuser32 Other - i")
    assert (api.GetThing.restype, api.GetThing.argtypes) == (C.c_int32, [C.c_void_p, C.c_wchar_p])
    with pytest.raises(AttributeError, match="not in our table"):
        api.GetThin


@pytest.mark.parametrize("kind,size", [(w.INPUT, 40), (w.NOTIFYICONDATAW, 976), (w.WNDCLASSEXW, 80), (w.MSG, 48), (w.MONITORINFO, 40), (w.BITMAPINFOHEADER, 40), (w.RGNDATAHEADER, 32),
                                       (w.KBDLLHOOKSTRUCT, 24), (w.TRACKMOUSEEVENT, 24)])
def test_the_structures_have_the_size_that_windows_asks_for(kind, size):
    assert C.sizeof(kind) == size


def test_the_keys_have_the_names_of_the_settings():
    assert [keys.key_name(c) for c in (0x4A, 0x31, 0x74, 0x20, 0x1B, 0xC0, 0xDC, 0xB3)] == ["j", "1", "f5", "space", "escape", "`", "\\", ""]
    assert keys.HELD[0x5B] == keys.HELD[0x5C] == "super"


def test_what_is_taken_is_asked_of_windows(monkeypatch):
    asked = []

    def register(_window, _id, mods, code):
        asked.append((mods, code))
        return (mods, code) != (w.MOD_WIN | w.MOD_SHIFT, ord("J"))
    monkeypatch.setitem(vars(w), "RegisterHotKey", register)
    monkeypatch.setitem(vars(w), "UnregisterHotKey", lambda *_: 1)
    taken = keys.Keys.taken(None)
    assert "super+shift+j" in taken and taken - {"super+shift+j"} == keys.ALWAYS
    assert (w.MOD_CONTROL | w.MOD_ALT, ord("J")) in asked


def test_a_window_is_cut_from_top_to_bottom(monkeypatch):
    """ExtCreateRegion wants its rectangles in that order, and gives nothing at all when they are in another one."""
    given = []
    monkeypatch.setitem(vars(w), "ExtCreateRegion", lambda _x, size, data: given.append((size, data)) or 1)
    window.region(rounded(5, 7, 100, 44, 22))
    size, data = given[0]
    head = w.RGNDATAHEADER.from_buffer_copy(data)
    rects = [RECT.from_buffer_copy(data, 32 + 16 * i) for i in range(head.nCount)]
    assert size == len(data) == 32 + 16 * head.nCount and (head.rcBound.left, head.rcBound.top, head.rcBound.right, head.rcBound.bottom) == (5, 7, 105, 51)
    assert [r.top for r in rects] == sorted(r.top for r in rects) and all(a.bottom == b.top for a, b in zip(rects, rects[1:]))
    assert window.paint("#12151C") == 0x1C1512 and Rect(1, 2, 3, 4).w == 3


@pytest.mark.parametrize("front,given", [(7, [0]), (8, [])])
def test_a_page_that_comes_after_its_window_gets_the_keyboard(monkeypatch, front, given):
    """The field for the key looked ready to be written into, and the letters went nowhere."""
    from khubin.ui.win import view
    focused, heard = [], []
    monkeypatch.setattr(view.View, "runtime", SimpleNamespace(soon=lambda f: f()), raising=False)
    monkeypatch.setattr(view.w, "GetForegroundWindow", lambda: front, raising=False)
    page = view.View("welcome", heard.append, heard.append)
    page._window = 7
    page.focus()                                                # Windows gives the keyboard to our window: there is no page yet
    page._controller = SimpleNamespace(MoveFocus=focused.append)
    message = SimpleNamespace(get_Source=lambda: page._address, TryGetWebMessageAsString=lambda: "ready")
    page._on_message(message)
    page._on_message(message)
    view.View.all.discard(page)
    assert focused == given and heard == ["ready", "ready"]


def test_the_pages_have_no_origin_and_nothing_from_elsewhere():
    assert f"script-src {HOST};" in HEADERS and "default-src 'none'" in HEADERS and "sandbox allow-scripts\r\n" in HEADERS
