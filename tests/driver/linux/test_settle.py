"""Waiting: quick where nothing more comes, patient where something does. Times are generous because the machine is shared."""
import asyncio
import time

import pytest
import pytest_asyncio

from khubin.wire import WireError

from .test_mouse_keyboard import fresh

pytestmark = [pytest.mark.desk, pytest.mark.asyncio(loop_scope="session")]


async def settle(rig, after, final=True):
    t = time.monotonic()
    r = await rig.driver.call("settle", gen=rig.gen, after=after, final=final, timeout=15)
    return r, time.monotonic() - t


async def test_a_simple_click_is_over_quickly(rig, page):
    await fresh(rig, page)
    times = []
    for _ in range(5):
        await rig.act("click", **rig.at(100, 60))
        r, t = await settle(rig, "click")
        assert r["settled"]
        times.append(t)
    assert sorted(times)[2] < 0.45


async def test_between_two_steps_it_is_quicker_still(rig, page):
    await fresh(rig, page)
    await rig.act("click", **rig.at(200, 138))
    times = []
    for _ in range(5):
        await rig.act("type", text="abc")
        times.append((await settle(rig, "type", final=False))[1])
    assert sorted(times)[2] < 0.12


async def test_what_comes_late_is_waited_for(rig, page):
    await fresh(rig, page)
    page.run("a.onclick=()=>{let n=0;const f=()=>{late.innerHTML+='<p>line '+(++n)+' of a list that is still being filled</p>';if(n<8)setTimeout(f,120)};setTimeout(f,150)};1")
    await rig.act("click", **rig.at(100, 60))
    r, t = await settle(rig, "click")
    page.run("a.onclick=null;1")
    assert r["settled"] and r["changed"] and 0.9 < t < 2.4
    page.run("'lines '+late.children.length")
    assert (await page.until(lambda: [e for e in page.of("did") if e["r"].startswith("lines")]))[0]["r"] == "lines 8"   # all of it was there


async def test_after_typing_a_list_that_comes_in_two_steps_is_waited_for_but_not_the_caret(rig, page):
    """Real: the box below the field came at once, the names of the customers 0.65 s later. Then the caret, which blinks twice
    a second, held everything up until the longest wait was over."""
    await fresh(rig, page)
    await rig.act("click", **rig.at(200, 138))
    times = {"nothing": [], "list": []}                 # the middle one of three: a computer without a graphics card draws a 4K screen late now and then
    for what, js in 3 * (("nothing", ""), ("list", "setTimeout(()=>late.innerHTML='<p>+ New customer</p>',120);setTimeout(()=>late.innerHTML='<p>Phu Pha Tea Estate</p><p>+ New customer</p>',770)")):
        page.run(f"late.innerHTML='';t.onkeydown=()=>{{t.onkeydown=null;{js}}};1")
        await asyncio.sleep(0.8)
        await rig.act("type", text="phu pha ")
        times[what].append((await settle(rig, "type"))[1])
    page.run("t.onkeydown=null;late.innerHTML='';1")
    assert sorted(times["nothing"])[1] < 1.1 and 1.2 < sorted(times["list"])[1] < 1.8, times


async def test_a_turning_circle_means_wait(rig, page):
    """A slow server: nothing but a small spinner moves until the answer comes. Three times, because it is not seen to turn while a computer without a graphics
    card draws nothing for 0.3 s."""
    await fresh(rig, page)
    times = []
    page.run("a.onclick=()=>{const s=setInterval(()=>{spin.style.transform='rotate('+(performance.now()/2)+'deg)'},16);setTimeout(()=>{clearInterval(s);late.innerHTML='<h1>The answer</h1>'},1500)};1")
    for _ in range(3):
        await rig.act("click", **rig.at(100, 60))
        times.append((await settle(rig, "click"))[1])
        page.run("late.innerHTML='';1")
        await asyncio.sleep(1.5)
    page.run("a.onclick=null;1")
    assert 1.4 < sorted(times)[1] < 2.6, times


async def test_something_that_never_rests_does_not_hold_everything_up(rig, page):
    await fresh(rig, page)
    page.run("window.sp=setInterval(()=>{spin.style.transform='rotate('+(performance.now()/3)+'deg)'},30);1")
    await asyncio.sleep(1.2)
    times = []
    for _ in range(4):
        await rig.act("click", **rig.at(100, 60))
        r, t = await settle(rig, "click")
        times.append(t)
    page.run("clearInterval(sp);spin.style.transform='';1")
    assert sorted(times)[1] < 1.2, times


@pytest_asyncio.fixture(loop_scope="session")
async def lamp(rig, page):
    """A small red light on the page that says "live"."""
    await fresh(rig, page)
    page.run("beat=document.createElement('style');beat.textContent='@keyframes beat{50%{opacity:.2}}#spin{animation:beat 1s linear infinite}';document.head.append(beat);1")
    await asyncio.sleep(0.5)
    await settle(rig, "click")
    await rig.look()
    await asyncio.sleep(2.6)                            # the AI thinks, and nobody looks at the screen
    yield
    page.run("beat.remove();1")
    await settle(rig, "click")


async def test_a_light_that_blinks_all_the_time_does_not_mean_that_the_page_is_loading(rig, page, lamp):
    """Real: 3 s were lost after nearly every click on a page with new jobs, because of the light beside "live"."""
    page.run("a.onclick=()=>{late.innerHTML='<h1>There it is</h1>'};1")
    await rig.act("click", **rig.at(100, 60))
    r, t = await settle(rig, "click")
    page.run("a.onclick=null;1")
    assert r["settled"] and r["changed"] and t < 1.2, t


async def test_nor_does_a_line_of_news_that_runs_across_the_page(rig, page):
    """It moves on into places that were at rest before the click."""
    await fresh(rig, page)
    page.run("news=document.createElement('p');news.textContent='A new job has come in from the ice factory. '.repeat(3);"
             "news.style.cssText='position:fixed;bottom:0;margin:0;white-space:nowrap;font-size:20px';document.body.append(news);"
             "news.animate([{left:'900px'},{left:'0px'}],12000);a.onclick=()=>{late.innerHTML='<h1>There it is</h1>'};1")
    await asyncio.sleep(2.5)
    times = []
    for n in range(3):
        await settle(rig, "click")
        page.run("late.innerHTML='';1")
        await asyncio.sleep(1.2)
        await rig.act("click", **rig.at(100, 60))
        r, t = await settle(rig, "click")
        assert r["changed"]
        times.append(t)
    page.run("news.remove();a.onclick=null;1")
    await settle(rig, "click")
    assert max(times) < 2.0, times                      # it was more than 3 when the news was taken for loading


async def test_nor_is_it_an_answer(rig, page, lamp):
    """Has anything come since? Only that light, and it blinks all the time. On GitHub's computers without a graphics card a 4K screen sometimes stands still for
    0.3 s; whoever looks right then takes the light for one that has gone out (Restless.going_on), and the next blink for news. That costs one picture more."""
    news = []
    for _ in range(6):
        news.append((await rig.driver.call("settle", gen=rig.gen, after="click", final=True, limit_ms=1, timeout=15))["changed"])
        await asyncio.sleep(0.7)
    assert sum(news) <= 2, news
    page.run("late.innerHTML='<h1>There it is</h1>';1")
    await asyncio.sleep(0.3)
    assert (await rig.driver.call("settle", gen=rig.gen, after="click", final=True, limit_ms=1, timeout=15))["changed"]


async def test_a_game_is_waited_for_only_once(rig, page):
    """Large things that fly about all the time: there is no moment of rest to wait for."""
    await fresh(rig, page)
    page.run("window.fly=setInterval(()=>{const t=performance.now()/900;late.innerHTML='<h1>*****</h1>';late.style.left=500+400*Math.sin(t)+'px';late.style.top=300+200*Math.cos(t*1.7)+'px'},16);1")
    times = []
    for _ in range(3):
        await rig.act("click", **rig.at(100, 60))
        times.append((await settle(rig, "click"))[1])
    page.run("clearInterval(fly);late.innerHTML='';1")
    assert times[0] > 2 and max(times[1:]) < 1.3, times
    await asyncio.sleep(0.5)
    await rig.act("click", **rig.at(100, 60))
    await settle(rig, "click")                          # at rest again, and patient again
    await test_what_comes_late_is_waited_for(rig, page)


# Three lanterns that drift over a pond, 60 css px a second. They say where they are, and when one is caught another one comes.
LANTERNS = """late.style.cssText='left:20px;top:440px;width:1000px;height:420px;background:#10323a;overflow:hidden';window.sky=[];
window.lantern=()=>{const e=document.createElement('div'),a=Math.random()*7,f={e,x:60+Math.random()*880,y:60+Math.random()*300,dx:60*Math.cos(a),dy:60*Math.sin(a)};
if(sky.some(o=>Math.hypot(o.x-f.x,o.y-f.y)<130))return;e.style.cssText='width:72px;height:72px;border-radius:50%;background:radial-gradient(circle at 35% 30%,#ffe08a,#f2a51e);text-align:center;line-height:72px';
e.textContent='★';e.onpointerdown=()=>{sky.splice(sky.indexOf(f),1);e.remove();say('hit')};sky.push(f);late.append(e)};window.then=performance.now();
window.drift=t=>{const s=Math.min(.1,(t-then)/1000);then=t;if(sky.length<3)lantern();for(const f of sky){f.x+=f.dx*s;f.y+=f.dy*s;if(f.x<36||f.x>964)f.dx*=-1;if(f.y<36||f.y>384)f.dy*=-1;
f.e.style.transform='translate('+(f.x-36)+'px,'+(f.y-36)+'px)'}window.drifting=requestAnimationFrame(drift)};window.drifting=requestAnimationFrame(drift);1""".replace("\n", "")


async def test_what_drifts_about_is_clicked_where_it_is_by_then(rig, page):
    """A second or two lie between the picture and the click. A person aims at where the thing is, not at where it was."""
    await fresh(rig, page)
    page.run(LANTERNS)
    await asyncio.sleep(0.5)
    await rig.act("click", **rig.at(100, 60))
    tried = 0
    for _ in range(5):
        r, t = await settle(rig, "click")
        assert t < 2.2, "they drift all the time, and that is nothing to wait for"
        await rig.look()
        n = len(page.of("where"))
        page.run("say('where',{sky:sky.map(f=>[f.x,f.y])});1")
        lanterns = (await page.until(lambda: len(page.of("where")) > n and page.of("where")))[-1]["sky"]
        await asyncio.sleep(1.2)
        for x, y in lanterns[:2]:
            tried += 1
            try:
                await rig.act("click", speed="fast", **rig.at(20 + x, 440 + y))
            except WireError as e:
                assert e.code == "stale"                # it may have gone behind another one
    page.run("cancelAnimationFrame(drifting);late.innerHTML='';1")
    await asyncio.sleep(0.2)
    assert tried == 10 and len(page.of("hit")) >= 8, page.of("hit")


async def test_it_says_where_the_thing_is_that_it_has_followed(rig, page):
    """The core reads there what it is. It read where the thing had been in the picture."""
    await fresh(rig, page)
    page.run(LANTERNS)
    await asyncio.sleep(0.5)
    await rig.act("click", **rig.at(100, 60))
    ways = []
    for _ in range(4):
        await settle(rig, "click")
        await rig.look()
        n = len(page.of("where"))
        page.run("say('where',{sky:sky.map(f=>[f.x,f.y])});1")
        x, y = (await page.until(lambda: len(page.of("where")) > n and page.of("where")))[-1]["sky"][0]
        await asyncio.sleep(1.2)
        there = rig.at(20 + x, 440 + y)
        try:
            at = (await rig.act("aim", speed="fast", **there))["at"]
        except WireError as e:
            assert e.code == "stale"                    # it may have gone behind another one
            continue
        mouse = (await rig.driver.call("look", elements=False))["pointer"]
        assert max(abs(at[0] - mouse[0]), abs(at[1] - mouse[1])) <= 1
        ways.append(abs(at[0] - there["x"]) + abs(at[1] - there["y"]))
    page.run("cancelAnimationFrame(drifting);late.innerHTML='';1")
    await asyncio.sleep(0.2)
    assert max(ways) > 10, ways                         # one of them may have turned round and come back


async def test_a_button_beside_a_game_is_compared_as_strictly_as_ever(rig, page):
    await fresh(rig, page)
    page.run("a.textContent='Follow';1")
    page.run(LANTERNS)
    await asyncio.sleep(0.5)
    await settle(rig, "click")
    await rig.look()
    await rig.show(page, "a.textContent='Delete all'")
    await rig.fails("stale", rig.act("click", **rig.at(100, 60)))
    page.run("cancelAnimationFrame(drifting);a.textContent='Alpha';1")


async def test_a_folder_that_opens_in_the_same_window_is_there_at_once(rig, page):
    """After a double click in Files a program may have to start, and that is waited for. An empty folder changes little on
    the screen, but the title of the window says that it is open."""
    await fresh(rig, page)
    page.run("document.title='Documents nautilus';late.style.cssText='left:20px;top:460px;width:300px;height:60px;background:#fff';late.textContent='Customers';late.ondblclick=()=>setTimeout(()=>{document.title='Customers nautilus'},200);1")
    for _ in range(40):
        await asyncio.sleep(0.1)
        if "nautilus" in (await rig.look())["active"]["title"]:
            break
    await rig.act("double", **rig.at(60, 475))
    r, t = await settle(rig, "click")
    page.run("late.ondblclick=null;document.title='driver test';1")
    assert r["settled"] and 0.2 < t < 1.6, (r, t)


async def test_a_program_that_starts_is_waited_for(rig, page):
    await fresh(rig, page)
    r = await rig.act("open", text="เครื่องคิดเลข")
    r, t = await settle(rig, "open")
    f = await rig.look()
    assert "alculator" in (f["active"]["app"] + f["active"]["title"]) and r["settled"], (f["active"], r)
    await rig.act("key", text="alt+f4")
    await settle(rig, "key")
    assert "Chrome" in (await rig.look())["active"]["title"]


async def test_after_the_persons_click_on_the_dock_a_program_is_waited_for(rig, page):
    """In a lesson: "Click on Files here". The next picture was taken before the window had come, so the lesson asked for the same
    click once more. Where the dock is free nothing comes, and one sees how long it would wait."""
    await fresh(rig, page)
    took = []
    for place in ("goto:66,1300", "goto:1900,1300"):
        await rig.new_gen()
        await asyncio.to_thread(rig.person(place, "sleep:100").wait)
        t = time.monotonic()
        await rig.driver.call("settle", gen=rig.gen, after="click", final=True, person=True, timeout=15)
        took.append(time.monotonic() - t)
    assert took[0] > 2 and took[1] < 1.5, took


async def test_keys_do_not_wait_for_a_program_that_has_been_closed_again(rig, page):
    """"Open the calculator" needs no AI, and so nobody waits for its window. The person has a look at it and closes it. Every
    key of the next request was refused, because the window of that program "has not come"."""
    await fresh(rig, page)
    code = "import gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk,GLib; w=Gtk.Window(title='Visitor'); w.show_all(); GLib.timeout_add(1500,Gtk.main_quit); Gtk.main()"
    file = rig.desk.home / ".local/share/applications/visitor.desktop"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(f'[Desktop Entry]\nType=Application\nName=Visitor\nExec=python3 -c "{code}"\nTerminal=false\n')
    await asyncio.sleep(0.5)
    rig.frame = {}                                      # a plain command belongs to no picture
    await rig.act("open", text="Visitor")
    for there in (True, False):                         # it comes, and it goes
        for _ in range(100):
            await asyncio.sleep(0.1)
            if any(w["title"] == "Visitor" for w in (await rig.look())["windows"]) is there:
                break
    file.unlink()
    page.events.clear()
    await rig.act("key", text="f9")
    await page.until(lambda: page.of("key"))


@pytest.mark.parametrize("busy", [False, True])
async def test_a_program_that_comes_without_the_keyboard_is_given_it(rig, page, busy):
    """"Open Excel" needs no AI, and so nobody waited for its window. GNOME gives LibreOffice and the terminal no keyboard, it only
    says that they are ready, and what the person typed next went into the program behind. When they go on typing there, it stays."""
    await fresh(rig, page)
    code = ("import gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk,GLib; GLib.set_prgname('shy'); w=Gtk.Window(title='Shy'); w.set_focus_on_map(False); "
            "GLib.timeout_add(700,w.show_all); GLib.timeout_add(4000,Gtk.main_quit); Gtk.main()")
    file = rig.desk.home / ".local/share/applications/shy.desktop"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(f'[Desktop Entry]\nType=Application\nName=Shy\nExec=python3 -c "{code}"\nTerminal=false\n')
    await asyncio.sleep(0.5)
    rig.frame = {}                                      # a plain command belongs to no picture
    await rig.act("open", text="Shy")
    if busy:
        await asyncio.to_thread(rig.person("press:38").wait)
    for _ in range(80):
        await asyncio.sleep(0.1)
        if any(w["title"] == "Shy" for w in rig.desk.probe("windows")):
            break
    await asyncio.sleep(1.5)
    front = [w["title"] for w in rig.desk.probe("windows") if w["active"]]
    file.unlink()
    for _ in range(80):
        await asyncio.sleep(0.1)
        if not any(w["title"] == "Shy" for w in rig.desk.probe("windows")):
            break
    assert (front == ["Shy"]) is not busy, front


async def test_a_page_with_ding_in_its_title_is_not_the_desktop(rig, page):
    """After a double click on a file a program may have to start, which takes a while. The icons on Ubuntu's desktop belong to a
    program called ding, and so every double click on a page about pending orders took 2.5 s."""
    await fresh(rig, page)
    page.run("document.title='Pending orders';1")
    for _ in range(50):
        if "Pending" in (await rig.look())["active"]["title"]:
            break
        await asyncio.sleep(0.1)
    try:
        await settle(rig, "click")
        await rig.act("double", **rig.at(900, 600))
        assert (await settle(rig, "click"))[1] < 1.5
    finally:
        page.run("document.title='driver test';1")
        await asyncio.sleep(0.3)


async def test_an_address_is_waited_for_until_the_page_is_there(rig, page):
    await fresh(rig, page)
    await rig.act("url", text=page.url + "?second")
    r, t = await settle(rig, "url")
    n = len(page.of("ready"))
    assert n >= 1 and r["settled"]
    await rig.act("key", text="ctrl+w")
    await settle(rig, "key")


async def test_an_unknown_program_is_not_replaced_by_another(rig, page):
    await fresh(rig, page)
    await rig.fails("no_app", rig.act("open", text="รายงานยอดขาย"))
    await rig.fails("no_app", rig.act("open", text="youtube"))
    await rig.fails("bad", rig.act("url", text="javascript:alert(1)"))


async def test_a_window_that_takes_its_time_to_close_is_gone_in_the_next_picture(rig, page):
    """Two windows are closed in one answer. The second takes a while; without waiting it would still be in the picture."""
    await fresh(rig, page)
    code = ("import gi,sys; gi.require_version('Gtk','3.0'); from gi.repository import Gtk,GLib; w=Gtk.Window(title=sys.argv[1]); w.set_default_size(420,260);"
            "b=Gtk.HeaderBar(title=sys.argv[1],show_close_button=True,decoration_layout=':close'); w.set_titlebar(b);"
            "w.connect('delete-event',lambda *a:(GLib.timeout_add(int(sys.argv[2]),Gtk.main_quit),True)[1]); w.show_all(); w.move(int(sys.argv[3]),200); Gtk.main()")
    for name, ms, x in (("Slow", 780, 100), ("Quick", 60, 900)):
        rig.desk.spawn(["python3", "-c", code, name, str(ms), str(x)])
    titles = lambda f: {w["title"] for w in f["windows"]}
    for _ in range(50):
        if {"Slow", "Quick"} <= titles(f := await rig.look()):
            break
        await asyncio.sleep(0.1)
    await settle(rig, "open")
    f = await rig.look()
    for name in ("Quick", "Slow"):
        x, y, w, _ = next(w["rect"] for w in f["windows"] if w["title"] == name)
        # The title bar changes its colours when its window comes to the front, which is no matter here.
        await rig.act("click", x=x + w - round(24 * 2 / f["k"]), y=y + round(23 * 2 / f["k"]), check=False)
        await settle(rig, "click", final=False)
    r, t = await settle(rig, "click")
    assert not {"Slow", "Quick"} & titles(await rig.look()), t


async def test_a_new_window_that_opens_behind_gets_the_keyboard(rig, page):
    """What is typed after `open` is meant for that program, even when GNOME leaves the keyboard where it was."""
    await fresh(rig, page)
    code = ("import gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk; w=Gtk.Window(title='Behind'); w.set_default_size(500,300);"
            "w.set_focus_on_map(False); e=Gtk.Entry(); w.add(e); w.connect('destroy',Gtk.main_quit); w.show_all(); Gtk.main()")
    before = await rig.look()
    rig.driver.cast("arm", on=False)
    # The driver starts a program and waits for its window; here the program is one that does not want the keyboard.
    (rig.desk.home / ".local/share/applications").mkdir(parents=True, exist_ok=True)
    (rig.desk.home / ".local/share/applications/behind.desktop").write_text(
        f'[Desktop Entry]\nType=Application\nName=Behind\nExec=python3 -c "{code}"\nTerminal=false\n')
    await asyncio.sleep(0.5)
    await rig.act("open", text="Behind")
    r, t = await settle(rig, "open", final=False)
    front = (await rig.look())["active"]
    assert "Chrome" in before["active"]["title"] and front["title"] == "Behind", front
    await rig.act("key", text="alt+f4")
    await settle(rig, "key")
