"""Several monitors on a real (virtual) X server: xrandr divides its screen into two, as the driver sees it. GNOME goes on seeing one."""
import asyncio
import io
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import pytest_asyncio
from PIL import Image

from khubin.driver.linux import monitors
from khubin.driver.system import Monitor

from .rig import PROJECT
from .test_mouse_keyboard import fresh
from .test_person_and_pictures import watch

HERE = Path(__file__).parent


# ------------------------------------------------------------------ without a screen


class Root:
    """Stands for a connection that only knows its properties."""
    root = 1

    def __init__(self, **properties):
        self._properties = properties

    def numbers(self, window, name):
        return self._properties.get(name, [])


@pytest.fixture
def in_use(monkeypatch):
    return lambda *m: monkeypatch.setattr(monitors, "_used", Monitor(*m, 2.0) if m else None)


def test_the_free_area_is_that_of_the_monitor_in_use(in_use):
    """What GNOME says about all of them together knows nothing of a dock between two monitors."""
    d = Root(_NET_WORKAREA=[132, 64, 5628, 2096], _NET_CURRENT_DESKTOP=[1], _GTK_WORKAREAS_D1=[0, 64, 1920, 1016, 2052, 0, 3708, 2160], _GTK_WORKAREAS_D0=[1, 2, 3, 4])
    in_use()
    assert monitors.free_area(d) == [132, 64, 5628, 2096]
    in_use(0, 0, 0, 5760, 2160)
    assert monitors.free_area(d) == [132, 64, 5628, 2096]
    in_use(7, 1920, 0, 3840, 2160)
    assert monitors.free_area(d) == [132, 0, 3708, 2160]
    in_use(8, 0, 0, 1920, 1080)
    assert monitors.free_area(d) == [0, 64, 1920, 1016]
    assert monitors.free_area(Root()) == []


# ------------------------------------------------------------------ on a virtual desktop


def desk(test):
    return pytest.mark.desk(pytest.mark.asyncio(loop_scope="session")(test))


async def xrandr(rig, *args):
    r = await asyncio.to_thread(rig.desk.run, ["xrandr", *args])
    assert r.returncode == 0, r.stderr


async def place(rig, page, x, y, w, h):
    """Put Chrome there, in root px, and learn where the page is."""
    chrome = next(v["id"] for v in rig.desk.probe("windows") if v["app"] == "Google-chrome")
    rig.desk.probe("window", "place", chrome, x, y, w, h)
    await asyncio.sleep(0.8)
    n = len(page.of("ready"))
    page.run("place()")
    p = (await page.until(lambda: len(page.of("ready")) > n and page.of("ready")))[-1]
    rig.place = {**p, "sx": x / p["dpr"], "sy": y / p["dpr"], "oh": h / p["dpr"]}               # Chrome counts the shadow around its window as well
    return chrome


@pytest_asyncio.fixture(loop_scope="session")
async def two(rig, page):
    """The screen of the desk as two monitors beside each other, the page on the right one."""
    await fresh(rig, page)
    await xrandr(rig, "--setmonitor", "left", "1920/500x2160/560+0+0", "screen")
    await xrandr(rig, "--setmonitor", "right", "1920/500x2160/560+1920+0", "none")
    chrome = await place(rig, page, 1960, 200, 1800, 1500)
    rig.desk.probe("window", "front", chrome)
    await asyncio.sleep(0.4)
    await fresh(rig, page)
    try:
        yield chrome
    finally:
        for name in ("left", "right"):
            await xrandr(rig, "--delmonitor", name)
        rig.desk.probe("window", "place", chrome, 200, 100, 2000, 1500)
        await maximise(rig, chrome)
        n = len(page.of("ready"))
        page.run("place()")
        rig.place = (await page.until(lambda: len(page.of("ready")) > n and page.of("ready")))[-1]
        assert (await rig.look())["where"] == {"id": 0, "x": 0, "y": 0, "w": 3840, "h": 2160, "scale": 2.0} and rig.frame["size"] == [1456, 819]


async def maximise(rig, window):
    code = "import sys; sys.path.insert(0, sys.argv[2]); from khubin.driver.linux.x11 import Display; d = Display(); d.message(int(sys.argv[1]), '_NET_WM_STATE', 1, d.atom('_NET_WM_STATE_MAXIMIZED_VERT'), d.atom('_NET_WM_STATE_MAXIMIZED_HORZ'), 2)"
    r = await asyncio.to_thread(rig.desk.run, [sys.executable, "-c", code, window, PROJECT])
    assert r.returncode == 0, r.stderr
    await asyncio.sleep(0.8)


def at(rig, css_x, css_y):
    """A place on the page in the pixels of a picture of the right monitor."""
    whole = rig.at(css_x, css_y)
    return {"x": round(whole["x"] - rig.frame["where"]["x"] / rig.frame["k"]), "y": whole["y"]}


@desk
async def test_the_picture_is_that_of_the_monitor_with_the_program_in_front(rig, page, two):
    f = await rig.look()
    im = Image.open(io.BytesIO(f.data))
    assert {k: f["where"][k] for k in "xywh"} == {"x": 1920, "y": 0, "w": 1920, "h": 2160} and f["where"]["id"] and im.size == tuple(f["size"]) == (728, 819)
    blue = at(rig, 85, 370)
    r, g, b = im.convert("RGB").getpixel((blue["x"], blue["y"]))
    assert abs(r - 0x33) < 25 and abs(g - 0x99) < 25 and abs(b - 0xCC) < 25
    assert f["active"]["app"] == "Google-chrome" and abs(f["active"]["rect"][0] * f["k"] - 40) < 4 and [w["app"] for w in f["windows"]][:1] == ["Google-chrome"]


@desk
async def test_mouse_wheel_and_drag_find_their_places_there(rig, page, two):
    for verb in ("click", "double"):
        await rig.act(verb, **at(rig, 248, 48))
    await page.until(lambda: len(page.of("click")) >= 3)
    assert {e["id"] for e in page.of("click")} == {"b"}
    mouse = (await rig.driver.call("look", elements=False))["pointer"]
    assert abs(mouse[0] - at(rig, 248, 48)["x"]) <= 1
    await rig.look()
    to = at(rig, 390, 390)
    await rig.act("drag", **at(rig, 85, 370), x2=to["x"], y2=to["y"])
    d = (await page.until(lambda: page.of("dropped")))[0]
    assert abs(d["x"] - 345) <= 3 and abs(d["y"] - 360) <= 3
    await rig.act("scroll", direction="down", n=5)
    await page.until(lambda: page.of("scroll") and page.of("scroll")[-1]["y"] > 200)


@desk
async def test_what_has_changed_there_is_noticed(rig, page, two):
    await rig.show(page, "a.textContent='Follow'")
    await rig.look()
    await rig.show(page, "a.textContent='Delete all'")
    await rig.fails("stale", rig.act("click", **at(rig, 100, 60)))
    await rig.show(page, "a.textContent='Alpha'")
    await rig.look()
    await rig.act("click", **at(rig, 100, 60))
    await page.until(lambda: page.of("click"))


@desk
async def test_our_own_hands_and_those_of_the_person(rig, page, two):
    whole = rig.at
    rig.at = lambda x, y: {**whole(x, y), "x": round(whole(x, y)["x"] - rig.frame["where"]["x"] / rig.frame["k"])}          # for `watch`
    try:
        assert await watch(rig, seconds=2) == ""
        assert await watch(rig, "sleep:400", *["move:9,3", "sleep:8"] * 8) == "person"
        await rig.new_gen()
        assert await watch(rig, "sleep:400", "goto:300,1900") == "person"          # on the other monitor
        await rig.new_gen()
    finally:
        del rig.at


@desk
async def test_a_picture_of_the_other_monitor_is_out_of_date(rig, page, two):
    f = await rig.look()
    await asyncio.to_thread(rig.person("goto:500,900").wait)
    code = "import gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk; w=Gtk.Window(title='Left'); w.set_default_size(500,300); w.add(Gtk.Label(label='hello')); w.show_all(); w.move(100,150); Gtk.main()"
    rig.desk.spawn(["python3", "-c", code])
    try:
        for _ in range(80):
            await asyncio.sleep(0.1)
            if (await rig.look())["where"]["x"] == 0:
                break
        assert rig.frame["active"]["title"] == "Left" and "Google-chrome" not in [w["app"] for w in rig.frame["windows"]] and (await rig.driver.call("where"))["x"] == 0
        rig.frame = f
        await rig.fails("stale", rig.act("click", check=False, **at(rig, 100, 60)))
        await rig.fails("stale", rig.driver.call("zoom", frame=f["frame"], rect=[5, 5, 90, 50]))
        await rig.look()
    finally:
        await rig.act("key", text="alt+f4")
        await rig.driver.call("settle", gen=rig.gen, after="key", final=True, timeout=15)
    assert not page.of("click") and (await rig.look())["where"]["x"] == 1920


@desk
async def test_below_our_bar_and_without_it_in_the_picture(rig, page, two):
    clean = np.asarray(Image.open(io.BytesIO((await rig.look()).data)).convert("L")).astype(int)
    p = rig.place
    x, y = round(p["sx"] + 300), round(p["sy"] + p["oh"] - p["h"] + 30)             # over the button Gamma, in css px of the whole
    bar = subprocess.Popen(rig.desk.command([sys.executable, str(HERE / "fakebar.py"), str(x), str(y), "260", "300"]), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    try:
        xid = json.loads(await asyncio.to_thread(bar.stdout.readline))["bar"]
        await asyncio.sleep(0.6)
        covered = np.asarray(Image.open(io.BytesIO((await rig.look()).data)).convert("L")).astype(int)
        rig.driver.cast("own", windows=[xid], bar=[xid], overlay=None)
        await rig.new_gen()
        await rig.driver.call("give_back")
        await asyncio.sleep(0.4)
        seen = np.asarray(Image.open(io.BytesIO((await rig.look()).data)).convert("L")).astype(int)
        spot = at(rig, 400, 60)
        box = np.s_[spot["y"] - 8:spot["y"] + 8, spot["x"] - 25:spot["x"] + 25]
        assert covered[box].mean() < 120 < seen[box].mean() and np.abs(seen[box] - clean[box]).mean() < 12
        page.events.clear()
        await rig.act("click", **spot)
        assert (await page.until(lambda: page.of("click")))[0]["id"] == "c"
        z = await rig.driver.call("zoom", frame=rig.frame["frame"], rect=[spot["x"] - 25, spot["y"] - 8, 50, 16])
        assert np.asarray(Image.open(io.BytesIO(z.data)).convert("L")).mean() > 120
    finally:
        rig.driver.cast("own", windows=[], bar=[], overlay=None)
        bar.kill()
        rig.desk.end([pid for pid, _ in rig.desk.processes() if "fakebar" in Path(f"/proc/{pid}/cmdline").read_text()])
        await asyncio.sleep(0.4)


@desk
async def test_the_live_picture_and_the_waiting_are_about_that_monitor(rig, page, two):
    rig.events.clear()
    await rig.driver.call("stream", on=True, fps=10, max=[1920, 1080], q=70)
    await asyncio.sleep(0.6)
    await rig.driver.call("stream", on=False)
    assert rig.of("frame")[-1]["size"] == [960, 1080]
    page.run("a.onclick=()=>{let n=0;const f=()=>{late.innerHTML+='<p>line '+(++n)+'</p>';if(n<6)setTimeout(f,120)};setTimeout(f,150)};1")
    await rig.act("click", **at(rig, 100, 60))
    r = await rig.driver.call("settle", gen=rig.gen, after="click", final=True, timeout=15)
    page.run("a.onclick=null;'lines '+late.children.length")
    assert r["settled"] and r["changed"] and (await page.until(lambda: [e for e in page.of("did") if e["r"].startswith("lines")]))[0]["r"] == "lines 6"
