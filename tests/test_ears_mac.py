"""The Mac's microphones, on Linux: Core Audio is replaced by fake_core_audio.c, which is built when the tests start. It has the
structures of Apple's headers and does what they say; what a real Mac does beyond that, only a real Mac can tell."""
import ctypes
import importlib
import os
import shutil
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import numpy as np
import pytest

from khubin.ears.mic import Mic, NoMic
from khubin.host import mac as host_mac
from tests.pace import SLOW

pytestmark = pytest.mark.skipif(sys.platform != "linux" or not shutil.which("gcc"), reason="stand-ins for the libraries of macOS, built with gcc on Linux")


class Permission:
    """AVFoundation, as far as it is asked. `status`: 0 not asked yet, 1 forbidden by the company, 2 no, 3 yes."""

    def __init__(self):
        self.status, self.answer, self.asked = 3, True, 0

    def module(self):
        p = self

        class AVCaptureDevice:
            @staticmethod
            def authorizationStatusForMediaType_(kind):
                assert kind == "soun"
                return p.status

            @staticmethod
            def requestAccessForMediaType_completionHandler_(kind, handler):
                p.asked += 1

                def later():
                    time.sleep(0.3)
                    p.status = 3 if p.answer else 2
                    assert handler(p.answer) is None, "PyObjC ends the process when a handler without a result returns one"

                threading.Thread(target=later).start()

        m = types.ModuleType("AVFoundation")
        m.AVCaptureDevice, m.AVMediaTypeAudio = AVCaptureDevice, "soun"
        return m


@pytest.fixture(scope="module")
def fake(tmp_path_factory):
    so = tmp_path_factory.mktemp("fake") / "fake_core_audio.so"
    subprocess.run(["gcc", "-O1", "-shared", "-fPIC", "-pthread", "-o", so, Path(__file__).with_name("fake_core_audio.c")], check=True)
    lib = ctypes.CDLL(str(so))
    lib.fake_plug.argtypes, lib.fake_plug.restype = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int), ctypes.c_uint32
    return lib


@pytest.fixture
def mac(fake, monkeypatch):
    """(the module, the fake library, the permission); two microphones are plugged in, the second is the system's choice."""
    real = ctypes.CDLL
    monkeypatch.setattr(ctypes, "CDLL", lambda name, *a, **k: fake if str(name).startswith("/System/") else real(name, *a, **k))
    permission = Permission()
    monkeypatch.setitem(sys.modules, "AVFoundation", permission.module())
    sys.modules.pop("khubin.ears.mac", None)
    m = importlib.import_module("khubin.ears.mac")
    ids = [fake.fake_plug(b"BuiltInMicrophoneDevice", "ไมโครโฟน MacBook Pro ".encode(), 1), fake.fake_plug(b"AppleUSBAudioEngine:X:Headset:1:2", b"Headset", 1),
           fake.fake_plug(b"BuiltInSpeakerDevice", b"MacBook Pro Speakers", 0), fake.fake_plug(b"CADefaultDeviceAggregate-1-0", b"CADefaultDeviceAggregate-1-0", 2)]
    fake.fake_default(ids[1])
    m.ids = ids
    yield m, fake, permission
    for i in ids:
        fake.fake_unplug(i)
    ctypes.c_int.in_dll(fake, "fake_silent").value = ctypes.c_int.in_dll(fake, "fake_not_yet").value = 0
    end = time.monotonic() + 3
    while ctypes.c_int.in_dll(fake, "fake_queues").value and time.monotonic() < end:
        time.sleep(0.01)
    assert ctypes.c_int.in_dll(fake, "fake_queues").value == 0, "every queue was given back"
    assert ctypes.c_int.in_dll(fake, "fake_strings").value == 0, "every string was given back"


class Heard:
    def __init__(self, m, mic):
        self.pieces, self.lost, self.t0 = [], [], time.monotonic()
        self.r = m.Recorder(mic, lambda b: self.pieces.append((time.monotonic() - self.t0, b)), lambda *a: self.lost.append((time.monotonic() - self.t0, *a)))

    def until(self, done, seconds=5.0):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, f"{len(self.pieces)} pieces, lost {self.lost}"
            time.sleep(0.005)


BUILT_IN = Mic("BuiltInMicrophoneDevice", "ไมโครโฟน MacBook Pro")


def test_the_structures_are_those_of_apples_headers(mac):
    m, fake, _ = mac
    out = (ctypes.c_int * 32)()
    n = fake.fake_offsets(out)
    f, b = m._Format, m._Buffer
    assert list(out[:n]) == [ctypes.sizeof(m._Address), ctypes.sizeof(f), f.format.offset, f.bytes_per_packet.offset, f.frames_per_packet.offset,
                             f.bytes_per_frame.offset, f.channels.offset, f.bits.offset, b.capacity.offset, b.data.offset, b.size.offset, b.user.offset]


def test_lists_only_microphones(mac):
    m, fake, _ = mac
    assert m.microphones() == ([BUILT_IN, Mic("AppleUSBAudioEngine:X:Headset:1:2", "Headset")], "AppleUSBAudioEngine:X:Headset:1:2")
    assert ctypes.c_int.in_dll(fake, "fake_run_loop_was_set").value, "without that, a device that comes later would not be seen"
    fake.fake_default(0)
    assert m.microphones()[1] == ""
    m.ids.append(fake.fake_plug(b"new", b"  ", 1))
    assert m.microphones()[0][-1] == Mic("new", "new"), "a device without a name"


def test_a_sound_service_that_hangs(mac, monkeypatch):
    m, _, _ = mac
    monkeypatch.setattr("khubin.ears.mic.PATIENCE", 0.2)
    monkeypatch.setattr(m, "_devices", lambda: time.sleep(1))
    t = time.monotonic()
    with pytest.raises(NoMic, match="does not answer"):
        m.microphones()
    assert time.monotonic() - t < 0.6


def test_records_what_is_said(mac):
    m, fake, permission = mac
    h = Heard(m, BUILT_IN)
    h.until(lambda: len(h.pieces) > 5)
    tone = (12000 * np.sin(2 * np.pi * 440 * np.arange(8000) / 16000)).astype("<i2")
    fake.fake_say(tone.ctypes.data_as(ctypes.c_void_p), len(tone))
    time.sleep(1)
    x = np.frombuffer(b"".join(b for _, b in h.pieces), "<i2")
    assert abs(len(x) / 16000 - h.pieces[-1][0]) < 0.2 and h.pieces[0][0] < 0.3
    loud = np.flatnonzero(x)
    assert np.array_equal(x[loud[0] - 1:][:8000], tone), "every sample, in order"
    t = time.monotonic()
    h.r.close()
    n = len(h.pieces)
    assert time.monotonic() - t < 0.5
    time.sleep(0.2)
    assert len(h.pieces) == n and not h.lost and not permission.asked


def test_a_microphone_that_is_pulled_out(mac):
    m, fake, _ = mac
    h = Heard(m, BUILT_IN)
    h.until(lambda: len(h.pieces) > 5)
    t = time.monotonic() - h.t0
    fake.fake_unplug(m.ids[0])
    h.until(lambda: h.lost)
    at, any_sound, why, denied = h.lost[0]
    assert at - t < 0.6 and any_sound and "unplugged" in why and not denied
    time.sleep(0.2)
    assert len(h.lost) == 1
    h.r.close()


def test_a_microphone_that_is_not_there_or_belongs_to_somebody_else(mac):
    m, fake, _ = mac
    h = Heard(m, Mic("elsewhere", "Gone"))
    h.until(lambda: h.lost)
    assert h.lost[0][1:] == (False, "the microphone is not there", False)
    fake.fake_hog(m.ids[0], 4711)
    h = Heard(m, BUILT_IN)
    h.until(lambda: h.lost)
    assert "4711" in h.lost[0][2] and h.lost[0][1] is False
    fake.fake_hog(m.ids[0], -1)


def test_a_device_that_gives_nothing(mac, monkeypatch):
    m, fake, _ = mac
    monkeypatch.setattr(m, "FIRST", 0.5)
    ctypes.c_int.in_dll(fake, "fake_silent").value = 1
    h = Heard(m, BUILT_IN)
    h.until(lambda: h.lost)
    assert h.lost[0][1:] == (False, "no sound for 0.5 s", False)


def test_a_device_that_is_just_being_set_up(mac):
    m, fake, _ = mac
    ctypes.c_int.in_dll(fake, "fake_not_yet").value = 2
    h = Heard(m, BUILT_IN)
    h.until(lambda: h.pieces)
    assert 0.25 < h.pieces[0][0] < 1 and not h.lost
    h.r.close()
    ctypes.c_int.in_dll(fake, "fake_not_yet").value = 99
    h = Heard(m, BUILT_IN)
    h.until(lambda: h.lost)
    assert "AudioQueueStart" in h.lost[0][2]


def test_macos_asks_the_person_first(mac):
    m, _, permission = mac
    permission.status = 0
    h = Heard(m, BUILT_IN)
    time.sleep(0.15)
    assert permission.asked == 1 and not h.pieces and not h.lost, "it waits"
    h.until(lambda: h.pieces)
    h.r.close()
    assert m.allowed() is True


def test_the_person_says_no(mac):
    m, _, permission = mac
    permission.status, permission.answer = 0, False
    h = Heard(m, BUILT_IN)
    h.until(lambda: h.lost)
    assert h.lost[0][1] is False and h.lost[0][3] is True and not h.pieces
    for status in (1, 2):                           # they said it earlier, or the company does not allow it
        permission.status = status
        h = Heard(m, BUILT_IN)
        h.until(lambda: h.lost)
        assert h.lost[0][3] is True and permission.asked == 1


def test_the_list_knows_the_answer_too(mac):
    m, _, permission = mac
    for status in (1, 2):
        permission.status = status
        with pytest.raises(NoMic) as e:
            m.microphones()
        assert e.value.denied and not permission.asked
    permission.status = 0
    assert len(m.microphones()[0]) == 2 and not permission.asked, "the list does not make macOS ask"


def test_switched_off_while_macos_still_asks(mac):
    m, _, permission = mac
    permission.status = 0
    h = Heard(m, BUILT_IN)
    time.sleep(0.05)
    t = time.monotonic()
    h.r.close()
    assert time.monotonic() - t < 0.2 * SLOW
    time.sleep(0.5)
    assert not h.pieces and not h.lost, "their yes comes too late for this recording"


def test_a_piece_that_is_on_its_way_when_it_is_closed(mac, monkeypatch):
    """Even if macOS did not wait for our function when it ends the queue."""
    m, fake, _ = mac
    begun, said = threading.Event(), []

    def heard(data):
        begun.set()
        time.sleep(0.3)
        said.append(data)

    r = m.Recorder(Mic("BuiltInMicrophoneDevice", "x"), heard, lambda *a: None)
    assert begun.wait(3)
    monkeypatch.setattr(r._thread, "join", lambda *a: None)
    r.close()
    n = len(said)
    assert n
    time.sleep(0.5)
    assert len(said) == n


def test_many_times_on_and_off(mac):
    m, fake, _ = mac
    for i in range(20):
        h = Heard(m, BUILT_IN)
        if i % 2:
            h.until(lambda: h.pieces)
        h.r.close()
        h.r.close()
        assert not h.lost
    with pytest.raises(NoMic, match="who[?]"):
        m._number(m.ids[0], m._code("nope"))


def test_what_the_host_does_for_the_ears(fake, monkeypatch, capsys):
    monkeypatch.setattr(ctypes, "CDLL", lambda name, *a, **k: fake)
    fast, qos = ctypes.c_int.in_dll(fake, "fake_fast"), ctypes.c_uint.in_dll(fake, "fake_qos")
    assert host_mac.raised(lambda: "made") == "made" and qos.value == 0x19 and not capsys.readouterr().err
    for there, said in ((4, 4), (2, 2), (0, max(1, (os.cpu_count() or 4) // 2))):
        fast.value = there
        assert host_mac.fast_processors() == said
    fast.value = 4
    host_mac.give_back_memory()
    assert ctypes.c_size_t.in_dll(fake, "fake_relieved").value == 1
