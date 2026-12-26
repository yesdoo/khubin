"""The kit of GNOME without a screen: its timers on the real loop of GLib, and its places with several monitors."""
import time
from types import SimpleNamespace
from typing import Callable

import pytest

from khubin.ui.linux import kit as gnome
from khubin.ui.system import Area, Rect


@pytest.fixture
def kit() -> gnome.Kit:
    k = gnome.Kit.__new__(gnome.Kit)        # without what needs a display
    k._at = None
    return k


def pass_time(ms: int, until: Callable[[], object] = lambda: True) -> None:
    """At least so long, and on a busy computer longer, until it is so."""
    context, begun = gnome.GLib.MainContext.default(), time.monotonic()
    while (passed := time.monotonic() - begun) < ms / 1000 or (not until() and passed < 10):
        context.iteration(False)
        time.sleep(0.001)


def test_timers_ring_and_can_be_ended_at_any_time(kit, capfd):
    rung = []
    once = kit.after(10, lambda: rung.append("once"))
    again = kit.every(10, lambda: rung.append("again") or len(rung) < 4)
    ended = kit.after(10, lambda: rung.append("never"))
    ended.cancel()
    ended.cancel()
    pass_time(100, lambda: len(rung) >= 4 and "once" in rung)
    assert sorted(rung) == ["again"] * (len(rung) - 1) + ["once"] and len(rung) >= 4
    once.cancel()
    again.cancel()                          # both are over: GLib must not be asked to end them once more
    pass_time(20)
    assert "CRITICAL" not in (log := capfd.readouterr().err) and "Warning" not in log, log


def test_a_timer_may_end_itself(kit, capfd):
    rung = []

    def ring() -> bool:
        rung.append(1)
        timer.cancel()
        return True
    timer = kit.every(5, ring)
    pass_time(60, lambda: rung)
    assert rung == [1] and "CRITICAL" not in capfd.readouterr().err


def test_what_fails_stops_nothing_else(kit, capfd):
    rung = []
    kit.every(5, lambda: 1 / 0)
    kit.after(20, lambda: rung.append(1))
    pass_time(60, lambda: rung)
    assert rung == [1] and capfd.readouterr().err.count("ZeroDivisionError") == 1


def test_the_last_words_of_the_core_count_before_we_leave(kit, monkeypatch):
    said = []
    monkeypatch.setattr(gnome.Gtk, "main_quit", lambda: said.append("quit"))
    kit.quit()
    for n in range(5):
        kit.soon(lambda n=n: said.append(n))
    pass_time(30, lambda: "quit" in said)
    assert said == [0, 1, 2, 3, 4, "quit"]


# ---------------------------------------------------------------- the monitor in use


class Monitor:
    def __init__(self, x, y, w, h, panel=0):
        box = lambda *a: SimpleNamespace(**dict(zip(("x", "y", "width", "height"), a)))  # noqa: E731
        self.get_geometry, self.get_workarea = (lambda: box(x, y, w, h)), (lambda: box(x, y + panel, w, h - panel))


@pytest.fixture
def desk(kit, monkeypatch):
    """Two monitors as GTK counts them, at 200 %: the main one on the right side of a smaller one."""
    small, main = Monitor(0, 100, 1280, 800), Monitor(1280, 0, 1920, 1080, panel=32)
    all_ = [small, main]

    def at_point(x, y):
        return next(m for m in all_ if m.get_geometry().x <= x < m.get_geometry().x + m.get_geometry().width)
    display = SimpleNamespace(get_n_monitors=lambda: len(all_), get_monitor=lambda i: all_[i], get_primary_monitor=lambda: main, get_monitor_at_point=at_point)
    monkeypatch.setattr(gnome.Gdk, "Display", SimpleNamespace(get_default=lambda: display))
    kit.speck = SimpleNamespace(window=SimpleNamespace(get_scale_factor=lambda: 2))
    kit.desktop = SimpleNamespace(pointer=lambda: SimpleNamespace(x=2660, y=300, pressed=True))
    return all_


def test_places_are_counted_from_the_corner_of_the_monitor_in_use(kit, desk):
    assert kit.area() == Area(Rect(0, 0, 1920, 1080), Rect(0, 32, 1920, 1048)) and kit.origin() == (1280, 0)       # nobody has named one: the main one
    assert kit.pointer() == (50, 150, True)
    kit.use({"id": 5, "x": 0, "y": 200, "w": 2560, "h": 1600, "scale": 2})
    assert kit.area() == Area(Rect(0, 0, 1280, 800), Rect(0, 0, 1280, 800)) and kit.origin() == (0, 100)
    assert kit.pointer() == (1330, 50, True)                                                                       # the mouse is on the other one
    kit.use({"id": 6, "x": 2560, "y": 0, "w": 3840, "h": 2160, "scale": 2})
    assert kit.origin() == (1280, 0)


def test_with_one_monitor_it_does_not_matter_what_the_core_says(kit, desk):
    del desk[0]
    kit.use({"id": 5, "x": 0, "y": 200, "w": 2560, "h": 1600, "scale": 2})
    assert kit.origin() == (1280, 0)
