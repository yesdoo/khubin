"""Lists that move on while the AI looks, and menus that open below a passing mouse, in Chrome on a virtual desktop."""
import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

from .test_mouse_keyboard import fresh

pytestmark = [pytest.mark.desk, pytest.mark.asyncio(loop_scope="session")]

# As in web applications: the name of a row stands at its left, and at its right, 900 css px away, the same buttons in every row.
WIDE = ("window.rows=%s;late.style.cssText='left:0;top:420px;width:1500px;height:260px;background:#fff;font:15px sans-serif';"
        "window.show=()=>{late.innerHTML=rows.map(r=>`<p class=row style='margin:0;height:44px;line-height:44px'><span style='position:absolute;left:30px'>${r}</span>"
        "<a style='position:absolute;left:1180px'>Details</a><b style='position:absolute;left:1300px;width:120px;text-align:center;background:#c33;color:#fff' "
        "onclick='say(\"click\",{id:\"${r}\"})'>Take job</b></p>`).join('')};show();"
        "window.lit=document.createElement('style');lit.textContent='.row:hover{background:#fdeceb} .row b:hover{background:#911 !important}';document.head.append(lit);1")
JOBS = ["Suk Jai Ice Factory", "Suk San Ice Factory", "Phu Pha Tea Estate"]
MOVE_ON = "rows.unshift('School of Huai Sai');show();1"


async def list_of_jobs(rig, page):
    await fresh(rig, page)
    page.run(WIDE % JOBS)
    await rig.act("move", **rig.at(100, 750))
    await asyncio.sleep(0.4)
    await rig.look()
    page.events.clear()
    return rig.at(1360, 442)


async def tidy(page):
    page.run("lit.remove();late.style.cssText='left:520px;top:120px;width:300px;height:200px';late.innerHTML='';1")
    await asyncio.sleep(0.1)


async def test_a_row_is_known_by_its_name_far_away_from_the_button(rig, page):
    """Real: three jobs had come in at the top, and the job of another customer was taken."""
    here = await list_of_jobs(rig, page)
    page.run(MOVE_ON)
    await asyncio.sleep(0.3)
    await rig.fails("stale", rig.act("aim", **here))
    await rig.fails("stale", rig.act("click", **here))
    assert not page.of("click")
    await rig.look()
    await rig.act("aim", **here)                                                # now it is in the picture
    await asyncio.sleep(0.3)
    await rig.act("click", aimed=True, **here)                                  # and may light up
    await page.until(lambda: page.of("click"))
    assert page.of("click")[0]["id"] == "School of Huai Sai"
    await tidy(page)


async def test_the_last_look_is_right_before_the_button_goes_down(rig, page):
    """The mouse is on it already, the AI still writes its name, and the list moves on."""
    here = await list_of_jobs(rig, page)
    await rig.act("aim", **here)
    page.run(MOVE_ON)
    await asyncio.sleep(0.3)
    await rig.fails("stale", rig.act("click", aimed=True, **here))
    assert not page.of("click")
    await tidy(page)


async def test_nobody_is_asked_about_a_row_that_the_ai_has_not_seen(rig, page):
    """The question said "Suk Jai", and the button that was remembered for the time after the yes was that of the school."""
    here = await list_of_jobs(rig, page)
    await rig.act("aim", **here)
    await asyncio.sleep(0.2)
    await rig.driver.call("remember", frame=rig.frame["frame"], **here)         # lit up, but the same row
    page.run(MOVE_ON)
    await asyncio.sleep(0.3)
    await rig.fails("stale", rig.driver.call("remember", frame=rig.frame["frame"], **here))
    await tidy(page)


async def test_what_moves_all_the_time_in_the_line_says_nothing(rig, page):
    """A film beside the button."""
    here = await list_of_jobs(rig, page)
    page.run("film=document.createElement('canvas');film.width=500;film.height=60;film.style.cssText='position:absolute;left:400px;top:0;z-index:9';late.append(film);"
             "roll=setInterval(()=>{const g=film.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,500,60);g.fillStyle='#000';g.font='28px serif';for(let i=0;i<9;i++)g.fillText(Math.random().toString(36).slice(2,6),i*56,40)},40);1")
    await asyncio.sleep(0.5)
    await rig.act("move", **rig.at(100, 750))
    await rig.driver.call("settle", gen=rig.gen, after="click", final=True, timeout=15)
    await rig.look()
    for _ in range(3):
        await rig.act("aim", **here)
        await asyncio.sleep(0.1)
        await rig.act("click", aimed=True, **here)
    await page.until(lambda: len(page.of("click")) == 3)
    page.run("clearInterval(roll);1")
    await tidy(page)


CARDS = ("late.style.cssText='left:0;top:420px;width:1500px;height:300px;background:#fff;font:15px sans-serif';"
         "late.innerHTML=[0,1,2,3].map(n=>`<div class=card style='left:${40+340*n}px'><span class=pic>${'Drip bags and beans '.repeat(14)}</span><b>View it</b></div>`).join('')+"
         "'<p class=cell>2 of 40</p><p class=cell style=\"left:900px\">Total 1,450</p>';"
         "window.lit=document.createElement('style');lit.textContent='.card{top:0;width:300px;height:200px;overflow:hidden;background:#e9dcc3} .pic{display:block;font-size:22px;transition:transform .15s} .card b{position:absolute;left:90px;top:80px;width:120px;"
         "height:40px;line-height:40px;text-align:center;background:#222;color:#fff;opacity:0;transition:opacity .15s} .card:hover .pic{transform:scale(1.12)} .card:hover b{opacity:1}"
         ".cell{position:absolute;left:40px;top:220px;width:500px;height:40px;margin:0;line-height:40px} .cell:hover::after{content:\"Edit it here\";margin-left:120px;background:#222;color:#fff}';"
         "document.head.append(lit);late.onclick=e=>say('click',{id:e.target.closest('.card')?'card':e.target.closest('.cell')?'cell':'?'});1")


@pytest.mark.parametrize("css,what", [((190, 520), "card"), ((250, 660), "cell")], ids=["a picture that grows and gets a button", "a pencil that comes where nothing was"])
async def test_what_reacts_to_the_mouse_is_clicked_all_the_same(rig, page, css, what):
    await fresh(rig, page)
    page.run(CARDS)
    await rig.act("move", **rig.at(1450, 780))
    await asyncio.sleep(0.4)
    await rig.look()
    page.events.clear()
    await rig.act("aim", **rig.at(*css))
    await asyncio.sleep(0.4)                                                    # the AI writes what it is called, and the page has reacted
    await rig.act("click", aimed=True, **rig.at(*css))
    assert (await page.until(lambda: page.of("click")))[0]["id"] == what
    page.run("late.onclick=null;1")
    await tidy(page)


async def test_but_not_when_a_dialog_has_come_in_front(rig, page):
    here = await list_of_jobs(rig, page)
    await rig.act("aim", **here)
    page.run("box2=document.createElement('div');box2.style.cssText='position:fixed;inset:0;background:rgba(0,0,0,.5);z-index:99';"
             "box2.innerHTML='<button style=\"left:1240px;top:400px;width:240px;height:90px\">Delete all</button>';box2.onclick=()=>say('click',{id:'dialog'});document.body.append(box2);1")
    await asyncio.sleep(0.3)
    await rig.fails("stale", rig.act("click", aimed=True, **here))
    assert not page.of("click")
    page.run("box2.remove();1")
    await tidy(page)


MENU = ("late.style.cssText='left:40px;top:420px;width:0;height:0;font:15px sans-serif';"
        "late.innerHTML='<ul class=m><li>Stock</li><li>Sales<ul><li data-r=sales-customer>By customer</li><li data-r=sales-employee>By employee</li><li>By product</li></ul></li>"
        "<li>Purchases<ul><li data-r=buy-vendor>By vendor</li><li data-r=buy-employee>By employee</li></ul></li></ul>';"
        "window.lit=document.createElement('style');lit.textContent='.m,.m ul{list-style:none;margin:0;padding:0;position:absolute;width:200px;background:#fff;border:1px solid #999} .m li{height:43px;line-height:43px;padding:0 14px;position:relative}"
        " .m li:hover{background:#dbe6f7} .m ul{display:none;left:200px;top:-1px} .m li:hover>ul{display:block}';document.head.append(lit);"
        "late.querySelectorAll('[data-r]').forEach(e=>e.onclick=()=>say('click',{id:e.dataset.r}));1")


async def test_the_way_to_a_menu_beside_the_other_leads_over_nothing(rig, page):
    """Real: on the way from "Sales" down to "By employee" the mouse passed "Purchases". Its menu opened in the place of the
    other, and the report of the purchases was shown as that of the sales."""
    await fresh(rig, page)
    page.run(MENU)
    await asyncio.sleep(0.3)
    for n in range(1, 13):
        await rig.act("move", **rig.at(700, 700))
        await asyncio.sleep(0.05)
        await rig.act("move", **rig.at(100, 484))
        await asyncio.sleep(0.15)
        await rig.look()
        here = rig.at(300, 527)
        await rig.act("aim", **here)
        await rig.act("click", aimed=True, **here)
        await page.until(lambda: len(page.of("click")) == n)
    assert {e["id"] for e in page.of("click")} == {"sales-employee"}
    await tidy(page)


async def test_a_slow_hand_still_travels(rig, page):
    await fresh(rig, page)
    page.run("window.way=0;addEventListener('mousemove',()=>way++);1")
    ways = []
    for speed in ("normal", "slow"):
        await rig.act("move", **rig.at(100, 700))
        await asyncio.sleep(0.2)
        page.run("way=0;1")
        await rig.act("click", speed=speed, **rig.at(400, 60))
        await asyncio.sleep(0.2)
        page.events.clear()
        page.run("'way '+way")
        ways.append(int((await page.until(lambda: [e for e in page.of("did") if e["r"].startswith("way")]))[0]["r"].split()[1]))
    assert ways[0] <= 4 < 10 < ways[1], ways              # one step, and one each with the button


@pytest.fixture
async def arrow(rig, page):
    """Our arrowhead, which flies after the mouse."""
    glass = subprocess.Popen(rig.desk.command([sys.executable, str(Path(__file__).with_name("fakeglass.py")), "900", "600", "30", "follow"]), stdout=subprocess.PIPE, text=True)
    xid = json.loads(await asyncio.to_thread(glass.stdout.readline))["glass"]
    rig.driver.cast("own", windows=[xid], bar=[], overlay=xid)
    await asyncio.sleep(0.6)
    yield xid
    rig.driver.cast("own", windows=[], bar=[], overlay=None)
    glass.kill()
    rig.desk.end([pid for pid, comm in rig.desk.processes() if "fakeglass" in Path(f"/proc/{pid}/cmdline").read_text()])
    await asyncio.sleep(0.4)


@pytest.mark.parametrize("does", ["", "late.innerHTML='<h1>It has answered</h1>'"], ids=["nothing", "something on the way of the arrow"])
async def test_our_own_arrow_on_its_way_is_no_answer_of_the_program(rig, page, arrow, does):
    """A button like "save" was thought to have answered, because the arrow flew over the page; so it was pressed again too early."""
    await fresh(rig, page)
    page.run(f"b.onclick=()=>{{{does}}};1")
    answered = []
    for _ in range(3):
        page.run("late.innerHTML='';1")
        await rig.act("move", **rig.at(1100, 420))                  # the way from here to the button leads over the place of the answer
        await asyncio.sleep(0.8)
        await rig.look()
        await rig.act("aim", **rig.at(248, 48))
        await rig.act("click", aimed=True, **rig.at(248, 48))
        answered.append((await rig.driver.call("settle", gen=rig.gen, after="click", final=True, timeout=15))["changed"])
    page.run("b.onclick=null;late.innerHTML='';1")
    assert answered == [bool(does)] * 3
