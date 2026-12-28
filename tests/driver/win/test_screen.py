"""The screen in use on Windows: which windows there are, and pictures without our own ones, whether Windows can leave them out or not."""
import threading
import time

import numpy as np
import pytest

from khubin.driver.system import Monitor
from khubin.driver.win import curtain, desktop, screen, windows
from khubin.driver.win.capture import eye as eye_
from khubin.driver.win.capture import gpu
from khubin.driver.win.capture.mirror import Lost, Mirror, Refused

from tests.pace import SLOW
from .fake import HIGH, ME

W, H = 192, 108
PAPER, BAR, INK, MOVED = 0xFFEEEEEE, 0xFF00FF00, 0xFFFF00FF, 0xFF123456
BAR_AT, INK_AT = np.s_[0:20, 60:120], np.s_[60:80, 40:60]


class Sight:
    """What there is to be seen: a program, our bar and our drawings above it."""

    def __init__(self) -> None:
        self.paper = np.full((H, W), PAPER, np.uint32)
        self.bar, self.sheet = 0, 0
        self.shown: set[int] = set()
        self.affinity: dict[int, float] = {}            # windows that the curtain hides, and since when
        self.blackens = False

    def picture(self, without=()) -> np.ndarray:
        """On a real machine a window has left the pictures 30 to 70 ms after it was told to, and is back as late."""
        out, now = self.paper.copy(), time.perf_counter()
        for w, place, colour in ((self.sheet, INK_AT, INK), (self.bar, BAR_AT, BAR)):
            if w not in self.shown or w in without:
                continue
            away = w in self.affinity and now - self.affinity[w] > 0.05
            if not away:
                out[place] = colour
            elif self.blackens:
                out[place] = 0xFF000000
        return out


class Source:
    factory = None

    def __init__(self, monitor) -> None:
        self.out, self.closed = (), False
        if self.trouble:
            raise self.trouble.pop(0)

    def update(self, mirror: Mirror) -> None:
        now = self.sight.picture(self.out)
        if now.shape != mirror.pixels.shape:
            raise Lost("another size")
        if not np.array_equal(now, mirror.pixels) or not mirror.n:
            np.copyto(mirror.pixels, now)
            mirror.changed(None, time.perf_counter())
    now = update

    def leave_out(self, windows_) -> None:
        self.out = tuple(windows_)

    def wait(self, mirror: Mirror) -> None:
        self.update(mirror)

    def close(self) -> None:
        self.closed = True


@pytest.fixture(params=["left out", "curtain", "nobody helps"])
def s(d, request, monkeypatch):
    """d with pictures. `left out`: Windows 11. `curtain`: Windows 10 with our ui. `nobody helps`: the same, and our ui does not answer."""
    sight = Sight()
    way = type("Way", (Source,), {"name": "way", "sight": sight, "leaves_out": request.param == "left out", "trouble": []})
    monkeypatch.setattr(eye_.Eye, "ways", [way])
    monkeypatch.setattr(eye_, "_eyes", {})
    monkeypatch.setattr(eye_, "desktop_is_ours", lambda: True)
    d.w.monitors = {0x111: (0, 0, W, H, 96)}
    d.w.desk = (0, 0, W, H)
    d.screen.use(Monitor(0, 0, 0, W, H, 1.0))
    d.program()
    d.w.cursor = (150, 90)
    sight.sheet = d.w.window(0, 0, W, H, ME, ex=windows.CLICK_THROUGH | windows.TOOL, style=0x80000000)
    sight.bar = d.w.window(50, 0, 90, 60, ME, ex=windows.TOOL, style=0x80000000, region=[(10, 0, 60, 12), (12, 12, 56, 8)])
    sight.shown = {sight.bar, sight.sheet}
    d.own.set([], [sight.bar], sight.sheet)

    class Cord:
        def pull(self, kinds: int, out: bool) -> bool:
            for kind, w in ((curtain.BAR, sight.bar), (curtain.DRAWINGS, sight.sheet)):
                if kinds & kind:
                    sight.affinity.setdefault(w, time.perf_counter()) if out else sight.affinity.pop(w, None)
            return True
    monkeypatch.setattr(screen, "cord_of", lambda bar: Cord() if request.param == "curtain" else None)
    d.sight, d.kind, d.way = sight, request.param, way
    return d


def test_a_picture_for_the_ai(s):
    """As service.py takes it: without the bar, with the drawings; and what is compared later knows where these are."""
    picture = s.screen.grab()
    places = s.screen.without(s.own, picture, 1.0)
    drawn = s.screen.with_drawings(s.own) if not s.screen.sees_us else picture
    assert s.screen.sees_us == (s.kind != "left out")
    assert not (drawn == BAR).any() and (drawn[INK_AT] == INK).all()
    under = drawn[BAR_AT]
    assert (under == PAPER).all()
    hidden = s.screen.hidden(s.own, places[0]) if places else np.zeros((H // 2, W // 2), bool)
    if s.kind == "left out":
        assert (picture == PAPER).all() and not places
    elif s.kind == "curtain":
        assert hidden[30:40, 20:30].all() and hidden.sum() == 100           # our drawings, and nothing else
    else:
        assert hidden[0:10, 30:60].all() and hidden[45, 75]                 # the bar, and the arrow at the mouse


def test_the_place_of_a_click(s):
    s.screen.without(s.own, s.screen.grab(), 1.0)
    rect = (0, 0, W, 30)
    part, hidden = s.screen.part(rect), s.screen.hidden(s.own, rect)
    assert part.shape == (30, W) and hidden.shape == (15, W // 2)
    assert (np.repeat(np.repeat(~hidden, 2, 0), 2, 1) <= (part == PAPER)).all()        # whatever is not hidden is what the program shows
    assert hidden.any() == (s.kind == "nobody helps")
    s.sight.paper[5:15, 5:15] = MOVED
    began = time.perf_counter()
    assert (s.screen.part(rect)[5:15, 5:15] == MOVED).all()
    assert time.perf_counter() - began < 0.05 * SLOW                   # the second look needs no waiting: they are away still
    s.screen.without(s.own, picture := s.screen.grab(), 1.0)
    drawn = s.screen.with_drawings(s.own) if s.kind == "left out" else picture
    assert (drawn[INK_AT] == INK).all()                         # and they are back for the next picture


def test_a_zoomed_part_is_without_our_drawings(s):
    picture = s.screen.grab()
    s.screen.without(s.own, picture, 1.0)
    part = picture[50:90, 30:70].copy()
    s.screen.without_drawings(s.own, picture, part, (30, 50, 40, 40))
    assert (part == PAPER).all() or s.kind == "nobody helps"


def test_the_phone_sees_all_of_it(s):
    s.screen.without(s.own, s.screen.grab(), 1.0)
    time.sleep(0.05)
    seen = screen.Screen(with_us=True).grab()
    assert (seen[BAR_AT] == BAR).all() and (seen[INK_AT] == INK).all()


def test_nothing_of_ours_is_there(s):
    s.sight.shown = set()
    for w in (s.sight.bar, s.sight.sheet):
        s.w.windows[w]["hidden"] = True
    began = time.perf_counter()
    picture = s.screen.grab()
    assert s.screen.without(s.own, picture, 1.0) == [] and s.screen.with_drawings(s.own) is None
    assert (s.screen.part((0, 0, W, 30)) == PAPER).all() and time.perf_counter() - began < 0.05 * SLOW


def test_our_windows_come_out_black(s):
    """Seen on Server 2022 with one that had been hidden before."""
    s.sight.blackens = True
    picture = s.screen.grab()
    s.screen.without(s.own, picture, 1.0)
    assert not (picture == 0xFF000000).any() and not (picture == BAR).any()


def test_a_way_that_breaks_off_and_one_that_never_works(s, monkeypatch):
    worse = type("Worse", (s.way,), {"name": "worse", "trouble": []})
    never = type("Never", (s.way,), {"name": "never", "trouble": [Refused("not on this Windows")] * 9})
    monkeypatch.setattr(eye_.Eye, "ways", [never, s.way, worse])
    s.way.trouble = [Lost("the resolution changes")]
    s.screen.grab()
    eye = eye_.eye(0x111)
    assert eye.way == "worse" and len(never.trouble) == 8
    eye._again["way"] = (0.0, 1.0)
    eye._better_at = 0.0
    s.screen.grab()
    assert eye.way == "way" and len(never.trouble) == 8         # back to the better one, and the other is not asked again


def test_another_resolution_and_no_monitor(s):
    s.screen.grab()
    s.sight.paper = np.full((60, 80), MOVED, np.uint32)
    s.sight.shown = set()
    s.w.monitors[0x111] = (0, 0, 80, 60, 96)
    assert s.screen.grab().shape == (60, 80) and s.screen.size() == (80, 60)
    s.w.monitors.clear()
    with pytest.raises(OSError):
        s.screen.grab()


def test_several_threads_have_pictures_of_their_own(s):
    wrong = []

    def look(n: int) -> None:
        mine = screen.Screen()
        for i in range(30):
            picture = mine.grab()
            before = picture.copy()
            time.sleep(0.0005 * n)
            if not np.array_equal(picture, before):
                wrong.append(n)
    threads = [threading.Thread(target=look, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for i in range(20):
        s.sight.paper[i, :] = 0xFF000000 + i
        time.sleep(0.002)
    for t in threads:
        t.join()
    assert not wrong


# ------------------------------------------------------------------ the curtain in our ui


def test_the_curtain_opens_by_itself(d, monkeypatch):
    """Whatever happens to the driver, the bar does not stay invisible to others."""
    bar, sheet = d.w.window(0, 0, 10, 10), d.w.window(0, 0, 10, 10)
    now, timers = {bar: 0, sheet: 0}, set()
    for name, f in {"GetWindowDisplayAffinity": lambda w, p: bool(setattr(p._obj, "value", now[w])) or 1,
                    "SetWindowDisplayAffinity": lambda w, a: now.update({w: a}) or 1,
                    "SetTimer": lambda w, n, ms, f: timers.add(ms) or 1, "KillTimer": lambda w, n: timers.clear() or 1}.items():
        monkeypatch.setitem(vars(curtain.user32), name, f)
    c = curtain.Curtain(lambda kind: [bar] if kind == curtain.BAR else [sheet])
    assert c._message(1, curtain.WM_DRAW, curtain.BAR | curtain.DRAWINGS, 1) == curtain.ALIVE and set(now.values()) == {0x11} and timers == {600}
    c._message(1, curtain.WM_DRAW, curtain.DRAWINGS, 0)
    assert now == {bar: 0x11, sheet: 0} and timers               # the bar is still away, so the clock goes on
    c._message(1, curtain.WM_TIMER, 1, 0)
    assert set(now.values()) == {0} and not timers


# ------------------------------------------------------------------ windows


def test_which_windows_a_person_would_call_so(d, monkeypatch):
    monkeypatch.setattr(screen.programs, "called", lambda h: ("Some program", ("", "")))
    frameless = d.w.window(0, 0, 300, 300, style=windows.THICK_FRAME | windows.SYSTEM_MENU, title="Qt")
    main = d.w.window(100, 100, 400, 300, title="Letter")
    dialog = d.w.window(150, 150, 100, 100, title="Save?", owner=main)
    d.w.window(0, 0, 50, 50, kind="#32768", title="", style=0x80000000)                 # a menu
    d.w.window(0, 0, 50, 50, kind="Xaml_WindowedPopupClass", title="Popup", style=0x80000000)
    d.w.window(0, 0, 50, 50, kind="tooltips_class32", title="", style=0x80000000, ex=windows.TOOL)
    d.w.window(0, 1040, 1920, 40, kind="Shell_TrayWnd", title="", style=0x94000000)
    d.w.window(0, 0, 1920, 1080, title="On another desktop", cloaked=2)
    d.w.window(0, 0, 1920, 1080, kind="Progman", title="Program Manager", style=0x96000000)
    nameless = d.w.window(500, 500, 300, 300, title="")
    small = d.w.window(500, 500, 300, 300, title="Put away", small=True)
    assert d.screen.clients() == [small, nameless, dialog, main, frameless]
    assert [w.title for w in d.screen.windows()] == ["Put away", "", "Save?", "Letter", "Qt"]
    assert not d.screen.is_shown(small) and d.screen.is_shown(main) and d.screen.describe(main).rect == (100, 100, 400, 300)
    assert d.screen.describe(12345) is None


def test_who_has_the_keyboard(d):
    main = d.w.window(100, 100, 400, 300)
    for front, active in ((main, main), (d.w.window(0, 0, 50, 50, kind="ComboLBox", title="", style=0x80000000, owner=main), main),
                          (d.w.window(0, 0, 600, 600, kind="Windows.UI.Core.CoreWindow", title="Start"), 0),
                          (d.w.window(0, 0, 9, 9, kind="Shell_TrayWnd"), 0), (0, 0)):
        d.w.front = front
        assert d.screen.active() == active and d.screen.gets_keys({front}) and not d.screen.gets_keys({1})
    d.w.front = d.w.window(0, 0, 600, 600, kind="XamlExplorerHostIslandWindow", title="Task View")
    assert desktop.system.overview_is_open()


def test_what_a_click_reaches(d):
    d.w.window(0, 0, 1920, 1080, kind="Progman", title="Program Manager")
    main = d.w.window(100, 100, 400, 300)
    menu = d.w.window(120, 120, 50, 90, kind="#32768", title="", style=0x80000000)
    sheet = d.w.window(0, 0, 1920, 1080, ME, ex=windows.CLICK_THROUGH | windows.TOOL)
    bar = d.w.window(1000, 0, 300, 200, ME, ex=windows.TOOL, style=0x80000000, region=[(20, 0, 100, 40)])
    assert d.screen.shape(bar) == [(1020, 0, 100, 40)] and d.screen.shape(sheet) == []
    assert d.screen.top_at(130, 130) == menu and d.screen.client_at(130, 130) == 0
    assert d.screen.top_at(400, 300) == main == d.screen.client_at(400, 300) and d.screen.top_at(900, 900) == 0
    assert d.screen.top_at(130, 130, {menu}) == main
    assert d.screen.closed_by(490, 105, 1.0) == main and d.screen.closed_by(300, 105, 1.0) == 0
    d.w.levels[3000] = HIGH
    assert not d.screen.reachable(d.w.window(0, 0, 9, 9, 3000))


def test_monitors(d):
    d.w.monitors = {0x222: (-1280, 40, 1280, 1024, 96), 0x111: (0, 0, 3840, 2160, 144)}
    main, second = d.screen.monitors()
    assert (main.id, main.scale, second.id, second.x) == (0x111, 1.5, 0x222, -1280)
    d.screen.use(second)
    w = d.w.window(-1000, 140, 300, 200)
    assert d.screen.size() == (1280, 1024) and d.screen.top_at(300, 150) == w and d.screen.shape(w) == [(273, 100, 314, 207)]
    d.w.monitors = {0x111: (0, 0, 3840, 2160, 144)}
    assert d.screen.monitors()[0].id == 0


# ------------------------------------------------------------------ from the graphics card


def test_places_of_a_turned_monitor_and_what_is_copied():
    assert gpu._clean([(0, 0, 10, 10), (5, 5, 5, 9), (-5, 90, 30, 200)], 100, 100) == [(0, 0, 10, 10), (0, 90, 30, 100)]
    assert gpu._clean([(0, 0, 100, 90)], 100, 100) is None      # nearly all of it: one copy is quicker
    frame = np.arange(6 * 4, dtype=np.uint32).reshape(4, 6)
    for turned in range(4):
        upright = np.zeros((4, 6) if turned % 2 == 0 else (6, 4), np.uint32)
        np.rot90(upright, turned)[:] = frame
        l, t, r, b = gpu._turned((1, 2, 3, 4), turned, 6, 4)
        assert sorted(upright[t:b, l:r].ravel()) == sorted(frame[2:4, 1:3].ravel())


def test_colours_of_hdr():
    red, green, blue = gpu._tables(2.5)
    of = lambda v: int(np.float16(v).view(np.uint16))
    assert red[of(2.5)] | green[of(2.5)] | blue[of(2.5)] == 0xFFFFFFFF and red[of(9)] == red[of(2.5)] and blue[of(0)] == blue[of(-1)] == 0
    assert abs(int(blue[of(2.5 * 0.2140)]) - 127) <= 1          # half as bright to the eye


def test_the_log_of_changes():
    m = Mirror(8, 8)
    m.changed([(0, 0, 2, 2)], 0)
    m.changed([(4, 4, 6, 6)], 0)
    assert m.since(2) == [] and m.since(1) == [(4, 4, 6, 6)] and m.since(0) == [(0, 0, 2, 2), (4, 4, 6, 6)]
    m.changed(None, 0)
    assert m.since(1) is None


def test_a_store_program_is_not_there_while_its_frame_shows_an_icon(monkeypatch):
    """The program moves into the frame at the moment at which its picture goes (Calculator and Settings, seen on all three Windows)."""
    whose = {1: 50}
    for name, does in dict(is_shown=lambda h: True, visible_rect=lambda h: (0, 0, W, H), class_of=lambda h: "ApplicationFrameWindow", process_of=lambda h: 50,
                           program_of=whose.get).items():
        monkeypatch.setattr(windows, name, does)
    s = screen.Screen.__new__(screen.Screen)
    monkeypatch.setattr(s, "_here", lambda r: r)
    icon = np.full((H, W), PAPER, np.uint32)
    icon[40:60, 80:100] = INK
    assert not s.shows(1, icon, 1.0)
    whose[1] = 77
    assert s.shows(1, icon, 1.0)
