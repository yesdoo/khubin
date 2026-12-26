"""The way of a picture from the graphics card to the AI, on the pretended Windows of fakes.py."""
from __future__ import annotations

import gc
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import pytest
from fakes import BLACK, Desktop, FakeCom, FakeDuplication, FakeTexture, FakeWindows, Window, scanout

from wincap import curtain, gpu, screen
from wincap.duplication import Duplication
from wincap.for_the_driver import DriverCamera, Repaints
from wincap.gdi import Gdi
from wincap.mirror import Locked, Lost, Mirror
from wincap.screen import Camera, Own
from wincap.session import Session

BAR, DRAWINGS, RED, GREEN, BLUE = 101, 102, 0xFFFF0000, 0xFF00FF00, 0xFF0000FF


def same(a, b) -> bool:
    return a.shape == b.shape and bool((a == b).all())


def with_our_windows(d: Desktop) -> None:
    d.windows[BAR] = Window(BAR, (100, 10, 220, 40), GREEN)
    d.windows[DRAWINGS] = Window(DRAWINGS, (30, 100, 90, 160), BLUE)


def own(cord=None, drawing=True) -> Own:
    return Own(bars=(BAR,), drawings=DRAWINGS, shown=[(100, 10, 120, 30)], drawn=[(30, 100, 60, 60)] if drawing else [], cord=cord)


def a_curtain(windows: FakeWindows) -> curtain.Cord:
    windows.curtain = curtain.Curtain(lambda kind: [BAR] if kind == curtain.BAR else [DRAWINGS])
    return curtain.Cord(1)


# ------------------------------------------------------------------ from the graphics card


@pytest.mark.parametrize("turned", [0, 1, 2, 3])
@pytest.mark.parametrize("hdr", [0.0, 2.5])
def test_duplication_gives_the_screen_upright_and_in_its_colours(monkeypatch, turned, hdr):
    d = Desktop(320, 200, turned=turned, hdr=hdr)
    FakeWindows(d).install(monkeypatch)
    source = Duplication(screen.describe(d.handle))
    mirror = Mirror(320, 200)
    assert source.update(mirror) and same(mirror.pixels, d.compose())
    assert not source.update(mirror)                                    # nothing has changed
    d.paint((10, 20, 60, 70), RED)
    d.paint((300, 190, 320, 200), BLUE)
    assert source.update(mirror) and same(mirror.pixels, d.compose())
    assert mirror.since(1) == [(10, 20, 60, 70), (300, 190, 320, 200)]
    source.close()


@pytest.mark.parametrize("turned", [0, 1])
@pytest.mark.parametrize("hdr", [0.0, 2.5])
def test_large_pictures_are_copied_in_bands(monkeypatch, turned, hdr):
    d = Desktop(700, 500, turned=turned, hdr=hdr)
    FakeWindows(d).install(monkeypatch)
    source, mirror = Duplication(screen.describe(d.handle)), Mirror(700, 500)
    assert source.update(mirror) and same(mirror.pixels, d.compose())
    source.close()


def test_only_what_has_changed_is_fetched(monkeypatch):
    d = Desktop(400, 300)
    windows = FakeWindows(d).install(monkeypatch)
    source, mirror = Duplication(screen.describe(d.handle)), Mirror(400, 300)
    source.update(mirror)
    context = windows.device.context
    context.copied = 0
    d.paint((5, 5, 15, 15), RED)
    source.update(mirror)
    assert context.copied == 100
    d.paint((0, 0, 400, 250), RED)                                      # nearly all of it: one copy instead of many
    source.update(mirror)
    assert context.copied == 100 + 400 * 300 and same(mirror.pixels, d.compose())
    source.close()


def test_all_references_are_given_back(monkeypatch):
    d = Desktop(320, 200)
    FakeWindows(d).install(monkeypatch)
    s = screen.screen(d.handle)
    camera = Camera(s)
    for i in range(5):
        d.paint((i, i, i + 9, i + 9), RED)
        camera.grab()
    s.rest()
    gc.collect()
    left = [(type(o).__name__, o.refs) for o in FakeCom.alive if o.refs > 0]
    assert left == []


def test_the_threads_share_one_duplication_and_each_has_its_own_picture(monkeypatch):
    d = Desktop(320, 200)
    FakeWindows(d, has_list=False).install(monkeypatch)
    one, two = Camera(screen.screen(d.handle)), Camera(screen.screen(d.handle))
    a = one.grab()
    before = a.copy()
    d.paint((0, 0, 50, 50), RED)
    b = two.grab()
    assert same(a, before) and same(b, d.compose()) and len(FakeDuplication.now) == 1
    assert same(one.grab(), d.compose())


def test_many_threads_at_once(monkeypatch):
    d = Desktop(320, 200)
    FakeWindows(d, has_list=False).install(monkeypatch)
    wrong = []

    def look():
        camera = Camera(screen.screen(d.handle))
        for _ in range(30):
            picture = camera.grab()
            stripe = picture[100, :50]
            if not (stripe == stripe[0]).all():
                wrong.append(1)
    d.paint((0, 100, 50, 101), 0xFF000001)
    threads = [threading.Thread(target=look) for _ in range(4)]
    for t in threads:
        t.start()
    for i in range(60):
        with screen.screen(d.handle).lock:                              # a real screen is put together as a whole too
            d.paint((0, 100, 50, 101), 0xFF000001 + i)
    for t in threads:
        t.join()
    assert not wrong


# ------------------------------------------------------------------ the list of windows


def test_a_session_leaves_our_windows_out_of_our_pictures_only(monkeypatch):
    d = Desktop(320, 200)
    with_our_windows(d)
    windows = FakeWindows(d).install(monkeypatch)
    s = screen.screen(d.handle)
    s.own = own()
    camera = Camera(s)
    assert same(camera.grab(), d.compose({BAR, DRAWINGS})) and s.way == "session" and s.clean
    for_the_ai, clean = camera.look()
    assert same(for_the_ai, d.compose({BAR})) and same(clean, d.compose({BAR, DRAWINGS}))
    assert not any(w.affinity for w in d.windows.values())              # everybody else goes on seeing them
    session = windows.sessions[-1]
    assert session.is_border_required is False and session.is_cursor_capture_enabled is False
    s.own = own(drawing=False)
    a, b = camera.look()
    assert a is b


def test_a_look_is_never_older_than_the_question(monkeypatch):
    """The pool keeps the oldest frames, so after a pause what is in it is old, and on a still screen nothing newer follows."""
    d = Desktop(320, 200)
    windows = FakeWindows(d).install(monkeypatch)
    camera = Camera(screen.screen(d.handle))
    camera.grab()
    for i in range(20):
        d.paint((i, i, i + 30, i + 30), 0xFF000000 + i)
    session = windows.sessions[-1]
    before = len(session.lists)
    assert same(camera.look()[0], d.compose()) and len(session.lists) == before + 1       # it is asked once, and the answer has room
    for i in range(20):
        d.paint((i, 50 + i, i + 30, i + 80), 0xFF00FF00 + i)
    camera.grab()                                                       # it sees that the pool was full, and asks for a new one
    camera.grab()
    assert same(camera.grab(), d.compose())


def test_a_frame_that_is_still_under_way(monkeypatch):
    """Nothing new has come, and yet something has happened. Whoever is about to click has to know."""
    d = Desktop(320, 200)
    windows = FakeWindows(d).install(monkeypatch)
    camera = Camera(screen.screen(d.handle))
    camera.grab()
    windows.under_way = True
    d.paint((5, 5, 50, 50), RED)
    assert not same(camera.grab(), d.compose())
    camera.refresh()
    assert same(camera.grab(), d.compose())


def test_a_frame_made_with_the_old_list_is_not_taken(monkeypatch):
    d = Desktop(320, 200)
    with_our_windows(d)
    windows = FakeWindows(d).install(monkeypatch)
    windows.late_frame = True
    s = screen.screen(d.handle)
    s.own = own()
    for_the_ai, clean = Camera(s).look()
    assert same(for_the_ai, d.compose({BAR})) and same(clean, d.compose({BAR, DRAWINGS}))


def test_the_popups_of_our_page_are_left_out_too(monkeypatch):
    d = Desktop(320, 200)
    with_our_windows(d)
    d.windows[555] = Window(555, (120, 45, 200, 90), RED, owner=BAR)
    FakeWindows(d).install(monkeypatch)
    s = screen.screen(d.handle)
    s.own = own()
    assert same(Camera(s).look()[1], d.compose({BAR, DRAWINGS, 555}))


def test_hdr_through_a_session(monkeypatch):
    d = Desktop(320, 200, hdr=3.0)
    FakeWindows(d).install(monkeypatch)
    camera = Camera(screen.screen(d.handle))
    assert same(camera.grab(), d.compose()) and camera.screen.way == "session"


# ------------------------------------------------------------------ without that list


def test_older_windows_draw_the_curtain_for_a_moment(monkeypatch):
    d = Desktop(320, 200)
    with_our_windows(d)
    windows = FakeWindows(d, has_list=False).install(monkeypatch)
    s = screen.screen(d.handle)
    s.own = own(a_curtain(windows))
    camera = Camera(s)
    assert same(camera.grab(), d.compose()) and s.way == "duplication" and not s.clean      # our windows are in the ordinary pictures
    for_the_ai, clean = camera.look()
    assert same(for_the_ai, d.compose({BAR}, capture=False)) and same(clean, d.compose({BAR, DRAWINGS}))
    windows.DwmFlush(), windows.DwmFlush()
    assert not any(w.affinity for w in d.windows.values())              # and everybody sees them again
    assert same(camera.grab(), d.compose())


def test_a_black_box_in_place_of_our_bar_is_painted_over(monkeypatch):
    d = Desktop(320, 200)
    d.programs[:] = 0xFFEEEEEE
    with_our_windows(d)
    d.affinity_blackens = True
    windows = FakeWindows(d, has_list=False).install(monkeypatch)
    s = screen.screen(d.handle)
    s.own = own(a_curtain(windows), drawing=False)
    assert not (Camera(s).look()[0] == BLACK).any()


@pytest.mark.parametrize("blackens", [False, True])
def test_a_second_look_right_after_the_first(monkeypatch, blackens):
    """The curtain has been drawn back, but Windows has not shown our bar again yet. It must not appear in the middle of the next look."""
    d = Desktop(320, 200)
    d.programs[:] = 0xFFEEEEEE
    with_our_windows(d)
    d.affinity_blackens = blackens
    windows = FakeWindows(d, has_list=False).install(monkeypatch)
    s = screen.screen(d.handle)
    s.own = own(a_curtain(windows), drawing=False)
    camera = Camera(s)
    for _ in range(6):
        picture = camera.look()[0]
        assert not (picture[10:40, 100:220] == GREEN).any() and not (picture == BLACK).any()


def test_a_bar_that_moves_by_itself(monkeypatch):
    """Its waves and its clock change what it looks like at any time. That does not mean that it has gone."""
    d = Desktop(320, 200)
    with_our_windows(d)
    windows = FakeWindows(d, has_list=False).install(monkeypatch)
    s = screen.screen(d.handle)
    s.own = own(a_curtain(windows), drawing=False)
    camera, flush = Camera(s), windows.DwmFlush

    def moves() -> int:
        d.windows[BAR].colour = d.windows[BAR].colour % 0xFFFFFF + 0xFF000001
        d.changed([d.windows[BAR].rect])
        return flush()
    monkeypatch.setitem(screen.W.__dict__, "DwmFlush", moves)
    for _ in range(5):
        assert same(camera.look()[0], d.compose({BAR}, capture=False))


def test_a_curtain_that_nobody_draws_back_opens_by_itself(monkeypatch):
    d = Desktop(320, 200)
    with_our_windows(d)
    windows = FakeWindows(d, has_list=False).install(monkeypatch)
    cord = a_curtain(windows)
    assert cord.pull(curtain.BAR | curtain.DRAWINGS, True) == 0 and windows.timer
    windows.DwmFlush(), windows.DwmFlush()
    d.windows[DRAWINGS].visible = False                                 # hidden just now: it must not be asked, but not be forgotten either
    windows.curtain._message(1, curtain.WM_TIMER, 1, 0)
    windows.DwmFlush(), windows.DwmFlush()
    assert d.windows[BAR].affinity == 0 and d.windows[DRAWINGS].affinity and windows.timer
    d.windows[DRAWINGS].visible = True
    windows.curtain._message(1, curtain.WM_TIMER, 1, 0)
    windows.DwmFlush(), windows.DwmFlush()
    windows.curtain._message(1, curtain.WM_TIMER, 1, 0)
    assert d.windows[DRAWINGS].affinity == 0 and not windows.timer


def test_gdi_where_the_graphics_card_does_not_help(monkeypatch):
    d = Desktop(320, 200)
    with_our_windows(d)
    windows = FakeWindows(d, has_list=False, duplication_code=gpu.DXGI_ERROR_UNSUPPORTED).install(monkeypatch)
    s = screen.screen(d.handle)
    s.own = own(a_curtain(windows))
    camera = Camera(s)
    assert same(camera.grab(), d.compose()) and s.way == "gdi" and "duplication" in s.trouble
    assert same(camera.look()[1], d.compose({BAR, DRAWINGS}))


def test_gdi_says_when_nothing_has_changed(monkeypatch):
    d = Desktop(320, 200)
    FakeWindows(d).install(monkeypatch)
    source, mirror = Gdi(screen.describe(d.handle)), Mirror(320, 200)
    source.now(mirror), source.now(mirror)
    assert mirror.n == 1
    d.paint((1, 1, 2, 2), RED)
    assert source.update(mirror) and mirror.n == 2 and same(mirror.pixels, d.compose())
    source.close()


def test_drawings_that_come_out_black_all_over_the_monitor(monkeypatch):
    d = Desktop(320, 200)
    d.windows[DRAWINGS] = Window(DRAWINGS, (0, 0, 320, 200), BLUE)
    d.affinity_blackens = True
    windows = FakeWindows(d, has_list=False).install(monkeypatch)
    s = screen.screen(d.handle)
    s.own = Own(drawings=DRAWINGS, drawn=[(30, 100, 60, 60)], cord=a_curtain(windows))
    windows.curtain._windows = lambda kind: [] if kind == curtain.BAR else [DRAWINGS]
    assert (Camera(s).look()[1] == BLUE).all()                          # better with the drawings than nothing at all


def test_no_duplication_in_a_remote_session(monkeypatch):
    d = Desktop(320, 200)
    windows = FakeWindows(d, has_list=False).install(monkeypatch)
    windows.remote = True
    camera = Camera(screen.screen(d.handle))
    camera.grab()
    assert camera.screen.way == "gdi"


# ------------------------------------------------------------------ what the shared part of the driver asks


@pytest.mark.parametrize("has_list", [True, False])
def test_the_questions_of_the_driver(monkeypatch, has_list):
    d = Desktop(320, 200, left=1000, top=-50)                           # to the right of the primary monitor, and a little higher
    d.windows[BAR] = Window(BAR, (100, 10, 220, 40), GREEN)
    windows = FakeWindows(d, has_list=has_list).install(monkeypatch)
    s = screen.screen(d.handle)
    s.own = o = Own(bars=(BAR,), shown=[(1100, -40, 120, 30)], cord=a_curtain(windows))
    camera, place = DriverCamera(s), (90, 0, 60, 60)
    drawn, hidden = camera.programs(o, place), camera.hidden(o, place)
    assert hidden.shape == (30, 30)
    if has_list:
        assert same(drawn, d.compose({BAR})[0:60, 90:150]) and not hidden.any()
    else:
        assert drawn is None and hidden[5:20, 5:30].all() and not hidden[:, 0].any() and not hidden[25:].any()


def test_the_curtain_is_drawn_only_when_something_of_ours_is_there(monkeypatch):
    d = Desktop(320, 200, left=1000)
    d.windows[BAR] = Window(BAR, (100, 10, 220, 40), GREEN)
    windows = FakeWindows(d, has_list=False).install(monkeypatch)
    s, pulled = screen.screen(d.handle), []
    s.own = o = Own(bars=(BAR,), drawings=DRAWINGS, shown=[(1100, 10, 120, 30)], cord=a_curtain(windows))
    monkeypatch.setattr(s.own.cord, "pull", lambda kinds, out, pull=s.own.cord.pull: pulled.append((kinds, out)) or pull(kinds, out))
    camera = DriverCamera(s)
    assert same(camera.without_ours(o, (0, 100, 50, 50)), d.compose()[100:150, :50]) and not pulled
    assert same(camera.without_ours(o, (90, 0, 60, 60)), d.compose({BAR})[:60, 90:150]) and pulled == [(curtain.BAR, True), (curtain.BAR, False)]
    s.own = Own(bars=(BAR,), shown=[(100, 10, 120, 30)], cord=o.cord)   # the bar is on another monitor now, and in no picture of this one
    d.windows.clear(), pulled.clear()
    d.changed(None)
    assert same(camera.look()[0], d.compose()) and not pulled


def test_whether_a_new_window_has_drawn_anything(monkeypatch):
    d = Desktop(320, 200)
    d.programs[50:150, 50:250] = 0xFFFFFFFF                             # it is there, and still empty
    d.windows[7] = Window(7, (50, 50, 250, 150), 0xFFFFFFFF)
    FakeWindows(d).install(monkeypatch)
    camera = DriverCamera(screen.screen(d.handle))
    assert not camera.shows(7, camera.grab(), 1.0)
    d.windows[8] = Window(8, (60, 118, 90, 132), RED)                   # a button at the bottom
    d.changed(None)
    assert camera.shows(7, camera.grab(), 1.0) and camera.shows(999, camera.grab(), 1.0)


@pytest.mark.parametrize("ways", ["session", "duplication", "gdi"])
def test_when_a_window_has_been_painted_anew(monkeypatch, ways):
    d = Desktop(320, 200)
    d.windows[7] = Window(7, (50, 50, 250, 150), GREEN)
    FakeWindows(d, has_list=ways == "session", duplication_code=0 if ways != "gdi" else gpu.DXGI_ERROR_UNSUPPORTED).install(monkeypatch)
    monkeypatch.setattr("wincap.gdi.AT_MOST", 0.0)
    camera = DriverCamera(screen.screen(d.handle))
    camera.grab()
    repaints = Repaints(camera, 7)
    assert camera.screen.way == ways and not repaints.seen()
    if ways != "gdi":                                                   # which cannot tell where
        d.paint((0, 0, 40, 40), RED)
        assert not repaints.seen()
    d.windows[7].colour = BLUE
    d.changed([(60, 60, 70, 70)])
    assert repaints.seen() and not repaints.seen()


# ------------------------------------------------------------------ when it breaks off


@pytest.mark.parametrize("has_list", [True, False])
def test_another_resolution(monkeypatch, has_list):
    d = Desktop(320, 200)
    FakeWindows(d, has_list=has_list).install(monkeypatch)
    camera = Camera(screen.screen(d.handle))
    camera.grab()
    for x in FakeDuplication.now:
        x.lost = True
    d.width, d.height = 300, 260
    d.programs = np.full((260, 300), 0xFF123456, np.uint32)
    d.dirty.clear() if has_list else None
    assert camera.grab().shape == (260, 300) and camera.size == (300, 260)


@pytest.mark.parametrize("has_list", [True, False])
def test_hdr_is_switched_on(monkeypatch, has_list):
    d = Desktop(320, 200)
    windows = FakeWindows(d, has_list=has_list).install(monkeypatch)
    camera = Camera(screen.screen(d.handle))
    assert same(camera.grab(), d.compose())
    d.hdr, windows.rearranged = 3.0, 1
    d.changed(None)
    assert same(camera.grab(), d.compose()) and same(camera.grab(), d.compose())


def test_the_lock_screen_is_no_failure(monkeypatch):
    d = Desktop(320, 200)
    FakeWindows(d, has_list=False).install(monkeypatch)
    camera = Camera(screen.screen(d.handle))
    camera.grab()
    d.locked = True
    with pytest.raises(Locked):
        camera.grab()
    d.locked = False
    assert same(camera.grab(), d.compose())


def test_a_duplication_says_whether_it_is_the_lock_screen(monkeypatch):
    d = Desktop(320, 200)
    FakeWindows(d).install(monkeypatch)
    source, mirror = Duplication(screen.describe(d.handle)), Mirror(320, 200)
    source.update(mirror)
    FakeDuplication.now[0].lost = True
    with pytest.raises(Lost):
        source.update(mirror)
    d.locked = True
    with pytest.raises(Locked):
        source.update(mirror)
    source.close()


def test_another_format_in_the_middle(monkeypatch):
    d = Desktop(320, 200)
    FakeWindows(d).install(monkeypatch)
    device = gpu.Device(None)
    reader, into = gpu.Reader(device), np.zeros((200, 320), np.uint32)
    reader.read(gpu.ID3D11Texture2D(FakeTexture(scanout(d.programs, 0, 0)).pointer), None, into)
    assert same(into, d.programs)
    light = gpu.ID3D11Texture2D(FakeTexture(scanout(d.programs[::-1], 0, 2.0)).pointer)
    reader.read(light, [(0, 0, 1, 1)], into, 0, 2.0)
    assert same(into, d.programs[::-1])


def test_an_unplugged_monitor(monkeypatch):
    d = Desktop(320, 200)
    windows = FakeWindows(d).install(monkeypatch)
    camera = Camera(screen.screen(d.handle))
    camera.grab()
    windows.desktops.clear()
    with pytest.raises(Lost):
        camera.grab()


def test_part(monkeypatch):
    d = Desktop(320, 200)
    FakeWindows(d).install(monkeypatch)
    assert same(Camera(screen.screen(d.handle)).part((10, 20, 30, 40)), d.compose()[20:60, 10:40])


def test_the_log_of_changes():
    m = Mirror(100, 50)
    assert m.since(0) == []
    m.changed([(1, 1, 2, 2)], 0)
    m.changed([(3, 3, 4, 4)], 0)
    assert m.since(0) == [(1, 1, 2, 2), (3, 3, 4, 4)] and m.since(1) == [(3, 3, 4, 4)] and m.since(2) == []
    m.changed(None, 0)
    assert m.since(2) is None and m.since(3) == []
    for i in range(100):
        m.changed([(i, 0, i + 1, 1)], 0)
    assert m.since(3) is None                                           # that is too long ago: nobody remembers


def test_colours_of_hdr():
    red, green, blue = gpu._tables(2.5)
    def of(v: float) -> int:
        i = int(np.array([v], np.float16).view(np.uint16)[0])
        return int(red[i] | green[i] | blue[i])
    assert of(2.5) == 0xFFFFFFFF and of(0.0) == 0xFF000000 and of(80.0) == 0xFFFFFFFF and of(-1.0) == 0xFF000000
    assert of(float("nan")) == 0xFF000000 and of(float("inf")) == 0xFFFFFFFF
    assert of(2.5 * 0.21404) == 0xFF808080                              # the middle grey of an ordinary screen


def test_the_ui_needs_nothing_but_python_for_the_curtain():
    code = "import sys, wincap.curtain, wincap.monitors; assert not {'numpy', 'winrt', 'PIL'} & set(sys.modules)"
    subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parent.parent, check=True)


def test_sources_have_the_same_shape():
    for kind in (Session, Duplication, Gdi):
        assert kind.name and isinstance(kind.leaves_out, bool) and callable(kind.update) and callable(kind.close)
