"""Mouse and keyboard on a real (virtual) GNOME desktop, in Chrome. Each test opens nothing new; the page is shared."""
import asyncio
import time

import pytest

pytestmark = [pytest.mark.desk, pytest.mark.asyncio(loop_scope="session")]

MIXED = "สวัสดีครับ วันนี้ช่วยเปิดไฟล์รายงานยอดขาย แล้วส่งให้ทีมบัญชี Please check INV-2026/00239 (฿1,250.50) ก่อน 17:00 น. "


async def fresh(rig, page):
    """The page as new: scrolled up, fields empty."""
    done = len(page.of("did"))
    page.run("scrollTo(0,0);t.value='';m.value='';box.style.left='40px';box.style.top='340px';late.innerHTML='';late.style.cssText='left:520px;top:120px;width:300px;height:200px';1")
    await page.until(lambda: len(page.of("did")) > done, 15)        # the machine may be busy
    await asyncio.sleep(0.25)
    page.events.clear()
    await rig.new_gen()
    return await rig.look()


async def test_hello(rig):
    assert rig.hello["screen"] == [3840, 2160] and rig.hello["scale"] == 2 and rig.hello["layouts"] == ["us", "th"]


@pytest.mark.parametrize("speed", ["slow", "normal", "fast"])
async def test_click_hits_a_tiny_target(rig, page, speed):
    await fresh(rig, page)
    for _ in range(5):
        await rig.act("click", speed=speed, **rig.at(248, 48))
    await page.until(lambda: len(page.of("click")) == 5)
    assert {e["id"] for e in page.of("click")} == {"b"}


async def test_kinds_of_clicks(rig, page):
    await fresh(rig, page)
    await rig.act("double", **rig.at(100, 60))
    await rig.act("right", **rig.at(400, 60))
    await rig.act("click", **rig.at(400, 60), mods=["ctrl", "shift"])
    await page.until(lambda: len(page.of("click")) == 3)
    assert [e["id"] for e in page.of("dblclick")] == ["a"] and [e["id"] for e in page.of("contextmenu")] == ["c"]
    last = page.of("click")[-1]
    assert last["ctrl"] and last["shift"]


@pytest.mark.parametrize("speed", ["normal", "fast"])
async def test_long_mixed_text_arrives_exactly(rig, page, speed):
    await fresh(rig, page)
    await rig.act("click", **rig.at(200, 240))
    text = (MIXED * 30)[:3000]
    await rig.act("type", text=text, speed=speed, timeout=60)
    await page.until(lambda: page.value("m") == text, 20)


async def test_every_printable_character_and_some_that_no_key_has(rig, page):
    await fresh(rig, page)
    await rig.act("click", **rig.at(200, 240))
    text = "".join(map(chr, range(32, 127))) + "\nกำลังดี น้ำ ผู้ใหญ่ ฿๑๒๓ “ok” – € → 你好 🙂🚀 é"
    await rig.act("type", text=text)
    await page.until(lambda: page.value("m") == text)


async def test_shortcuts_work_and_letters_mean_the_latin_key(rig, page):
    await fresh(rig, page)
    await rig.act("click", **rig.at(200, 138))
    await rig.act("type", text="hello")
    await rig.act("key", text="ctrl+a")
    await rig.act("key", text="ctrl+c")
    await rig.act("key", text="end")
    await rig.act("key", text="ctrl+v")
    await page.until(lambda: page.value("t") == "hellohello")
    await rig.act("key", text="backspace", n=5)
    await page.until(lambda: page.value("t") == "hello")


async def test_drag_and_scroll(rig, page):
    await fresh(rig, page)
    to = rig.at(390, 390)
    await rig.act("drag", **rig.at(85, 370), x2=to["x"], y2=to["y"])
    d = (await page.until(lambda: page.of("dropped")))[0]
    assert abs(d["x"] - 345) <= 2 and abs(d["y"] - 360) <= 2
    await rig.act("scroll", **rig.at(200, 600), direction="down", n=5)
    await page.until(lambda: page.of("scroll") and page.of("scroll")[-1]["y"] > 300)
    await asyncio.sleep(0.5)                            # it glides on for a moment


async def test_drawing_a_house_line_by_line_from_one_picture(rig, page):
    """Every line begins where the one before it ended, so its place looks different now, by our own doing; and the first
    stroke of the pen is small and lies right below the AI's arrow."""
    await fresh(rig, page)
    page.run("late.style.cssText='left:500px;top:60px;width:700px;height:500px;background:#fff';late.innerHTML='<canvas id=paper width=1400 height=1000 style=\"position:absolute;left:0;top:0;width:700px;height:500px\"></canvas>';"
             "pen=paper.getContext('2d');pen.lineWidth=8;pen.strokeStyle='#04c';let on=0;paper.onmousedown=e=>{on=1;pen.beginPath();pen.moveTo(e.offsetX*2,e.offsetY*2)};"
             "paper.onmousemove=e=>{if(on){pen.lineTo(e.offsetX*2,e.offsetY*2);pen.stroke()}};window.onmouseup=()=>{on=0};1")
    await asyncio.sleep(0.4)
    await rig.look()
    corners = [(600, 300), (900, 300), (900, 480), (600, 480), (600, 300), (750, 120), (900, 300)]
    times = []
    for a, b in zip(corners, corners[1:]):
        to = rig.at(*b)
        times.append((await rig.act("drag", **rig.at(*a), x2=to["x"], y2=to["y"]))["ms"])
    page.run("let n=0;for(const v of pen.getImageData(0,0,1400,1000).data)n+=v>0;'ink '+n")
    ink = await page.until(lambda: [e for e in page.of("did") if e["r"].startswith("ink")])
    assert int(ink[0]["r"].split()[1]) > 60_000 and sorted(times)[3] < 900, (ink, times)
    page.run("window.onmouseup=null;late.innerHTML='';1")


async def test_a_web_page_that_is_slow_to_lift_a_card_still_gets_it_dropped(rig, page):
    """Drag and drop between two places of a page goes through the whole desktop, and the page is busy when it begins."""
    await fresh(rig, page)
    page.run("card=document.createElement('div');card.draggable=true;card.textContent='card';card.style.cssText='left:520px;top:400px;width:180px;height:60px;background:#c9f';document.body.append(card);"
             "card.ondragstart=e=>{e.dataTransfer.setData('text/plain','x');const t=performance.now();while(performance.now()-t<250);};"
             "drop.ondragover=e=>e.preventDefault();drop.ondrop=e=>{e.preventDefault();say('landed')};1")
    await asyncio.sleep(0.3)
    await rig.look()
    to = rig.at(390, 390)
    times = []
    for _ in range(4):
        page.events.clear()
        t = time.monotonic()
        await rig.act("drag", **rig.at(600, 430), x2=to["x"], y2=to["y"], check=False)
        times.append(time.monotonic() - t)
        await page.until(lambda: page.of("landed"))
        await asyncio.sleep(0.4)
    page.run("card.remove();drop.ondragover=drop.ondrop=null;1")
    assert sorted(times)[1] < 1.4, times


async def test_scroll_without_a_place_goes_to_the_program_in_front(rig, page):
    await fresh(rig, page)
    await rig.act("scroll", direction="down", n=4)
    await page.until(lambda: page.of("scroll") and page.of("scroll")[-1]["y"] > 200)
    await asyncio.sleep(0.5)


async def test_nonsense_is_refused(rig, page):
    await fresh(rig, page)
    await rig.fails("off_screen", rig.act("click", x=5000, y=10))
    await rig.fails("bad", rig.act("key", text="hyperdrive"))
    await rig.fails("bad", rig.act("teleport"))
    await rig.fails("bad", rig.driver.call("look", colour="blue"))
    await rig.fails("bad", rig.driver.call("fly"))


async def test_an_old_generation_does_nothing(rig, page):
    await fresh(rig, page)
    old = rig.gen
    await rig.new_gen()
    await rig.fails("cancelled", rig.act("click", gen=old, **rig.at(100, 60)))
    await asyncio.sleep(0.2)
    assert not page.of("mousedown")


@pytest.mark.parametrize("verb,a", [("type", {"text": MIXED * 40, "speed": "slow"}), ("hold", {"text": "shift", "n": 4000}),
                                    ("drag", {"speed": "slow"}), ("move", {"speed": "slow"})])
async def test_stopping_takes_hold_at_once_and_leaves_nothing_pressed(rig, page, verb, a):
    await fresh(rig, page)
    await rig.act("click", **rig.at(200, 240))
    if verb in ("drag", "move"):
        a = {**a, **rig.at(85, 370), "x2": rig.at(390, 390)["x"], "y2": rig.at(390, 390)["y"]}
    task = asyncio.create_task(rig.act(verb, **a))
    await asyncio.sleep(0.25 if verb != "move" else 0.1)
    t = time.monotonic()
    await rig.new_gen()
    with pytest.raises(Exception) as e:
        await task
    assert e.value.code == "cancelled" and time.monotonic() - t < 0.1
    keys = rig.desk.run(["python3", "-c", STATE]).stdout.split()
    assert keys == ["0", "0"], f"still pressed: {keys}"


STATE = """
import ctypes as C
X=C.CDLL('libX11.so.6'); X.XOpenDisplay.restype=C.c_void_p; d=C.c_void_p(X.XOpenDisplay(None))
b=(C.c_ubyte*32)(); X.XQueryKeymap(d,b); X.XDefaultRootWindow.restype=C.c_ulong
r=C.c_ulong(); i=C.c_int(); m=C.c_uint(); X.XQueryPointer(d,C.c_ulong(X.XDefaultRootWindow(d)),C.byref(r),C.byref(r),C.byref(i),C.byref(i),C.byref(i),C.byref(i),C.byref(m))
print(sum(bin(x).count('1') for x in b), m.value & 0x1f00)
"""
