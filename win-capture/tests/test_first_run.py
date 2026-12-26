"""The measuring script on the pretended Windows. A mistake in it would only show on a real one, and cost a whole round there."""
from __future__ import annotations

import ctypes as C
import json
import threading
import time

import magnifier
import numpy as np
import probe
import pytest
import stage
from fakes import Desktop, FakeWindows, Window
from more_win32 import DevMode, MagImageHeader

from wincap import curtain, win32
from wincap.mirror import Refused

RED, GREEN, WHITE = 0xFFC83030, 0xFF30C830, 0xFFFFFFFF
PROGRAM = 900


class FakeStage:
    """What the other process does, without one."""

    def __init__(self, windows: FakeWindows):
        self.windows, self.desktop = windows, windows.desktops[0]
        self.program, self.bars, self.unseen, self.said = PROGRAM, {how: 901 + i for i, how in enumerate(stage.KINDS)}, {}, {}
        self.blink, self.going = "", True
        l, t, w, h = stage.LEFT, stage.TOP, stage.WIDTH, stage.HEIGHT
        self.desktop.programs[t:t + h, l:l + w] = RED
        for how, handle in self.bars.items():
            x, y, w, h = stage.place(how)
            self.desktop.windows[handle] = Window(handle, (x, y, x + w, y + h), GREEN)
        windows.curtain = curtain.Curtain(lambda kind: [self.bars["plain" if kind == curtain.BAR else "layered_later"]])
        self.curtain = 1
        threading.Thread(target=self._life, daemon=True).start()

    def _life(self) -> None:
        tick = False
        while self.going:
            tick = not tick
            if self.blink == "program":
                l, t, r, b = stage.PATCH
                self.desktop.paint((l + stage.LEFT, t + stage.TOP, r + stage.LEFT, b + stage.TOP), WHITE if tick else GREEN)
            if self.blink == "bar":
                w = self.desktop.windows[self.bars["plain"]]
                w.colour = WHITE if tick else GREEN
                self.desktop.changed([w.rect])
            time.sleep(0.016)

    def ask(self, **c):
        if "blink" in c:
            self.blink = c["blink"]
            self.desktop.windows[self.bars["plain"]].colour = GREEN
            self.desktop.changed(None)
            return True
        w = self.desktop.windows[self.bars[c["window"]]]
        if "show" in c:
            w.visible = c["show"]
            self.desktop.changed([w.rect])
        else:
            self.windows.SetWindowDisplayAffinity(w.handle, c["affinity"])
        return {"done": True, "error": 0, "now": w.asked}

    leave_out = probe.Stage.leave_out

    def close(self) -> None:
        self.going = False


@pytest.fixture
def play(monkeypatch):
    made = []
    monkeypatch.setattr(probe, "PACE", 0.15)

    def make(**how):
        d = Desktop(1024, 768)
        windows = FakeWindows(d, **how).install(monkeypatch)
        monkeypatch.setitem(win32.W.__dict__, "EnumDisplayMonitors", lambda dc, rect, each, data: each(d.handle, 0, 0, 0))
        made.append(FakeStage(windows))
        return windows, made[-1], probe.monitors.monitors()[0]
    yield make
    for s in made:
        s.close()


@pytest.mark.parametrize("way", probe.WAYS)
def test_speed_and_who_is_left_out(play, tmp_path, way):
    windows, s, m = play()
    out = probe.speed(way, m, s)
    assert out["size"] == "1024x768" and out["a small place changes, ms"]["n"] > 2
    if way in (probe.Session, probe.Duplication):
        assert out["pictures in 1 s while nothing moves"] == 0 and out["whole picture, ms"]["n"] > 2
    out = probe.left_out(way, m, s, tmp_path)
    everywhere = lambda colour: dict.fromkeys(stage.KINDS, colour)  # noqa: E731
    assert out["ordinary"] == out["ordinary again"] == everywhere("bar")
    assert out["left out"] == out["asked once more"] == everywhere("black" if way is probe.PlainGdi else "program")
    assert list(tmp_path.glob("*.png"))


def test_delays_and_the_list(play, tmp_path):
    windows, s, m = play()
    for way in probe.WAYS[:3]:
        out = probe.delays(way, m, s)
        assert out["never"] == 0 and out["gone"]["n"] == out["back"]["n"] == 20, way
    out = probe.the_list(m, s, tmp_path)
    assert out["wrong"] == "0 of 60" and set(out["others see"].values()) == {"bar"}
    assert list(out["with the first two on the list"].values()) == ["program", "program", "bar", "bar"]
    for way in probe.WAYS[:2]:
        assert "pictures in 1 s" in probe.own_changes(way, m, s)["left out"]


@pytest.mark.parametrize("way", probe.WAYS[:3])
def test_as_the_program_does_it(play, tmp_path, way):
    windows, s, m = play(has_list=way is probe.Session)
    out = probe.as_the_program_does_it(way, m, s, tmp_path)
    assert out["wrong"] == "0 of 40", out
    missing, looks = map(int, out["bar missing for others"].split(" of "))
    assert looks > 20 and (missing == 0) == (way is probe.Session)      # with the list nobody else ever misses it


def test_a_way_that_is_not_there(play, tmp_path):
    windows, s, m = play(has_list=False)
    report = probe.Report(tmp_path / "out")
    report.add("the list", probe.the_list, m, s, tmp_path)
    report.add("every monitor", probe.every_monitor, tmp_path)
    kept = json.loads((tmp_path / "out/result.json").read_text())
    assert "Refused" in kept["the list"]["FAILED"] and next(iter(kept["every monitor"].values()))["duplication"] == "ok"


def test_other_modes_and_the_lock(play, monkeypatch, tmp_path):
    windows, s, m = play()
    d, sizes = windows.desktops[0], [(640, 480), (1024, 768), (1280, 720)]

    def ask(device, i, out, flags):
        i = 1 if i == 0xFFFFFFFF else i
        if i >= len(sizes):
            return 0
        out._obj.dmPelsWidth, out._obj.dmPelsHeight = sizes[i]
        return 1

    def change(device, mode, window, flags, more):
        w, h = (mode._obj.dmPelsWidth, mode._obj.dmPelsHeight) if mode else (1024, 768)
        assert not mode or (mode._obj.dmSize == C.sizeof(DevMode) and flags == 4)
        d.width, d.height, d.turned = w, h, mode._obj.dmDisplayOrientation if mode else 0
        d.programs = np.full((h, w), RED, np.uint32)
        d.changed(None)
        return 0

    def lock():
        d.locked = True
        return 1
    for name, f in (("EnumDisplaySettingsExW", ask), ("ChangeDisplaySettingsExW", change), ("LockWorkStation", lock)):
        monkeypatch.setitem(win32.W.__dict__, name, f)
    out = probe.other_modes(m, tmp_path)
    assert out["1280x720"]["story"][-1][1] == "1280x720 by session" and out["turned 1"]["story"][-1][1] == "768x1024 by session"
    assert out["as before"]["story"][-1][1] == "1024x768 by session" and out["as before"]["at the end"]["plain"] == "bar"
    d.dirty.clear()
    assert probe.lock(m)["done"] == 1


def test_the_magnifier(play, monkeypatch, tmp_path):
    windows, s, m = play()
    d, left_out = windows.desktops[0], []

    def filters(window, mode, count, handles):
        left_out[:] = list(handles[:count])
        return 1

    def source(window, rect):
        assert (rect.left, rect.top, rect.right, rect.bottom) == (0, 0, 1024, 768)
        picture = d.compose(left_out).tobytes()
        memory = C.create_string_buffer(b"\0" * 32 + picture[:-32], len(picture))
        header = MagImageHeader(1024, 768, magnifier.MagImageHeader().format, 4096, 32, len(picture))
        return callback[0](window, C.addressof(memory), header, None, header, rect, rect, None)
    callback = []
    for name, f in {"MagInitialize": lambda: 1, "MagUninitialize": lambda: 1, "MagSetWindowFilterList": filters, "MagSetWindowSource": source,
                    "MagSetImageScalingCallback": lambda w, f: callback.append(f) or 1, "GetModuleHandleW": lambda n: 1, "RegisterClassExW": lambda c: 1,
                    "CreateWindowExW": lambda *a: 5, "DestroyWindow": lambda w: 1}.items():
        monkeypatch.setitem(win32.W.__dict__, name, f)
    out = probe.magnifier(m, s, tmp_path)
    assert set(out["nothing left out"].values()) == {"bar"} and set(out["left out"].values()) == {"program"} and "offset 32" in out["what came"]
    monkeypatch.setitem(win32.W.__dict__, "MagInitialize", lambda: 0)
    with pytest.raises(Refused):
        magnifier.Magnifier(m)


def test_print_window(play, monkeypatch):
    windows, s, m = play()

    def paint(window, dc, flags):
        assert flags == 2
        windows._dibs[windows._selected[dc]][:300, :640] = 0xC83030
        return 1
    monkeypatch.setitem(win32.W.__dict__, "PrintWindow", paint)
    assert probe.print_window(m, s)["behind the bar"] == "program"
