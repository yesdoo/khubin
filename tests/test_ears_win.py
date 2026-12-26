"""The microphones of a real Windows PC (or of Wine). GitHub's machines have none until a virtual cable is put in; then the last tests skip."""
import ctypes
import sys
import threading
import time

import pytest

from khubin.ears.mic import Mic

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
if sys.platform == "win32":
    from khubin.ears import win as W
    from khubin.host import win as host_win


class Heard:
    def __init__(self, mic):
        self.pieces, self.lost = [], []
        self.r = W.Recorder(mic, self.pieces.append, lambda *a: self.lost.append(a))

    def until(self, done, seconds=8.0):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, (len(self.pieces), self.lost)
            time.sleep(0.005)


@pytest.fixture
def mic():
    found, default = W.microphones()
    if not found:
        pytest.skip("no microphone on this computer")
    return next((m for m in found if m.id == default), found[0])


def test_the_list_never_fails():
    found, default = W.microphones()
    assert all(m.id and m.name for m in found) and (default == "" or default in [m.id for m in found])
    assert W.microphones() == (found, default), "the same ids every time"


@pytest.mark.parametrize("id_", ["nonsense", "{0.0.1.00000000}.{00000000-0000-0000-0000-000000000000}"])
def test_an_id_that_does_not_exist(id_):
    h = Heard(Mic(id_, "Gone"))
    h.until(lambda: h.lost)
    any_sound, why, denied = h.lost[0]
    assert any_sound is False and why and denied is False
    h.r.close()


def test_the_errors_have_names():
    assert "itself alone" in str(W._Failed("Initialize", 0x8889000A - (1 << 32))) and "Initialize" in str(W._Failed("Initialize", -2147467259))


def test_a_refusal_is_told_apart(monkeypatch):
    refused = W._function(0, "Initialize")
    for code, denied in ((0x80070005, True), (0x8889000A, False)):
        monkeypatch.setattr(ctypes, "WINFUNCTYPE", lambda *a: lambda *b: lambda *c: code - (1 << 32))
        with pytest.raises(W.NoMic) as e:
            W._function(3, "Initialize")(None)
        assert e.value.denied is denied
    assert callable(refused)


def test_what_the_host_does_for_the_ears(capsys):
    assert host_win.raised(lambda: "made") == "made" and not capsys.readouterr().err
    host_win.give_back_memory()
    assert host_win.fast_processors() >= 1


def test_records_in_real_time(mic):
    h = Heard(mic)
    h.until(lambda: h.pieces or h.lost)
    if h.lost and h.lost[0][2]:
        pytest.skip("Windows does not allow the microphone here")
    assert not h.lost
    n = sum(map(len, h.pieces))
    time.sleep(2)
    seconds = (sum(map(len, h.pieces)) - n) / 32000
    assert 1.4 < seconds < 2.4, "16 kHz, one channel; a busy machine may lose a little"
    t = time.monotonic()
    h.r.close()
    n = len(h.pieces)
    assert time.monotonic() - t < 0.5
    time.sleep(0.2)
    assert len(h.pieces) == n and not h.lost


def test_nothing_piles_up(mic):
    k = ctypes.WinDLL("kernel32")
    k.GetProcessHandleCount.argtypes = (ctypes.c_void_p, ctypes.c_void_p)

    def handles():
        n = ctypes.c_uint32()
        k.GetProcessHandleCount(ctypes.c_void_p(-1), ctypes.byref(n))
        return n.value

    counts = []
    for i in range(30):
        h = Heard(mic)
        h.until(lambda: h.pieces or h.lost)
        h.r.close()
        counts.append(handles())
    assert counts[-1] - counts[9] < 20 and threading.active_count() < 4
