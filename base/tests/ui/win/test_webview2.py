"""How we speak with WebView2: against objects that this test makes, on every system, and our tables of functions against Microsoft's header,
where tools/fetch_webview2.py has fetched it."""
import ctypes as C
import re
import uuid
from pathlib import Path

import pytest

from khubin.host.win_api import FUNCTION
from khubin.ui.win import com, webview2
from khubin.ui.win.com import COLOR, RECT, Com, ComError, Handler, wide

HEADER = Path(__file__).parents[3] / "build/WebView2.h"


# ---------------------------------------------------------------- the header


def tables() -> dict[str, tuple[str, list[tuple[str, str, str]]]]:
    """{interface: (id, [(function, what it takes, what it gives)])}, in the order of the table and in the letters of com.KINDS."""
    text = HEADER.read_text("utf-8-sig", "replace")
    ids = {name: iid.lower() for iid, name in re.findall(r'MIDL_INTERFACE\("([0-9A-Fa-f-]+)"\)\s+(\w+) : public', text)}
    out = {}
    for name, body in re.findall(r"typedef struct (\w+)Vtbl\s(.*?)END_INTERFACE", text, re.S):
        functions = []
        for f, given in re.findall(r"STDMETHODCALLTYPE \*(\w+) \)\((.*?)\);", body, re.S):
            takes, gives = "", ""
            for arg in given.split(",")[1:]:
                kind, stars = re.sub(r"/\*.*?\*/|\bconst\b", "", arg).strip().rsplit(None, 1)[0], arg.count("*") - 2 * len(re.findall(r"/\*", arg))
                letter = letter_for(kind, stars - ("[out]" in arg or "[retval]" in arg))
                if "[out]" in arg or "[retval]" in arg:
                    gives = letter
                else:
                    takes += letter
            functions.append((f, takes, gives))
        out[name] = (ids.get(name, ""), functions)
    return out


def letter_for(kind: str, stars: int) -> str:
    if stars > 0 or kind == "HWND":
        return "p"
    return {"BOOL": "b", "UINT32": "u", "double": "d", "LPCWSTR": "s", "LPWSTR": "s", "RECT": "R", "COREWEBVIEW2_COLOR": "C", "EventRegistrationToken": "q"}.get(kind, "i")


@pytest.mark.skipif(not HEADER.exists(), reason="python tools/fetch_webview2.py")
def test_our_tables_are_those_of_microsoft():
    theirs = tables()
    for name, (iid, methods) in com.INTERFACES.items():
        their_id, functions = theirs[name]
        assert uuid.UUID(bytes_le=iid) == uuid.UUID(their_id), name
        for function, m in methods.items():
            assert functions[m.place] == (function, m.takes, m.gives), f"{name}, place {m.place}"
    for name, (iid, shape, args) in webview2.HANDLERS.items():
        its = next(n for n, (i, _f) in theirs.items() if i == iid)
        assert name.removesuffix("Completed") in its, name
        invoke = theirs[its][1][3]
        assert invoke[0] == "Invoke" and invoke[1] == shape, its
        assert not args or args in HEADER.read_text("utf-8-sig", "replace"), args
    for name, iid in webview2.OPTIONS.items():
        assert theirs[name][0] == iid


# ---------------------------------------------------------------- speaking


class Stranger:
    """An object with one function behind the usual three, that writes down what it was given."""
    kept: list = []                     # nobody else holds it: whoever has only the pointer calls into what somebody else has written there since

    def __init__(self, function):
        self.counts = []
        unknown = [com._QUERY(lambda *_: com.E_NOINTERFACE), com._COUNT(lambda _: self.counts.append(1) or 2), com._COUNT(lambda _: self.counts.append(-1) or 1)]
        self._functions = [*unknown, function]
        self._table = (C.c_void_p * 4)(*(C.cast(f, C.c_void_p).value for f in self._functions))
        self._object = C.c_void_p(C.addressof(self._table))
        self.pointer = C.addressof(self._object)
        self.kept.append(self)


@pytest.fixture
def known(monkeypatch):
    def add(line: str) -> None:
        monkeypatch.setitem(com.INTERFACES, "X", com.read_table(f"X 76eceacb-0462-4d94-ac83-423a6793775e\n  3 f {line}")["X"])
    return add


def test_texts_and_structures_go_over_as_they_are(known):
    got = []

    @FUNCTION(C.c_int32, C.c_void_p, C.c_void_p, RECT, COLOR, C.c_double, C.c_int32)
    def f(_this, text, r, c, d, yes):
        got.append((com.read_wide(text), (r.left, r.top, r.right, r.bottom), (c.A, c.R, c.G, c.B), d, yes))
        return 0
    known("sRCdb")
    Com(Stranger(f).pointer, "X").f("ไทย 😀", RECT(1, -2, 3, 4), COLOR(255, 1, 2, 3), 1.25, True)
    assert got == [("ไทย 😀", (1, -2, 3, 4), (255, 1, 2, 3), 1.25, 1)]


def test_a_text_that_comes_back_is_freed_and_an_error_is_an_error(known, monkeypatch):
    kept, freed = wide("คัดลอก"), []
    monkeypatch.setattr(com, "free", freed.append)

    @FUNCTION(C.c_int32, C.c_void_p, C.c_void_p)
    def f(_this, out):
        if len(freed) == 1:
            return -2147467259
        C.c_void_p.from_address(out).value = C.addressof(kept)
        return 0
    known(">s")
    it = Com(Stranger(f).pointer, "X")
    assert it.f() == "คัดลอก" and freed == [C.addressof(kept)]
    with pytest.raises(ComError, match="X.f failed with 0x80004005"):
        it.f()
    with pytest.raises(TypeError):
        it.f(1)
    with pytest.raises(AttributeError, match="no g in our table"):
        it.g()
    assert it.as_("X") is None, "an older runtime does not have every interface"


def test_what_we_hand_over_is_asked_for_its_name_and_survives_a_mistake_of_ours(capsys):
    seen = []

    def act(first, second):
        seen.append((first, second))
        raise ValueError("on purpose")
    h = Handler("4e8a3389-c9d8-4bd2-b6b5-124fee6cc14d", "ip", act)
    table = C.cast(h.pointer, C.POINTER(C.POINTER(C.c_void_p)))[0]
    for iid, answer in ((h_id("4e8a3389-c9d8-4bd2-b6b5-124fee6cc14d"), 0), (com.IUNKNOWN, 0), (h_id("57213f19-00e6-49fa-8e07-898ea01ecbd2"), com.E_NOINTERFACE)):
        out, asked = C.c_void_p(1), C.create_string_buffer(iid, 16)
        assert com._QUERY(table[0])(h.pointer, C.addressof(asked), C.byref(out)) == answer and (out.value == h.pointer) is (answer == 0)
    invoke = FUNCTION(C.c_int32, C.c_void_p, C.c_int32, C.c_void_p)(table[3])
    assert invoke(h.pointer, -5, 77) == 0 and seen == [(-5, 77)] and "on purpose" in capsys.readouterr().err


def h_id(text: str) -> bytes:
    return uuid.UUID(text).bytes_le


def test_the_browser_is_told_to_keep_its_crash_reports():
    o = webview2.Options()
    third = C.c_void_p()
    asked = C.create_string_buffer(h_id(webview2.OPTIONS["ICoreWebView2EnvironmentOptions3"]), 16)
    table = C.cast(o.pointers[0], C.POINTER(C.POINTER(C.c_void_p)))[0]
    assert com._QUERY(table[0])(o.pointers[0], C.addressof(asked), C.byref(third)) == 0 and third.value == o.pointers[1]
    yes = C.c_int32()
    table = C.cast(third.value, C.POINTER(C.POINTER(C.c_void_p)))[0]
    assert FUNCTION(C.c_int32, C.c_void_p, C.c_void_p)(table[3])(third.value, C.byref(yes)) == 0 and yes.value == 1
