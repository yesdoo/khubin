"""The person among our own input, our bar that must not be seen, and pictures that must not be out of date."""
import asyncio
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from .rig import PROJECT
from .test_mouse_keyboard import fresh

pytestmark = [pytest.mark.desk, pytest.mark.asyncio(loop_scope="session")]
ESC, SUPER, J, A = 9, 133, 44, 38


async def busy(rig, seconds=1.6):
    """Keep our own hands moving, like the AI at work."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        await rig.act("move", **rig.at(100, 500), speed="normal")
        await rig.act("move", **rig.at(700, 620), speed="normal")


async def watch(rig, *what, seconds=1.6, arm=True):
    """The AI at work while the person does something. Returns what stopped the work, "" if nothing did."""
    rig.events.clear()
    rig.driver.cast("arm", on=arm)
    p = rig.person(*what) if what else None
    try:
        await busy(rig, seconds)
        return ""
    except Exception as e:
        return e.code
    finally:
        rig.driver.cast("arm", on=False)
        if p:
            await asyncio.to_thread(p.wait)
        await asyncio.sleep(0.1)


async def test_our_own_movements_are_never_taken_for_the_person(rig, page):
    await fresh(rig, page)
    assert await watch(rig, seconds=4) == ""
    await rig.act("click", **rig.at(200, 138))
    rig.driver.cast("arm", on=True)
    await rig.act("type", text="abc ภาษาไทย 你好 " * 10)
    await rig.act("key", text="ctrl+a")
    await rig.act("scroll", **rig.at(200, 600), direction="down", n=10)
    await rig.act("move", x=-1, y=-1)
    await rig.act("move", x=1456, y=819)
    rig.driver.cast("arm", on=False)
    await asyncio.sleep(0.3)
    assert not rig.of("takeover") and not rig.of("esc2")


@pytest.mark.parametrize("what,kind", [(["sleep:500"] + ["move:9,3", "sleep:8"] * 8, "move"), (["sleep:500", f"press:{A}"], "key"),
                                       (["sleep:500", "button:2"], "button"), (["sleep:500", "button:5"], "scroll"), (["sleep:500", "goto:300,1900"], "move")])
async def test_the_person_wins(rig, page, what, kind):
    await fresh(rig, page)
    assert await watch(rig, *what) == "person"
    assert [p["kind"] for p in rig.of("takeover")] == [kind]
    await rig.new_gen()
    await rig.act("move", **rig.at(300, 300))           # a new generation may act again


async def test_while_the_ai_thinks_they_may_move_the_mouse_but_a_click_is_theirs(rig, page):
    await fresh(rig, page)
    rig.events.clear()
    rig.driver.cast("arm", on=True, moves=False)
    await asyncio.to_thread(rig.person("move:200,90", "sleep:60", "move:-90,40", "sleep:60").wait)
    await asyncio.sleep(0.1)
    assert not rig.of("takeover")
    await rig.act("move", **rig.at(300, 300))
    await asyncio.to_thread(rig.person("button:1").wait)
    await asyncio.sleep(0.1)
    assert [p["kind"] for p in rig.of("takeover")] == ["button"]
    await rig.fails("person", rig.act("type", text="into the wrong window"))
    await rig.new_gen()


async def test_keys_of_the_person_are_counted_for_each_window(rig, page):
    await fresh(rig, page)
    rig.driver.cast("arm", on=False)
    before = await rig.driver.call("focused")
    await rig.act("type", text="ours")
    assert (await rig.driver.call("focused"))["typed"] == before["typed"]
    await asyncio.to_thread(rig.person(f"press:{A}", f"press:{A}").wait)
    await asyncio.sleep(0.3)
    after = await rig.driver.call("focused")
    assert after["typed"] == before["typed"] + 2 and after["xid"] == before["xid"]


async def test_a_tremor_is_not_a_takeover(rig, page):
    await fresh(rig, page)
    assert await watch(rig, "sleep:400", "move:1,0", "sleep:500", "move:0,1", "sleep:500", "move:1,1") == ""


async def test_more_of_the_same_is_reported_after_a_takeover_until_armed_again(rig, page):
    await fresh(rig, page)
    await watch(rig, "sleep:400", *["move:20,0", "sleep:60"] * 20)
    assert len(rig.of("takeover")) == 1 and 2 <= len(rig.of("person")) <= 8


async def test_esc_twice_stops_even_when_not_armed(rig, page):
    await fresh(rig, page)
    assert await watch(rig, "sleep:400", f"press:{ESC}", "sleep:200", f"press:{ESC}", arm=False) == "person"
    assert len(rig.of("esc2")) == 1
    await rig.new_gen()
    await watch(rig, "sleep:100", f"press:{ESC}", "sleep:1200", f"press:{ESC}", arm=False)
    assert not rig.of("esc2")


WATCHER = """
import time
from khubin.driver.linux import system, watch
from khubin.driver.own import Own
from khubin.driver.person import Person
from khubin.driver.stop import Stop
read, times = watch.Keymap, []
def keymap(d):
    times.append(1)
    if len(times) == 2:
        raise RuntimeError("the X server does not tell its keyboard layout")
    return read(d)
watch.Keymap = keymap
person = Person(system.Screen(), Stop(), Own(), 2.0, lambda event, **p: print(event, flush=True))
watch.Watch(person, Own(), lambda: None).start()
time.sleep(0.5)
print("watching", flush=True)
time.sleep(5)
"""


async def test_esc_twice_still_stops_when_the_keyboard_could_not_be_read_once(rig, page):
    """A remote desktop plugs in a keyboard of its own, and at that moment something goes wrong. The thread that notices the
    person had come to its end, for good."""
    await fresh(rig, page)
    p = subprocess.Popen(rig.desk.command([sys.executable, "-c", WATCHER], {"PYTHONPATH": str(PROJECT), "PYTHONDONTWRITEBYTECODE": "1"}), stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True)
    assert (await asyncio.to_thread(p.stdout.readline)).strip() == "watching"
    await asyncio.to_thread(rig.desk.run, ["setxkbmap", "-layout", "us,th"])
    await asyncio.sleep(0.5)
    await asyncio.to_thread(rig.person(f"press:{ESC}", "sleep:200", f"press:{ESC}").wait)
    said = (await asyncio.to_thread(p.communicate))[0].split()
    await rig.new_gen()
    assert "esc2" in said


async def test_our_own_esc_does_not_count(rig, page):
    await fresh(rig, page)
    rig.events.clear()
    for _ in range(4):
        await rig.act("key", text="escape")
    await asyncio.sleep(0.2)
    assert not rig.of("esc2")


async def test_the_shortcut(rig, page):
    await fresh(rig, page)
    await rig.driver.call("hotkey", open="super+j")
    await rig.act("click", **rig.at(200, 138))
    rig.events.clear()
    for _ in range(2):
        await asyncio.to_thread(rig.person(f"down:{SUPER}", "sleep:30", f"press:{J}", "sleep:30", f"up:{SUPER}").wait)
        await asyncio.sleep(0.2)
    assert len(rig.of("hotkey")) == 2 and page.value("t") == ""         # and it typed no j
    await rig.fails("bad", rig.driver.call("hotkey", open="j"))
    await rig.fails("bad", rig.driver.call("hotkey", open="super+nothing"))


async def test_clicks_of_the_person_are_reported_when_asked_for(rig, page):
    f = await fresh(rig, page)
    rig.events.clear()
    rig.driver.cast("watch", clicks=True, changes=False)
    at = rig.at(100, 60)
    await asyncio.to_thread(rig.person(f"goto:{round(at['x'] * f['k'])},{round(at['y'] * f['k'])}", "sleep:50", "button:1").wait)
    await asyncio.sleep(0.2)
    rig.driver.cast("watch", clicks=False, changes=False)
    got, = rig.of("person_click")
    assert abs(got["x"] - at["x"]) <= 1 and abs(got["y"] - at["y"]) <= 1 and got["button"] == 1


# ------------------------------------------------------------------ pictures


async def test_a_look(rig, page):
    f = await fresh(rig, page)
    im = Image.open(io.BytesIO(f.data))
    assert im.size == (1456, 819) == tuple(f["size"]) and f["active"]["app"] == "Google-chrome" and "driver test" in f["active"]["title"]
    assert sum(f["ms"][k] for k in ("grab", "under", "shrink", "encode")) < 120
    at = rig.at(85, 370)
    r, g, b = im.convert("RGB").getpixel((at["x"], at["y"]))
    assert abs(r - 0x33) < 25 and abs(g - 0x99) < 25 and abs(b - 0xCC) < 25     # the blue box is blue, and where we think


async def test_enlarging_a_part(rig, page):
    f = await fresh(rig, page)
    at = rig.at(40, 40)
    z = await rig.driver.call("zoom", frame=f["frame"], rect=[at["x"], at["y"], 100, 50], max=[1280, 800])
    im = Image.open(io.BytesIO(z.data))
    assert im.size == tuple(z["size"]) and im.width > 250 and z["k"] < f["k"]
    page.events.clear()                                  # a point in the enlarged picture can be clicked as well
    rig.frame = z
    await rig.act("click", x=round(30 * f["k"] / z["k"]), y=round(8 * f["k"] / z["k"]))
    await page.until(lambda: page.of("click"))
    assert page.of("click")[0]["id"] == "a"


@pytest.fixture
async def bar(rig, page):
    """Our bar over the middle of the page's top."""
    p = subprocess.Popen(rig.desk.command([sys.executable, str(Path(__file__).with_name("fakebar.py")), "340", "150", "420", "300"]), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         text=True, bufsize=1)
    lines = []
    lines.append(json.loads(await asyncio.to_thread(p.stdout.readline)))
    import threading
    threading.Thread(target=lambda: [lines.append(json.loads(x)) for x in p.stdout], daemon=True).start()
    rig.driver.cast("own", windows=[lines[0]["bar"]], bar=[lines[0]["bar"]], overlay=None)
    lines[0]["new words"] = lambda: p.stdin.write("\n")
    await asyncio.sleep(0.8)
    yield lines
    rig.driver.cast("own", windows=[], bar=[], overlay=None)
    p.kill()
    rig.desk.end([pid for pid, comm in rig.desk.processes() if "fakebar" in Path(f"/proc/{pid}/cmdline").read_text()])
    await asyncio.sleep(0.4)


async def test_our_bar_is_neither_seen_nor_clicked(rig, page, bar):
    without = Image.open(io.BytesIO((await fresh(rig, page)).data)).convert("L")
    assert rig.frame["active"]["app"] == "Google-chrome" and all("bar" != w["title"] for w in rig.frame["windows"])
    rig.driver.cast("own", windows=[], bar=[], overlay=None)
    seen = Image.open(io.BytesIO((await rig.look()).data)).convert("L")
    rig.driver.cast("own", windows=[bar[0]["bar"]], bar=[bar[0]["bar"]], overlay=None)
    spot = rig.at(400, 60)                                # button Gamma lies under the bar
    box = (spot["x"] - 30, spot["y"] - 10, spot["x"] + 30, spot["y"] + 10)
    assert np.asarray(seen.crop(box)).mean() < 120 < np.asarray(without.crop(box)).mean()
    page.events.clear()
    await rig.look()
    await rig.act("click", **spot)
    await page.until(lambda: page.of("click"))
    assert page.of("click")[0]["id"] == "c" and not any("clicked" in x for x in bar)


async def test_a_click_below_our_bar_reaches_a_window_that_is_not_in_front(rig, page, bar):
    """GNOME keeps a click on a window without the keyboard until it has given it the keyboard, and only then lets it go on. By that
    time our bar was in its place again and got the click: while the bar had the keyboard, 12 of 12 came to nothing and counted as
    done. Here the words in the bar change all the while, and with them what takes the mouse."""
    f = await fresh(rig, page)
    at, to = rig.at(520, 62), rig.at(600, 500)
    x, y = round(at["x"] * f["k"]), round(at["y"] * f["k"])
    for verb, more in (("click", {}), ("double", {}), ("click", {}), ("drag", {"x2": to["x"], "y2": to["y"]})):
        await asyncio.to_thread(rig.person(f"goto:{x},{y}", "sleep:50", "button:1", "sleep:300").wait)      # they click into the bar's field
        assert next(w["id"] for w in rig.desk.probe("windows") if w["active"]) == bar[0]["bar"]
        page.events.clear()
        bar[1:] = [line for line in bar[1:] if "clicked" not in line]
        await rig.new_gen()
        await rig.look()
        step = asyncio.create_task(rig.act(verb, **rig.at(400, 60), **more))
        while not step.done():
            bar[0]["new words"]()
            await asyncio.sleep(0.005)
        await step
        await page.until(lambda: page.of("mousedown"))
        assert page.of("mousedown")[0]["id"] == "c" and not any("clicked" in line for line in bar), verb


async def test_the_person_may_use_our_bar_without_taking_over(rig, page, bar):
    f = await fresh(rig, page)
    at = rig.at(520, 62)
    x, y = round(at["x"] * f["k"]), round(at["y"] * f["k"])
    rig.events.clear()
    rig.driver.cast("arm", on=True)
    await asyncio.to_thread(rig.person(f"goto:{x},{y}", "sleep:50", "button:1", "sleep:200", f"press:{A}", f"press:{A}").wait)
    await asyncio.sleep(0.4)
    rig.driver.cast("arm", on=False)
    assert not rig.of("takeover")
    assert any(b.get("text") == "aa" for b in bar)       # the keys went into the bar
    page.events.clear()
    await rig.new_gen()
    await rig.driver.call("give_back")
    await rig.act("key", text="ctrl+end")                # and the AI's next key goes to the program again
    await page.until(lambda: page.of("key"))


async def test_a_target_that_is_covered_or_gone_is_not_clicked(rig, page):
    await fresh(rig, page)
    page.run("menu=document.createElement('div');menu.id='menu';menu.style.cssText='display:block;left:0;top:0;width:500px;height:320px';menu.textContent='A menu';document.body.append(menu);1")
    await asyncio.sleep(0.3)
    page.events.clear()
    await rig.fails("stale", rig.act("click", **rig.at(100, 60)))
    await rig.act("click", check=False, **rig.at(100, 60))      # only the comparison held it back
    page.run("menu.remove();1")
    await asyncio.sleep(0.3)


async def test_small_changes_do_not_count_as_stale(rig, page):
    await fresh(rig, page)
    page.run("a.focus();a.style.outline='3px solid #26f';1")
    await asyncio.sleep(0.25)
    page.events.clear()
    for _ in range(3):
        await rig.act("click", **rig.at(100, 60))         # now also with the hover colour
    await page.until(lambda: len(page.of("click")) == 3)
    page.run("a.style.outline='';1")


ROWS = ("late.style.cssText='left:20px;top:460px;width:760px;height:200px;font:15px sans-serif';late.innerHTML=[%s]"
        ".map(n=>`<p style='margin:0;height:40px;line-height:40px'>${n}<button style='left:300px;height:26px'>x</button></p>`).join('')")


async def test_a_list_that_has_moved_up_by_a_row_is_noticed(rig, page):
    """Every row has the same button, so only the words beside it tell."""
    await fresh(rig, page)
    await rig.show(page, ROWS % "'Anna Berg, invoice 114','Tom Hill, lunch on Friday','Maria Lopez, holiday photos'")
    await rig.look()
    second = rig.at(330, 513)
    await rig.show(page, ROWS % "'Tom Hill, lunch on Friday','Maria Lopez, holiday photos'")
    await rig.fails("stale", rig.act("aim", **second))
    await rig.look()
    await rig.act("aim", **second)


async def test_the_same_button_can_be_pressed_again_although_it_changes_its_line(rig, page):
    await fresh(rig, page)
    await rig.show(page, "late.style.cssText='left:20px;top:460px;width:760px;height:60px;font:20px sans-serif';"
                         "late.innerHTML=\"<button id=less style='left:300px;width:34px;height:30px'>-</button><b id=many style='margin-left:360px'>30</b>\";"
                         "less.onclick=()=>{many.textContent=+many.textContent-7;say('click',{id:'less'})}")
    await rig.look()
    page.events.clear()
    for n in range(1, 4):
        await rig.act("click", **rig.at(337, 475))
        await page.until(lambda: len(page.of("click")) == n)
        await asyncio.sleep(0.2)


async def test_what_the_last_click_does_late_is_waited_for(rig, page):
    """The page ticks the box only after the picture was taken. The AI saw it empty, and would click it empty again."""
    await fresh(rig, page)
    await rig.show(page, "late.style.cssText='left:20px;top:460px;width:760px;height:60px;font:15px sans-serif';late.innerHTML='<label style=\"position:absolute;left:0;top:10px\"><input type=checkbox id=dark style=\"position:static;width:18px;height:18px\"> Dark roast</label>'")
    await rig.look()
    await rig.act("click", check=False, **rig.at(29, 482))
    await rig.show(page, "dark.checked=false")          # as it was
    await rig.look()
    await rig.show(page, "dark.checked=true")
    await rig.fails("stale", rig.act("aim", **rig.at(75, 482)))


async def test_a_page_in_the_shade_of_a_dialog_is_the_same_page(rig, page):
    await fresh(rig, page)
    await rig.show(page, "shade=document.createElement('div');shade.style.cssText='position:fixed;inset:0;background:rgba(20,25,40,.55)';document.body.append(shade)")
    await rig.look()
    await rig.show(page, "shade.remove()")
    await rig.act("aim", **rig.at(100, 60))
    await rig.act("move", **rig.at(700, 700))
    await rig.look()
    await rig.show(page, "document.body.append(shade)")             # but not when the dialog has come only now
    await rig.fails("stale", rig.act("aim", **rig.at(100, 60)))
    await rig.show(page, "shade.remove()")


async def test_a_place_known_from_before_the_window_was_covered(rig, page):
    """The AI brings a window forward and clicks where it remembers a button, all in one answer."""
    await fresh(rig, page)
    code = "import gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk; w=Gtk.Window(title='In front'); w.set_default_size(1700,950); w.add(Gtk.Label(label='hello')); w.show_all(); Gtk.main()"
    rig.desk.spawn(["python3", "-c", code])
    for _ in range(80):
        await asyncio.sleep(0.1)
        if (w := (await rig.look())["windows"][0])["title"] == "In front" and w["rect"][2] * rig.frame["k"] > 3000:
            break
    await rig.show(page, "1")
    await rig.look()
    await rig.act("key", text="alt+f4")
    await rig.show(page, "1")
    await rig.act("aim", **rig.at(100, 60))
    await rig.fails("stale", rig.act("aim", **rig.at(700, 620)))    # here the page had nothing to press either


async def test_aiming_first_is_allowed_to_light_up_the_button(rig, page):
    await fresh(rig, page)
    page.run("style=document.createElement('style');style.textContent='#late{background:#eee}#late:hover{background:#000}';document.head.append(style);late.onclick=()=>say('click',{id:'late'});1")
    await asyncio.sleep(0.3)
    await rig.look()
    page.events.clear()
    here = rig.at(670, 220)
    await rig.act("aim", **here)
    await asyncio.sleep(0.3)
    await rig.fails("stale", rig.act("aim", x=here["x"] + 9, y=here["y"]))      # this place was not looked at before it lit up
    await rig.act("move", **rig.at(100, 700))
    await asyncio.sleep(0.3)
    await rig.act("aim", **here)
    await asyncio.sleep(0.2)
    await rig.act("click", aimed=True, **here)
    await page.until(lambda: page.of("click"))
    await rig.fails("stale", rig.act("click", aimed=True, **here))              # once
    page.run("style.remove();late.onclick=null;1")
    await asyncio.sleep(0.2)


async def test_after_a_yes_the_button_may_look_as_before_or_as_when_they_were_asked(rig, page):
    await fresh(rig, page)
    page.run("style=document.createElement('style');style.textContent='#late{background:#eee}#late:hover{background:#000}';document.head.append(style);late.onclick=()=>say('click',{id:'late'});1")
    await asyncio.sleep(0.3)
    here = {}
    for again in range(3):
        await rig.act("move", **rig.at(100, 700))
        await asyncio.sleep(0.3)
        await rig.look()
        here = rig.at(670, 220)
        await rig.act("aim", **here)
        await asyncio.sleep(0.3)
        await rig.driver.call("remember", frame=rig.frame["frame"], **here)
        page.events.clear()
        if again == 1:
            await rig.act("move", **rig.at(100, 700))           # their hand has left the button
            await asyncio.sleep(0.3)
        if again == 2:
            page.run("late.innerHTML='<h1>something else</h1><h1>altogether</h1><h1>is here now</h1>';style.textContent='#late{background:#06c}';1")
            await asyncio.sleep(0.3)
            await rig.fails("stale", rig.act("click", **here))
        else:
            await rig.act("click", **here)
            await page.until(lambda: page.of("click"))
    page.run("style.remove();late.innerHTML='';late.onclick=null;1")
    await asyncio.sleep(0.2)


LIST = ("window.rows=%s;late.style.cssText='left:0;top:420px;width:1500px;height:200px;background:#fff';"
        "window.show=()=>{late.innerHTML=rows.map(r=>`<p class=row style='margin:0;height:44px;line-height:44px'>${r}"
        "<i style='position:absolute;left:900px'></i><b style='position:absolute;left:1300px;width:120px;text-align:center;background:#c33;color:#fff' "
        "onclick='say(\"click\",{id:\"${r}\"})'>Delete</b></p>`).join('')};show();"
        "window.lit=document.createElement('style');lit.textContent='.row:hover{background:#345;color:#fff}';document.head.append(lit);1")


@pytest.mark.parametrize("rows,change,pressed", [
    (["old quote", "lease contract", "notes"], "rows.shift();show()", False),                   # the list moves up by one
    (["QT-6912-011 Siam Food", "QT-6912-012 Siam Food"], "rows.shift();show()", False),         # one digit is another
    (["old quote", "lease contract"], "1", True),                                               # the mouse leaves: the row is no longer lit up
    (["old quote", "lease contract"], "late.querySelector('i').textContent='|'", True),         # a blinking cursor
], ids=["the list moved", "one digit", "lit up", "cursor"])
async def test_a_yes_is_for_the_row_that_was_asked_about(rig, page, rows, change, pressed):
    await fresh(rig, page)
    page.run(LIST % rows)
    await rig.act("move", **rig.at(100, 700))
    await asyncio.sleep(0.4)
    await rig.look()
    here = rig.at(1360, 442)
    await rig.act("aim", **here)
    await asyncio.sleep(0.4)
    await rig.driver.call("remember", frame=rig.frame["frame"], **here)
    page.events.clear()
    await rig.act("move", **rig.at(100, 700))                       # to the card, to say yes
    page.run(change + ";1")
    await asyncio.sleep(0.4)
    if pressed:
        await rig.act("click", **here)
        await page.until(lambda: [e for e in page.of("click") if e.get("id") == "old quote"])
    else:
        await rig.fails("stale", rig.act("click", **here))
        assert not page.of("click")
    page.run("lit.remove();late.style.cssText='left:520px;top:120px;width:300px;height:200px';late.innerHTML='';1")


async def test_a_clock_in_the_row_costs_one_more_question_not_two(rig, page):
    await fresh(rig, page)
    page.run(LIST % ["pay 43,067.50 within 04:59", "x"])
    await rig.act("move", **rig.at(100, 700))
    for again, left in enumerate(("04:51", "04:38")):
        await asyncio.sleep(0.4)
        await rig.look()
        here = rig.at(1360, 442)
        await rig.act("aim", **here)
        await asyncio.sleep(0.4)
        await rig.driver.call("remember", frame=rig.frame["frame"], **here)
        page.run(f"rows[0]='pay 43,067.50 within {left}';show();1")
        await asyncio.sleep(0.4)
        if again:
            await rig.act("click", **here)
        else:
            await rig.fails("stale", rig.act("click", **here))
    page.run("lit.remove();late.style.cssText='left:520px;top:120px;width:300px;height:200px';late.innerHTML='';1")


async def test_the_hand_that_has_said_yes_may_go_back_to_its_place(rig, page):
    await fresh(rig, page)
    for _ in range(4):
        await rig.act("move", **rig.at(100, 700))
        await rig.look()
        here = rig.at(100, 60)
        await rig.act("aim", **here)
        await rig.driver.call("remember", frame=rig.frame["frame"], **here)
        page.events.clear()
        rig.driver.cast("arm", on=True, moves=False)
        hand = rig.person("goto:1800,700", *["move:14,9", "sleep:18"] * 30)
        await asyncio.sleep(0.15)
        await rig.act("click", **here)
        await page.until(lambda: [e for e in page.of("click") if e.get("id") == "a"])
        await asyncio.to_thread(hand.wait)
    rig.driver.cast("arm", on=False)


async def test_our_drawings_do_not_hide_what_is_read(rig, page):
    """The arrowhead of the AI stands right beside the mouse, on the button that has to be read."""
    await fresh(rig, page)
    page.run("late.innerHTML='<h1 style=\\'background:#0a0;margin:0;height:200px\\'>Pay</h1>';1")
    await asyncio.sleep(0.3)
    await rig.look()
    clean = np.asarray(Image.open(io.BytesIO((await zoom(rig)).data)))
    top = rig.place["sy"] + rig.place["oh"] - rig.place["h"]
    glass = subprocess.Popen(rig.desk.command([sys.executable, str(Path(__file__).with_name("fakeglass.py")), str(rig.place["sx"] + 600), str(top + 180), "60"]),
                             stdout=subprocess.PIPE, text=True)
    try:
        xid = json.loads(await asyncio.to_thread(glass.stdout.readline))["glass"]
        await asyncio.sleep(0.4)
        covered = np.asarray(Image.open(io.BytesIO((await zoom(rig)).data)))
        assert orange(covered) > 0.05                               # it is there, as long as nobody says that it is ours
        rig.driver.cast("own", windows=[xid], bar=[], overlay=xid)
        read = np.asarray(Image.open(io.BytesIO((await zoom(rig)).data)))
        assert orange(read) == 0 and np.abs(read.astype(int) - clean).mean() < 1.5
        t = time.monotonic()                                        # the whole screen took a second, and whoever waited for it gave up
        whole = await rig.driver.call("zoom", frame=rig.frame["frame"], rect=[0, 0, *rig.frame["size"]], max=[8000, 8000])
        assert time.monotonic() - t < 0.45 and whole["size"] == [3840, 2160]
    finally:
        rig.driver.cast("own", windows=[], bar=[], overlay=0)
        glass.kill()
        await asyncio.to_thread(glass.wait)
        page.run("late.innerHTML='';1")
        await asyncio.sleep(0.2)


async def zoom(rig):
    at = rig.at(520, 120)
    end = rig.at(820, 320)
    return await rig.driver.call("zoom", frame=rig.frame["frame"], rect=[at["x"], at["y"], end["x"] - at["x"], end["y"] - at["y"]])


def orange(pixels):
    return float(((pixels[..., 0] > 220) & (pixels[..., 1] > 90) & (pixels[..., 1] < 160) & (pixels[..., 2] < 90)).mean())


async def test_the_live_picture_only_comes_when_something_changed(rig, page):
    await fresh(rig, page)
    await asyncio.sleep(0.5)
    rig.events.clear()
    await rig.driver.call("stream", on=True, fps=10, max=[1280, 720], q=60)
    await asyncio.sleep(1.2)
    quiet = len(rig.of("frame"))
    im = Image.open(io.BytesIO(rig.of("frame")[0]["data"]))
    page.run("for(let i=0;i<20;i++)setTimeout(()=>{spin.style.left=520+i*8+'px'},i*50);1")
    await asyncio.sleep(1.3)
    await rig.driver.call("stream", on=False)
    moving = len(rig.of("frame")) - quiet
    await asyncio.sleep(0.4)
    after = len(rig.of("frame"))
    await asyncio.sleep(0.4)
    assert im.size == (1280, 720) and quiet <= 3 and 6 <= moving <= 14 and len(rig.of("frame")) == after


async def test_large_changes_are_reported_when_asked_for(rig, page):
    await fresh(rig, page)
    rig.events.clear()
    rig.driver.cast("watch", clicks=False, changes=True)
    await asyncio.sleep(0.6)
    page.run("document.body.style.background='#135';1")
    await asyncio.sleep(0.7)
    page.run("document.body.style.background='#fff';1")
    await asyncio.sleep(0.7)
    rig.driver.cast("watch", clicks=False, changes=False)
    assert len(rig.of("changed")) >= 2 and max(c["share"] for c in rig.of("changed")) > 0.5
