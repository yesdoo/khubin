"""The pages of the bar, the drawings and the settings, each alone: in WebKitGTK in a window of a virtual desktop, and in Chrome.

What the core would send goes in, the page's own buttons and fields are used, and what the page answers comes out.
tests/test_ui_bar.py covers the whole ui with a real mouse and keyboard.
"""
import asyncio
import json
import os
import sys
import time

import pytest

from khubin.core.settings import DEFAULTS, VALID
from khubin.ui.words import words

from .pace import SLOW
from .ui.pages import CALM, AsInWebView2, InChrome, InWebKit, chrome
from .ui.pretend import hearing


@pytest.fixture(scope="module")
def desk():
    if sys.platform != "linux":
        pytest.skip("WebKitGTK and the virtual desktops are for Linux")
    from bench import desk as desks
    try:
        d, _ = desks.start(os.environ.get("KHUBIN_TEST_DESK", "ui-tests"), desks.Options(animations=not CALM), owner=os.getpid())
    except desks.DeskError as e:
        pytest.skip(f"no virtual desktop: {e}")
    return d                                    # it ends together with these tests, see `owner`


@pytest.fixture(params=["webkit", "chrome"])
async def engine(request):
    """Makes a page: engine() for one that has not been started yet."""
    if request.param == "webkit":
        desk = request.getfixturevalue("desk")
        yield lambda: InWebKit(desk)
    else:
        async with chrome() as b:
            yield lambda: InChrome(b)


async def opened(engine, name, language="th"):
    p = await engine().start(name)
    p.send("words", words=words(language), language=language)
    return p


@pytest.fixture
async def bar(engine):
    p = await opened(engine, "bar")
    p.send("open", focus=False)
    await p.until("document.body.className === 'field'")
    yield p
    await p.stop()
    assert not p.got("problem"), p.log


@pytest.fixture
async def settings(engine):
    p = await opened(engine, "settings")
    p.send("settings", values=DEFAULTS, options={"mics": [], "version": "1.2.3", "log": "~/khubin.log"})
    yield p
    await p.stop()
    assert not p.got("problem"), p.log


@pytest.fixture
async def glass(engine):
    p = await opened(engine, "draw")
    p.send("mode", moving=False, removable=True)
    yield p
    await p.stop()
    assert not p.got("problem"), p.log


TH = words("th")
EVIL = '<img src=x onerror="document.title=1"><b>&amp;</b>'


# ================================================================ the bar


@pytest.mark.parametrize("state,text,sub,view,says", [
    ("idle", "", "", "field", ""), ("listening", "ฟังอยู่", "", "line", "ฟังอยู่"), ("thinking", "กำลังคิด", "", "line", "กำลังคิด"),
    ("acting", "คลิก ส่ง", "3", "line", "คลิก ส่ง" + TH["step_n"].format(3)), ("paused", "หยุดก่อน", "กดเพื่อทำต่อ", "line", "หยุดก่อนกดเพื่อทำต่อ"),
    ("done", TH["done"], "", "line", TH["done"]), ("done", TH["stopped"], "", "line", TH["stopped"]), ("acting", "รอคุณกด", "รอคุณกด", "line", "รอคุณกด")])
async def test_each_state_shows_what_the_core_says(bar, state, text, sub, view, says):
    bar.send("state", state=state, text=text, sub=sub)
    await bar.until(f"document.body.classList.contains('{view}') && $('#line').textContent === {json.dumps(says)}")
    buttons = await bar.js("Object.entries(buttons).filter(([, b]) => !b.classList.contains('off')).map(([n]) => n)")
    assert buttons == {"idle": ["mic", "more"], "listening": ["mic", "stop"], "paused": ["go", "stop"], "done": []}.get(state, ["stop"])


async def test_a_caption_that_is_cut_calls_up_no_tooltip(bar):
    """WebKit shows cut words whole in a tooltip and leaves it there while the mouse rests. It lay on "The table is saved as …"."""
    bar.send("state", state="acting", text="พิมพ์ “" + "ยาวมาก " * 40 + "”", sub="3")
    await bar.until("document.body.classList.contains('cut') || document.querySelector('.cut')")
    below = """(() => { const r = $('#words').getBoundingClientRect(); let e = document.elementFromPoint(r.x + 20, r.y + r.height / 2), out = [];
                 for (; e; e = e.parentElement) out.push(getComputedStyle(e).textOverflow); return out; })()"""
    assert (found := await bar.js(below)) and "ellipsis" not in found


async def test_a_state_without_text_still_says_something(bar):
    bar.send("state", state="thinking")
    await bar.until(f"$('#words').textContent === {json.dumps(TH['working'])}")
    bar.send("state", state="error", text="", sub="")
    await bar.until(f"$('#card').textContent.includes({json.dumps(TH['unknown'])})")


async def test_heard_words_settle_without_splitting_a_letter_from_its_marks(bar):
    bar.send("mic", on=True, available=True)
    for text in ("เปิดเมล", "เปิดเมลที่", "เปิดเมลที่นี่"):
        bar.send("transcript", text=text, final=False)
    await bar.until("$('#words').textContent === 'เปิดเมลที่นี่'")
    settled, still_open = await bar.js("[...document.querySelectorAll('#words bdi')].map((b) => b.textContent)")
    assert (settled, still_open) == ("เปิดเมลที่", "นี่")
    bar.send("transcript", text="เปิดเมลที", final=False)
    bar.send("transcript", text="เปิดเมลทิ้", final=False)                     # the vowel changed: its letter is open too
    assert await bar.until("$('#words bdi').textContent === 'เปิดเมล'")
    bar.send("transcript", text="เปิดเมลทิ้ง", final=True)
    await bar.until("$('#words bdi').textContent === 'เปิดเมลทิ้ง'")


async def test_text_from_elsewhere_is_only_text(bar):
    bar.send("say", text=EVIL)
    bar.send("state", state="acting", text=EVIL, sub="1")
    bar.send("confirm", id="c", title=EVIL, detail=EVIL + "\n" + EVIL, kind="send", seconds=None, offer_all=False)
    await bar.until("$('#card .choices')")
    assert await bar.js("document.querySelectorAll('img, #card b b, #bubble *').length") == 0 and await bar.js("document.title") == "Khubin"
    assert await bar.js("$('#bubble').textContent") == EVIL and await bar.js("$('.where').textContent") == EVIL


async def test_a_note_folds_away_when_clicked_and_by_itself(bar):
    bar.send("say", text="สวัสดี")
    await bar.until("$('#bubble').classList.contains('on')")
    await bar.js("$('#bubble').click()")
    await bar.until("!$('#bubble').classList.contains('on')")
    assert await bar.js("[readingTime('สั้น ๆ'), readingTime('x'.repeat(200)), readingTime('x'.repeat(5000))]") == [6000, 14000, 25000]


CONFIRM = {"id": "c1", "title": "จะส่งแล้ว", "detail": "ปุ่ม “ส่ง” ใน เมล\nTo: a@b.c", "kind": "send", "seconds": None, "offer_all": False}


async def test_a_card_cannot_be_answered_by_accident(bar):
    bar.send("state", state="confirm", text="x")
    bar.send("confirm", **CONFIRM)
    await bar.until("$('#card .choices')")
    await bar.js("it.press(t('yes'))")
    await bar.js("it.key(document.body, 'Enter')")
    await asyncio.sleep(0.2)
    assert not bar.got("answer")
    await bar.until("!$('#card').classList.contains('fresh')")
    await bar.js("it.button(t('yes')).dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 }))")     # let go on it, but pressed elsewhere
    assert not bar.got("answer")
    bar.send("confirm", **{**CONFIRM, "id": "c2"})                              # another question in the same place: it begins again
    await bar.until("$('#card').classList.contains('fresh')")
    await bar.js("it.press(t('yes'))")
    await asyncio.sleep(0.45)
    assert not bar.got("answer")
    await bar.js("it.press(t('yes'))")
    assert await bar.heard("answer") == {"id": "c2", "yes": True, "all": False}
    assert not await bar.js("S.card")


async def test_one_yes_for_all_and_no_never_means_all(bar):
    for yes, name in ((True, "yes"), (False, "no")):
        bar.send("confirm", **{**CONFIRM, "offer_all": True, "kind": "delete"})
        await bar.until("$('.tick') && !$('#card').classList.contains('fresh')")
        await bar.js("$('.tick input').click()")
        await bar.js(f"it.press(t('{name}'))")
        assert await bar.heard("answer", count=1 if yes else 2) == {"id": "c1", "yes": yes, "all": yes}


async def test_a_command_shows_every_sign_that_could_deceive(bar):
    bar.send("confirm", **{**CONFIRM, "kind": "command", "detail": "echo a‮gnp.exe​\nrm -rf /tmp/x"})
    await bar.until("$('.thing.code')")
    assert await bar.js("[...document.querySelectorAll('.thing mark')].map((m) => m.textContent)") == ["U+202E", "U+200B", "U+00A0"]      # the last one looks like a space
    assert await bar.js("document.querySelectorAll('.many p').length") == 2
    bar.send("confirm", **{**CONFIRM, "kind": "command", "detail": "\n".join(f"line {n}" for n in range(40))})
    more = await bar.until("it.see($('.below')) && $('.below').textContent")
    assert more == TH["more_lines"].format(29) and await bar.js("$('#card').offsetHeight < 420")      # numbered lines: 11 can be read whole
    await bar.js("$('.many').scrollTo(0, 99999)")
    await bar.until("!it.see($('.below'))")


async def test_the_countdown_counts_and_ends_with_the_card(bar):
    bar.send("confirm", **{**CONFIRM, "seconds": 9})
    first = int(await bar.until("$('.count')?.textContent.match(/\\d+/)?.[0]"))
    assert first in (7, 8, 9)
    await bar.until(f"$('.count').textContent === t('ask_countdown', {first - 2})", 4)
    bar.send("close_card", id="another")
    await asyncio.sleep(0.1)
    assert await bar.js("S.card.id") == "c1"
    bar.send("close_card", id="c1")
    await bar.until("!S.card && !$('#card').classList.contains('on')")


async def test_a_question_is_answered_with_enter_but_not_while_composing(bar):
    bar.send("state", state="ask", text="คนไหนครับ?")
    bar.send("ask", id="a1", text="คนไหนครับ?")
    await bar.until("$('.answer textarea')")
    assert await bar.js("$('.answer button').disabled")
    await bar.js("it.write($('.answer textarea'), 'ฝ่ายขาย')")
    await bar.js("it.key($('.answer textarea'), 'Enter', { isComposing: true })")
    await bar.js("it.key($('.answer textarea'), 'Enter', { shiftKey: true })")
    assert not bar.got("reply")
    await bar.js("it.key($('.answer textarea'), 'Enter')")
    assert await bar.heard("reply") == {"id": "a1", "text": "ฝ่ายขาย"}


async def test_a_problem_offers_to_try_again(bar):
    for name, event in (("retry", "resume"), ("close", None)):
        bar.send("state", state="error", text="หาปุ่มไม่เจอ", sub="ลองใหม่ในอีกสักครู่")
        await bar.until("$('.head.wrong') && !$('#card').classList.contains('fresh')")
        await bar.js(f"it.press(t('{name}'))")
        if event:
            await bar.heard(event)
        await bar.until("!S.card")
        bar.send("state", state="idle")
    assert len(bar.got("resume")) == 1
    bar.send("state", state="error", text="ครบโควตา", sub="")
    await bar.until("S.card")
    bar.send("state", state="thinking", text="กำลังคิด")                         # a new request has begun
    await bar.until("!S.card")


async def test_a_command_that_the_person_has_to_run_can_be_copied(bar):
    bar.send("state", state="error", text=TH["own_brain"], sub=TH["own_brain_sub"])
    await bar.until("$('#card .code')?.textContent === 'khubin doctor' && it.button(t('copy'))")
    await bar.js("it.press(t('copy'))")
    assert await bar.heard("copy") == {"text": "khubin doctor"} and await bar.js("$('#card .code button').title") == TH["copied"]


async def test_a_spot_with_a_circle_is_the_persons_turn(bar):
    bar.send("state", state="acting", text="กดปุ่มนี้", sub=TH["waiting_you"])
    await bar.until("document.body.classList.contains('waiting') && !document.body.classList.contains('busy')")


async def test_a_problem_is_told_once_also_while_listening(bar):
    bar.send("mic", on=True, available=True)
    bar.send("state", state="error", text="หาปุ่มไม่เจอ", sub="")
    await bar.until("S.card")
    assert await bar.js("$('#line').textContent") == TH["listening"] and "หาปุ่มไม่เจอ" in await bar.js("$('#card').textContent")


async def test_the_menu_shows_usage_and_opens_the_settings(bar):
    bar.send("usage", limit="five_hour", used=0.914, resets_at=round(time.time()) + 3600, warning=True)
    bar.send("hotkey", text="super+j")
    await bar.until("document.body.classList.contains('warned')")
    await bar.js("buttons.more.click()")
    text = await bar.until("$('#menu').classList.contains('on') && $('#menu').textContent")
    assert "91%" in text and "Super+J" in text and await bar.js("$('.meter i').style.width") == "91%"
    await bar.js("it.press($('#menu button'))")
    await bar.heard("open_settings")
    bar.send("usage", limit="", used=None, resets_at=None, warning=False)
    await bar.js("buttons.more.click()")
    await bar.until("$('#menu').classList.contains('on') && !$('.usage')")


async def test_a_new_version_is_a_dot_and_the_first_line_of_the_menu(bar):
    first = "$('#menu').classList.contains('on') && $('#menu button').textContent"
    bar.send("update", possible=False, state="")
    await bar.js("buttons.more.click()")
    assert await bar.until(first) == TH["settings"] and not await bar.js("document.body.classList.contains('newer')")
    bar.send("update", possible=True, state="new", version="2.10", news={"th": "เร็วขึ้น"})
    await bar.until("document.body.classList.contains('newer')")
    await bar.js("toggleMenu(false)")
    await bar.js("buttons.more.click()")
    assert await bar.until(first) == TH["update_to"].format("2.10")
    await bar.js("it.press($('#menu button'))")
    assert await bar.heard("update") == {"do": "install"}
    bar.send("update", possible=True, state="fetching", version="2.10", share=0.2)
    await bar.until("!document.body.classList.contains('newer')")


async def test_writing_is_reported_only_while_there_is_text(bar):
    await bar.js("useField()")
    await asyncio.sleep(0.1)
    assert not bar.got("drafting")
    await bar.js("it.write(field.box, 'a')")
    await bar.js("it.write(field.box, 'ab')")
    assert await bar.heard("drafting") == {"on": True}
    await bar.js("it.write(field.box, '')")
    assert await bar.heard("drafting", count=2) == {"on": False}
    await bar.js("it.write(field.box, '')")
    await asyncio.sleep(0.1)
    assert len(bar.got("drafting")) == 2


async def test_old_requests_come_back_with_the_arrow_and_the_draft_is_kept(bar):
    for text in ("one", "two", "two"):
        await bar.js(f"useField(), it.write(field.box, '{text}'), it.key(field.box, 'Enter')")
    assert [p["text"] for p in bar.got("submit")] == ["one", "two", "two"] and await bar.js("asked") == ["one", "two"]
    await bar.js("useField(), it.write(field.box, 'draft'), field.box.setSelectionRange(0, 0)")
    seen = []
    for k in ("ArrowUp", "ArrowUp", "ArrowUp", "ArrowDown", "ArrowDown"):
        await bar.js(f"it.key(field.box, '{k}')")
        seen.append(await bar.js("field.text"))
    assert seen == ["two", "one", "one", "two", "draft"]
    await bar.js("it.key(field.box, 'Escape')")
    await bar.heard("drop_focus")
    assert await bar.js("field.text") == "draft"


async def test_a_long_draft_grows_to_six_lines_and_then_scrolls(bar):
    for lines, high in ((1, 44), (3, 92), (6, 164), (9, 164)):
        await bar.js(f"useField(), it.write(field.box, {json.dumps(chr(10).join('บรรทัด' for _ in range(lines)))})")
        await bar.until(f"capsule.style.getPropertyValue('--h') === '{high}px' && field.box.classList.contains('long') === {json.dumps(lines > 6)}")


async def test_closed_the_bar_becomes_a_badge_while_something_runs(bar):
    bar.send("state", state="acting", text="คลิก ส่ง", sub="2")
    bar.send("shut")
    await bar.until("document.body.classList.contains('badge')")
    assert await bar.js("[capsule.style.getPropertyValue('--w'), capsule.style.getPropertyValue('--h')]") == ["54px", "54px"]
    before = len(bar.got("gone"))
    bar.send("state", state="idle")
    await bar.heard("gone", count=before + 1)
    bar.send("say", text="ใกล้ครบโควตา Claude แล้ว")                              # closed, but the person has to hear this
    await bar.heard("here")
    bar.send("confirm", **CONFIRM)                                               # and for this the bar comes back
    await bar.heard("open")
    await bar.until("document.body.classList.contains('line') || document.body.classList.contains('field')")


async def test_a_button_is_not_rebuilt_under_the_mouse(bar):
    bar.send("mic", on=True, available=True)
    await bar.until("buttons.mic.classList.contains('on')")
    await bar.js("globalThis.before = buttons.mic.firstChild")
    for n in range(5):
        bar.send("transcript", text="คำ" * (n + 1), final=False)
    await bar.until("$('#words').textContent === 'คำคำคำคำคำ'")
    assert await bar.js("before === buttons.mic.firstChild && before.isConnected")


async def test_the_person_can_say_something_else_while_a_step_waits(bar):
    bar.send("state", state="confirm", text="x")
    bar.send("confirm", **CONFIRM)
    await bar.until("S.card")
    await bar.js("useField(), it.write(field.box, 'เปลี่ยนเป็นวันศุกร์'), it.key(field.box, 'Enter')")
    assert await bar.heard("submit") == {"text": "เปลี่ยนเป็นวันศุกร์"} and not bar.got("answer")


async def test_a_window_that_glides_under_the_hand_is_not_dragged(bar):
    """The window moves and the mouse does not: for the page it is somewhere else, on the screen it is not. The click is a click."""
    hand = "capsule.dispatchEvent(new PointerEvent('pointer{}', {{ bubbles: true, button: 0, pointerId: 1, clientX: {}, screenX: {} }}))"
    await bar.js("void (capsule.setPointerCapture = () => {})")                   # it knows of no pointer 1
    for n, moved in enumerate(((120, 700), (200, 780)), 1):                       # some systems notice too late where the window is now: then it is the other way round
        for x, there in (("down", (200, 700)), ("move", moved), ("up", moved)):
            await bar.js(hand.format(x, *there))
        await bar.heard("want_focus", count=n)
        assert not bar.got("drag")
        await bar.js("leave()")
    for x, there in (("down", (200, 700)), ("move", (212, 712)), ("up", (212, 712))):              # and here the hand moves
        await bar.js(hand.format(x, *there))
    assert (await bar.heard("drag"))["width"] > 0


async def test_without_a_microphone_the_button_says_so(bar):
    bar.send("mic", on=False, available=False)
    await bar.until(f"buttons.mic.getAttribute('aria-label') === {json.dumps(TH['no_mic'])}")
    await bar.js("buttons.mic.click()")
    assert await bar.heard("mic") == {"on": True}
    assert await bar.js("S.state") == "idle"                                     # it does not pretend to listen


# ---- into which device they speak


def listens(bar, device=""):
    """device: phone or laptop, "" for this computer."""
    bar.send("mic", on=True, available=True, **{"from": device})
    bar.send("state", state="listening", text=TH["listening"], sub="")


def reads(text):
    return f"$('#line').textContent === {json.dumps(text)}"


DRAWN = "[...buttons.mic.querySelectorAll('svg')].map((x) => x.getAttribute('class')).join()"         # on the button for the microphone
CORNERS = "((e) => { const r = e.getBoundingClientRect(); return [r.x, r.y, r.x + r.width, r.y + r.height]; })"
AT_REST = "document.getAnimations().every((a) => a.playState !== 'running' || a.effect.getComputedTiming().iterations === Infinity)"


@pytest.mark.parametrize("device", ["phone", "laptop"])
async def test_the_microphone_of_another_device_has_a_picture_and_words_of_its_own(bar, device):
    """The ordinary one lit up, and they thought that the microphone of this computer had been opened too."""
    listens(bar, device)
    picture = f"it.see(buttons.mic) && buttons.mic.classList.contains('on') && {DRAWN} === 'icon {device}'"
    await bar.until(f"{reads(TH['listening_' + device])} && {picture}")
    assert await bar.js("[buttons.mic.title, buttons.mic.getAttribute('aria-label')]") == [TH["mic_off_" + device]] * 2
    bar.send("transcript", text="เปิดเมล", final=False)
    await bar.until(f"{reads('เปิดเมล')} && {picture}")
    bar.send("state", state="acting", text="คลิก ส่ง", sub="")                       # a request runs, and the microphone stays open
    await bar.until(f"{reads('คลิก ส่ง')} && {picture}")
    bar.send("state", state="error", text="หาปุ่มไม่เจอ", sub="")
    await bar.until(f"{reads(TH['listening_' + device])} && {picture}")
    await bar.js("buttons.mic.click()")
    assert await bar.heard("mic") == {"on": False}
    assert await bar.js(f"[{DRAWN}, buttons.mic.title]") == ["icon mic", TH["mic_on"]]                      # what it does now
    listens(bar)
    await bar.until(f"{reads(TH['listening'])} && {DRAWN} === 'icon mic'")


async def test_the_text_field_shows_the_phone_too(bar):
    listens(bar, "phone")
    await bar.js("useField()")
    await bar.until(f"field.box.placeholder === {json.dumps(TH['listening_phone'])} && it.see($('.phone', buttons.mic))")
    bar.send("state", state="acting", text="คลิก ส่ง", sub="3")
    await bar.js("useField()")                                                       # to add something
    await bar.until(f"field.box.placeholder === {json.dumps(TH['placeholder_more'])} && it.see(buttons.stop) && it.see($('.phone', buttons.mic))")
    bar.send("mic", on=False, available=True, **{"from": ""})
    await bar.until("!it.see(buttons.mic)")
    bar.send("state", state="idle")
    await bar.until(f"field.box.placeholder === {json.dumps(TH['placeholder'])} && it.see($('.mic', buttons.mic))")


async def test_the_small_badge_shows_the_phone_in_a_corner_of_its_own(bar):
    bar.send("shut")
    listens(bar)
    await bar.until(f"document.body.classList.contains('badge') && capsule.title === {json.dumps(TH['show_bar'])}")
    for device, other in (("phone", "laptop"), ("laptop", "phone")):
        listens(bar, device)
        await bar.until(f"getComputedStyle($('#sign .{device}')).opacity === '1' && getComputedStyle($('#sign .{other}')).opacity === '0'")
        assert await bar.js("capsule.title") == f"{TH['listening_' + device]} · {TH['show_bar']}"
        await bar.until(f"getComputedStyle(capsule).width === '54px' && {AT_REST}")
        badge, halo, (left, top, right, bottom) = await bar.js(f"[capsule, $('#halo'), $('#sign .{device} path')].map({CORNERS})")
        x, y = (badge[0] + badge[2]) / 2, (badge[1] + badge[3]) / 2
        assert ((halo[0] + halo[2]) / 2, (halo[1] + halo[3]) / 2) == pytest.approx((x, y), abs=0.3), "it pushes nothing aside"
        assert right < x and top > y and (x - left) ** 2 + (bottom - y) ** 2 < 26 ** 2, "below on the left, and all of it inside"
    bar.send("mic", on=False, available=True, **{"from": ""})
    bar.send("state", state="acting", text="x")
    await bar.until("getComputedStyle($('#sign .laptop')).opacity === '0'")


# ---- what they have said is still being worked on


async def test_a_quiet_sign_says_that_a_slower_recogniser_is_still_at_work(bar):
    listens(bar)
    ours, theirs = "เปิดเมลจากคุณสมชายแล้วตอบว่าโอเค", "เปิดเมลคุณสมชาย ตอบ OK"
    bar.send("transcript", text="เปิดเมลจาก", final=False)
    bar.send("transcript", text=ours, final=False, wait=True)
    await bar.until(f"getComputedStyle($('#words .more')).opacity === '1' && document.body.classList.contains('busy') && {AT_REST}")
    assert await bar.js("[...document.querySelectorAll('#words bdi')].map((b) => b.textContent)") == [ours, "", ""], "nothing of it is half heard"
    wide = await bar.js("(globalThis.dots = $('#words .more'), capsule.offsetWidth)")
    bar.send("usage", limit="", used=0.5, resets_at=None, warning=False)
    assert await bar.js("dots.isConnected") and wide > 300, "whatever else is told does not make them come anew"
    bar.send("transcript", text=theirs, final=True)
    bar.send("state", state="thinking", text=TH["looking"], sub="")
    seen = []
    while len(seen) < 20:
        seen.append(await bar.js("[$('#words').textContent, dots.isConnected, capsule.offsetWidth]"))
        await asyncio.sleep(0.02)
    assert seen == [[theirs, False, wide]] * 20, "the words that count are shorter, and nothing jumps"
    await bar.until(f"{reads(TH['looking'])} && capsule.offsetWidth < 260")


async def test_one_of_the_dots_can_always_be_seen(bar):
    listens(bar)
    bar.send("transcript", text="เปิดเมล", final=False, wait=True)
    await bar.until("getComputedStyle($('#words .more')).opacity === '1'")
    seen = []
    for _ in range(30):
        seen.append(await bar.js("Math.max(...[...document.querySelectorAll('#words .more i')].map((i) => getComputedStyle(i).opacity))"))
        await asyncio.sleep(0.05)
    assert min(seen) > 0.7, seen


async def test_the_words_stay_as_long_as_they_are_worked_on(bar):
    listens(bar)
    bar.send("state", state="acting", text="คลิก ส่ง", sub="3")
    bar.send("transcript", text="แล้วเปิดปฏิทินด้วย", final=False, wait=True)
    await asyncio.sleep(1.9)
    assert await bar.js("$('#words').textContent") == "แล้วเปิดปฏิทินด้วย"                      # otherwise they give way to the steps after 1.6 s
    bar.send("transcript", text="", final=True)                                          # stopped: it is called off
    await bar.until("$('#line').textContent.startsWith('คลิก ส่ง') && !$('#words .more')")


async def test_what_is_worked_on_can_be_stopped_with_the_microphone_off(bar):
    """They have let go of the button on the phone. For eight seconds nothing was to be seen of a request that would begin then."""
    bar.send("mic", on=False, available=True, **{"from": ""})
    bar.send("state", state="idle", text="", sub="")
    bar.send("transcript", text="แล้วเปิดปฏิทินด้วย", final=False, wait=True)
    await bar.until("$('#words').textContent == 'แล้วเปิดปฏิทินด้วย' && $('#stop').getBoundingClientRect().width > 0 && getComputedStyle($('#stop')).visibility == 'visible'")


async def test_without_motion_the_dots_stand_still():
    async with chrome() as b:
        p = await opened(lambda: InChrome(b), "bar")
        await p.page.emulate_media(reduced_motion="reduce")
        p.send("open", focus=False)
        p.send("transcript", text="เปิดเมล", final=False, wait=True)
        await p.until("$('#words .more')")
        parts = "['#words .more', '#words .more i', '.mark .front'].map((e) => getComputedStyle($(e)))"
        assert await p.js(f"{parts}.map((s) => [s.opacity, s.animationName])") == [["1", "none"]] * 3
        await p.stop()


async def test_without_motion_nobody_reads_how_far_an_attempt_is():
    """A third of the line, which should run to and fro, stood still as if a third were done."""
    async with chrome() as b:
        p = await opened(lambda: InChrome(b), "settings")
        p.send("settings", values=DEFAULTS, options={"mics": []})
        who_hears(p, "connecting")
        await section(p, "voice")
        for motion, share in (("no-preference", 0.3), ("reduce", 1)):
            await p.page.emulate_media(reduced_motion=motion)
            assert await p.js("$('.loading .meter i').offsetWidth / $('.loading .meter').offsetWidth") == pytest.approx(share, abs=0.02)
        await p.stop()


async def test_an_answer_by_voice_is_shown_while_it_is_worked_on(bar):
    """The question stays open meanwhile. Nothing told them that they had been heard."""
    listens(bar)
    bar.send("state", state="ask", text="คนไหนครับ?")
    bar.send("ask", id="a1", text="คนไหนครับ?")
    bar.send("transcript", text="ฝ่าย", final=False)
    await bar.until(f"{reads(TH['your_turn'])} && document.body.classList.contains('waiting')")
    bar.send("transcript", text="ฝ่ายขาย", final=False, wait=True)
    await bar.until(f"{reads('ฝ่ายขาย')} && $('#words .more') && !document.body.classList.contains('waiting')")
    bar.send("transcript", text="ฝ่ายขายครับ", final=True)
    await bar.until(f"{reads('ฝ่ายขายครับ')} && document.body.classList.contains('waiting')")
    bar.send("state", state="confirm", text="x")                                         # at once the next question: it is their turn again
    await bar.until(reads(TH["your_turn"]), 0.8)


async def test_the_closed_bar_is_there_as_long_as_something_is_worked_on(bar):
    """Whoever speaks into a phone ends the listening there with a tap. Then the words are recognised."""
    bar.send("shut")
    await bar.heard("gone")
    bar.send("transcript", text="เปิดเมล", final=False, wait=True)
    await bar.until("document.body.classList.contains('badge') && document.body.classList.contains('busy')")
    bar.send("transcript", text="เปิดเมล", final=True)
    await bar.heard("gone", count=2)


async def test_whoever_opens_the_bar_and_speaks_sees_what_is_heard(bar):
    """It opens ready to type and the microphone opens by itself. The field, although it was empty, covered every word."""
    await bar.js("useField()")
    listens(bar)
    bar.send("transcript", text="เปิดเมล", final=False)
    await bar.until("document.body.classList.contains('line') && $('#words').textContent === 'เปิดเมล' && it.see($('#words'))")
    await asyncio.sleep(0.3)
    assert await bar.js("document.activeElement === field.box") and not bar.got("drop_focus"), "what they type still goes to the bar"
    await bar.js("it.write(field.box, 'ไม่ใช่')")
    await bar.until("document.body.classList.contains('field') && it.see(buttons.send)")
    bar.send("transcript", text="เปิดเมลจาก", final=False)
    await asyncio.sleep(0.1)
    assert await bar.js("document.body.classList.contains('field') && field.text") == "ไม่ใช่", "and then it is theirs"


async def test_a_spoken_request_is_followed_although_the_bar_has_the_keyboard(bar):
    """The empty field came back and said "add something" as long as the request ran."""
    steps = f"document.body.classList.contains('line') && {reads(TH['looking'])}"
    await bar.js("useField()")
    bar.send("focused", on=True)
    listens(bar, "phone")
    bar.send("transcript", text="เปิดเมล", final=True)
    bar.send("state", state="thinking", text=TH["looking"], sub="")
    await bar.until(steps)
    bar.send("focused", on=False, back=True)                                             # they change the layout of the keyboard
    bar.send("focused", on=True)
    await asyncio.sleep(0.3)
    assert not bar.got("drop_focus") and await bar.js("document.activeElement === field.box"), "what is written meanwhile arrives in it"
    await bar.js("it.write(field.box, 'ก')")
    await bar.until("document.body.classList.contains('field') && field.text === 'ก'")
    await bar.js("it.write(field.box, '')")
    await bar.until(steps)
    await bar.js("useField()")                                                           # a click on the bar: they want to add something
    await bar.until(f"document.body.classList.contains('field') && field.box.placeholder === {json.dumps(TH['placeholder_more'])}")
    bar.send("state", state="done", text=TH["done"])
    bar.send("state", state="thinking", text=TH["looking"], sub="")                      # and the next one
    await bar.until(steps)
    bar.send("state", state="done", text=TH["done"])
    await bar.until(reads(TH["done"]))
    listens(bar, "phone")
    await bar.until(f"document.body.classList.contains('field') && field.box.placeholder === {json.dumps(TH['listening_phone'])}")


async def test_quick_steps_are_not_covered_by_the_words_that_asked_for_them(bar):
    """There is time to read what was understood. Every step had made that time begin anew, and as long as they came quickly none was seen."""
    bar.send("mic", on=True, available=True, **{"from": ""})
    bar.send("transcript", text="ใส่ส่วนลดแล้วบันทึก", final=True)
    bar.send("state", state="thinking", text=TH["looking"], sub="")
    await bar.until(f"$('#words').textContent === 'ใส่ส่วนลดแล้วบันทึก'")
    for n in range(1, 9):
        bar.send("state", state="acting", text=f"คลิก {n}", sub="")
        await asyncio.sleep(0.25)
    assert await bar.js("$('#words').textContent") == "คลิก 8"


async def test_what_was_said_a_moment_ago_can_be_read_although_a_request_begins(bar):
    """That a service does not listen is found out just when the sentence goes on without it. The bar had said so for a fifth of a second, and then not again for an hour."""
    on = "$('#bubble').classList.contains('on')"
    for rest, stays in ((0, True), (1.2, False)):
        bar.send("state", state="listening", text=TH["listening"], sub="")
        bar.send("say", text="ไม่มีใครตอบที่ 192.168.1.20:8080 ตอนนี้คู่บินฟังเองแทน")
        await bar.until(on)
        await asyncio.sleep(rest)
        bar.send("transcript", text="เปิดเมล", final=True)
        bar.send("state", state="thinking", text=TH["looking"], sub="")
        await bar.until("S.state === 'thinking'")
        await asyncio.sleep(0.5)
        assert await bar.js(on) is stays, "what was said earlier goes when something new begins"
        bar.send("state", state="idle", text="", sub="")
        await bar.until("S.state === 'idle'")


async def test_only_what_can_be_seen_takes_the_mouse(bar):
    bar.send("say", text="สวัสดี")
    await bar.until("$('#bubble').classList.contains('on')")
    await asyncio.sleep(0.4)
    until = time.monotonic() + 0.5 * SLOW
    while True:                                     # it glides, and is told anew when it has arrived
        await asyncio.sleep(0.1)
        rects = bar.got("shape")[-1]["rects"]
        seen = await bar.js("[capsule, bubble].map((e) => { const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map(Math.round); })")
        if [[round(r[n]) for n in "xywh"] for r in rects] == seen or time.monotonic() > until:
            break
    assert [[round(r[n]) for n in "xywh"] for r in rects] == seen


async def test_the_mouse_can_be_told_to_a_page_that_does_not_notice_it(bar):
    """On a Mac it hears nothing of the mouse while another program has the keyboard."""
    colour = "getComputedStyle(buttons.mic).backgroundColor"
    plain = await bar.js(colour)
    x, y = await bar.js("(() => { const r = buttons.mic.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
    bar.send("mouse", x=x, y=y)
    await bar.until(f"S.hover && fold.classList.contains('on') && {colour} !== {json.dumps(plain)}")
    bar.send("mouse", x=x - 100, y=y)                                            # beside the button, still on the capsule
    await bar.until(f"S.hover && {colour} === {json.dumps(plain)}")
    bar.send("mouse")
    await bar.until("!S.hover && !fold.classList.contains('on') && !document.querySelector('.hover')")


async def test_the_messages_go_their_way_in_a_view_of_windows_too():
    async with chrome() as b:
        p = await opened(lambda: AsInWebView2(b), "bar", "en")
        p.send("open", focus=False)
        await p.until("document.body.className === 'field'")
        await p.js(f"(field.put({json.dumps(EVIL)}), field.give())")
        assert await p.heard("submit") == {"text": EVIL}
        assert (await p.js("getComputedStyle(capsule).boxShadow")).endswith("0px 1px 2px 0px")      # its window ends 3 px beside it
        await p.stop()
        assert not p.got("problem"), p.log


async def test_the_pages_know_when_the_person_wants_no_motion(bar):
    assert await bar.js("calm.matches") is CALM


async def test_the_language_changes_at_once(bar):
    bar.send("words", words=words("en"), language="en")
    await bar.until(f"field.box.placeholder === {json.dumps(words('en')['placeholder'])} && document.documentElement.lang === 'en'")


# ================================================================ the settings


async def section(p, name):
    await p.js(f"document.querySelector('[data-section={name}]').click()")


@pytest.mark.parametrize("where,label,press,sent", [
    ("general", "set_language", "English", ("language", "en")), ("general", "set_position", TH["pos_left"], ("position", "left")),
    ("work", "set_model", TH["model_careful"], ("model", "careful")), ("work", "set_speed", TH["speed_fast"], ("speed", "fast")),
    ("safety", "set_confirm", TH["confirm_countdown"], ("confirm", "countdown")), ("voice", "set_listen", None, ("listen_on_open", False)),
    ("voice", "set_early", None, ("start_early", False)), ("voice", "set_sense", TH["sense_high"] + TH["sense_high_sub"], ("sensitivity", "high")),
    ("about", "set_debug", None, ("debug_log", True))])
async def test_every_choice_is_told_at_once(settings, where, label, press, sent):
    await section(settings, where)
    here = f"it.row({json.dumps(TH[label])})"
    await settings.js(f"it.press([...{here}.querySelectorAll('button')].find((b) => {json.dumps(press)} === null || b.textContent.trim() === {json.dumps(press)}))")
    assert await settings.heard("set") == {"key": sent[0], "value": sent[1]}
    assert await settings.js(f"it.row({json.dumps(TH[label])}).querySelector('[aria-checked=true]') !== null") is (sent[1] is not False)
    settings.send("settings", values=DEFAULTS, options={"mics": [], "version": "1", "log": "x"})       # the core refused it
    back = {True: "true", False: "false"}.get(DEFAULTS[sent[0]])
    if back:
        await settings.until(f"it.row({json.dumps(TH[label])}).querySelector('[role=switch]').getAttribute('aria-checked') === '{back}'")


async def test_only_the_models_that_there_are_can_be_chosen(settings):
    named = f"[...it.row({json.dumps(TH['set_model'])}).querySelectorAll('button')].map((b) => b.textContent)"
    for models, offered in ((None, ("standard", "careful", "light")), ([], ("standard", "careful", "light")), (["standard", "light"], ("standard", "light"))):
        settings.send("settings", values=DEFAULTS, options={"mics": [], "version": "1", "log": "x", **({} if models is None else {"models": models})})
        await section(settings, "general")
        await section(settings, "work")
        assert await settings.js(named) == [TH["model_" + m] for m in offered], models


async def test_the_arrow_keys_move_a_choice(settings):
    await section(settings, "work")
    await settings.js("it.key(document.querySelector('[aria-checked=true]'), 'ArrowDown')")
    await settings.js("it.key(document.querySelector('[aria-checked=true]'), 'ArrowUp')")
    await settings.js("it.key(document.querySelector('[aria-checked=true]'), 'ArrowUp')")
    await settings.heard("set", count=3)
    assert [p["value"] for p in settings.got("set")] == ["careful", "standard", "light"]


async def test_seconds_outside_the_limits_are_explained_and_not_taken(settings):
    settings.send("settings", values={**DEFAULTS, "confirm": "countdown"}, options={})
    await section(settings, "safety")
    await settings.until("it.see(document.querySelector('.stepper'))")
    for typed, good in (("50", False), ("2", False), ("x", False), ("", False), ("12", True)):
        await settings.js(f"it.write(document.querySelector('.stepper input'), '{typed}')")
        problem = await settings.js("document.querySelector('.stepper').closest('.row').querySelector('.problem').textContent")
        assert bool(problem) is not good, typed
    assert settings.got("set") == [{"key": "countdown_s", "value": 12}]
    await settings.js("it.write(document.querySelector('.stepper input'), '99'), document.activeElement.blur()")
    assert await settings.js("document.querySelector('.stepper input').value") == "12"
    settings.send("settings", values=DEFAULTS, options={})
    await settings.until("!it.see(document.querySelector('.stepper'))")                 # nothing counts down when it always asks


async def test_standing_instructions_are_saved_when_the_person_is_done(settings):
    await section(settings, "work")
    await settings.js("it.write(document.querySelector('textarea'), 'ใช้ Chrome')")
    settings.send("settings", values=DEFAULTS, options={})                          # news from the core must not take the text away
    await asyncio.sleep(0.1)
    assert await settings.js("document.querySelector('textarea').value") == "ใช้ Chrome" and not settings.got("set")
    await settings.js("document.activeElement.blur()")
    assert await settings.heard("set") == {"key": "instructions", "value": "ใช้ Chrome"}
    await settings.js("it.write(document.querySelector('textarea'), 'x'.repeat(4001)), document.activeElement.blur()")
    assert "1" in await settings.js("document.querySelector('.note.over').textContent") and len(settings.got("set")) == 1
    await settings.js("it.write(document.querySelector('textarea'), 'ปิดหน้าต่างเลย')")
    settings.send("closing")
    assert await settings.heard("set", count=2) == {"key": "instructions", "value": "ปิดหน้าต่างเลย"}


async def test_colours_by_set_and_by_code(settings):
    await settings.js("it.press(t('theme_sea'))")
    assert (await settings.heard("set"))["value"] == {"background": "#0B2239", "text": "#EAF4FF", "accent": "#4CC2FF"}
    await settings.js("it.write(document.querySelector('.codes input'), '#12')")
    assert await settings.until("document.querySelector('.look').closest('.row').querySelector('.problem').textContent") == TH["theme_bad"]
    await settings.js("it.write(document.querySelector('.codes input'), 'ffffff')")
    assert (await settings.heard("set", count=2))["value"]["background"] == "#FFFFFF"
    await settings.js("it.write(document.querySelectorAll('.codes input')[1], '#FFFFF0'), document.activeElement.blur()")
    assert await settings.until("document.querySelector('.look').closest('.row').querySelector('.problem').textContent") == TH["theme_unclear"]


async def test_programs_to_stay_out_of(settings):
    await section(settings, "safety")
    await settings.heard("programs")
    settings.send("programs", items=[{"name": "ไฟล์", "id": "org.gnome.Nautilus"}, {"name": "Chrome", "id": "google-chrome"}])
    await settings.js("it.write(document.querySelector('.adder input'), 'ไฟล')")
    await settings.until("it.see(document.querySelector('.offers button'))")
    await settings.js("document.querySelector('.offers button').click()")
    assert (await settings.heard("set"))["value"] == [*DEFAULTS["blocked_apps"], "org.gnome.Nautilus"]       # what its windows are called
    assert "ไฟล์" in await settings.js("[...document.querySelectorAll('.chip')].at(-1).textContent")                # what the person calls it
    problem = "document.querySelector('.names').closest('.row').querySelector('.problem').textContent"
    for text, wrong in (("1password", TH["blocked_have"]), ("x" * 101, TH["blocked_long"].format(100)), ("ธนาคาร", "")):
        await settings.js(f"it.write(document.querySelector('.adder input'), {json.dumps(text)}), it.key(document.querySelector('.adder input'), 'Enter')")
        assert await settings.js(problem) == wrong
    assert len(settings.got("set")) == 2 and settings.got("set")[-1]["value"][-1] == "ธนาคาร"
    await settings.js("it.write(document.querySelector('.adder input'), 'chrome'), it.key(document.querySelector('.adder input'), 'Enter')")
    assert (await settings.heard("set", count=3))["value"][-1] == "google-chrome", "also when they write the whole name themselves"
    await settings.js("it.press(t('remove_x', 'Bitwarden'))")
    assert "Bitwarden" not in (await settings.heard("set", count=4))["value"]


async def test_microphones(settings):
    await section(settings, "voice")
    await settings.js(f"it.press({json.dumps(TH['set_remote'])})")                       # no microphone: talk through the phone
    await settings.until("at === 'remote'")
    await section(settings, "voice")
    settings.send("settings", values={**DEFAULTS, "mic": "gone"}, options={"mics": [{"id": "m1", "name": "Webcam"}]})
    await settings.until(f"it.button('Webcam') && document.body.textContent.includes({json.dumps(TH['mic_missing'])})")
    await settings.js("it.press('Webcam')")
    assert await settings.heard("set") == {"key": "mic", "value": "m1"}


# ---- numbers


NUMBERS = {"mic_off_s": ("voice", "set_quiet"), "sentence_end_s": ("voice", "set_end"), "answer_wait_s": ("work", "set_answer"), "go_on_after": ("work", "set_rounds"),
           "hand_wait_s": ("work", "set_hand")}


def row_of(key):
    return f"it.row({json.dumps(TH[NUMBERS[key][1]])})"


async def tuned(p, key="mic_off_s", **values):
    """The settings with this number in view."""
    p.send("settings", values={**DEFAULTS, **values}, options={"mics": [{"id": "m", "name": "Webcam"}], "usual": DEFAULTS})
    await section(p, NUMBERS[key][0])
    await p.js("(document.querySelector('.fold').open = true, 1)")
    return row_of(key)


async def test_on_the_way_to_500_lies_a_5_that_was_no_wish(settings):
    """At every digit it would count: with 5 seconds the microphone closes in the middle of their typing."""
    row = await tuned(settings)
    field, hint, problem = f"{row}.querySelector('input')", f"{row}.querySelector('.hint').textContent", f"{row}.querySelector('.problem').textContent"
    assert await settings.js(hint) == TH["set_quiet_sub"].format("1 นาที")
    for text, means in (("5", "5 วินาที"), ("50", "50 วินาที"), ("500", "8 นาที 20 วินาที")):
        await settings.js(f"it.write({field}, '{text}')")
        settings.send("settings", values=DEFAULTS, options={"mics": [], "usual": DEFAULTS})                    # news in the middle of it
        assert await settings.js(f"[{field}.value, {hint}, {problem}]") == [text, TH["set_quiet_sub"].format(means), ""]
    assert not settings.got("set")
    await settings.js("document.activeElement.blur()")
    assert await settings.heard("set") == {"key": "mic_off_s", "value": 500}
    for text in ("4", "3601", "", "x", "1.5"):                       # what cannot be is explained, and the one before stands there again
        await settings.js(f"(it.write({field}, '{text}'), document.activeElement.blur())")
        assert await settings.js(f"[{field}.value, {problem}]") == ["500", TH["number_range"].format("5 วินาที", "1 ชั่วโมง")], text
    await settings.js(f"(it.write({field}, '90'), it.key({field}, 'Enter'))")
    assert await settings.heard("set", count=2) == {"key": "mic_off_s", "value": 90} and await settings.js(f"[{hint}, {problem}]") == [TH["set_quiet_sub"].format("1 นาทีครึ่ง"), ""]
    await settings.js(f"it.write({field}, '45')")
    settings.send("closing")                                        # they close the window without leaving the field
    assert await settings.heard("set", count=3) == {"key": "mic_off_s", "value": 45}
    assert len(settings.got("set")) == 3


@pytest.mark.parametrize("key, begin, up, down", [
    ("mic_off_s", 60, [90, 120, 180], [45, 30, 20]), ("mic_off_s", 100, [120, 180], [90, 60]), ("answer_wait_s", 300, [450, 600, 900], [240, 180, 120]),
    ("go_on_after", 40, [50, 60, 80], [30, 20, 10]), ("sentence_end_s", 0.6, [0.7, 0.8, 0.9, 1], [0.5, 0.4]), ("sentence_end_s", 2.8, [2.9, 3], [2.7, 2.6]), ("hand_wait_s", 1.6, [2, 3, 4], [1, 0.5])])
async def test_the_buttons_of_a_number_lead_to_those_that_people_name(settings, key, begin, up, down):
    row, sent = await tuned(settings, key, **{key: begin}), 0
    for button, way in ((-1, up), (0, down)):                       # plus and minus; and the arrow keys do the same
        for i, value in enumerate(way):
            await settings.js(f"[...{row}.querySelectorAll('.stepper button')].at({button}).click()" if i % 2 else f"it.key({row}.querySelector('input'), '{'ArrowUp' if button else 'ArrowDown'}')")
            sent += 1
            assert await settings.heard("set", count=sent) == {"key": key, "value": value}
        settings.send("settings", values={**DEFAULTS, key: begin}, options={"usual": DEFAULTS})
    assert VALID[key](up[-1]) and VALID[key](down[-1])


@pytest.mark.parametrize("key", NUMBERS)
async def test_a_number_ends_where_the_core_ends_it(settings, key):
    """The page offers what settings.py takes, and nothing else. Between its ends nothing changes its place."""
    row = await tuned(settings, key)
    ends = await settings.js(f"{row}.querySelector('.stepper input').value")
    assert float(ends) == DEFAULTS[key]
    high = await settings.js(f"{row}.offsetHeight")
    for button, arrow in ((0, "ArrowDown"), (-1, "ArrowUp")):
        for _ in range(40):
            await settings.js(f"it.key({row}.querySelector('input'), '{arrow}')")
            if await settings.js(f"[...{row}.querySelectorAll('.stepper button')].at({button}).disabled"):
                break
        last = settings.got("set")[-1]["value"]
        beyond = round(last + (0.1 if isinstance(last, float) or key in ("sentence_end_s", "hand_wait_s") else 1) * (1 if button else -1), 1)
        assert VALID[key](last) and not VALID[key](beyond) and await settings.js(f"{row}.offsetHeight") == high, (last, beyond)
        await settings.js(f"(it.write({row}.querySelector('input'), '{beyond:g}'), document.activeElement.blur())")
        assert await settings.js(f"{row}.querySelector('.problem').textContent") and settings.got("set")[-1]["value"] == last


async def test_who_never_wants_it_off_switches_that_off_and_the_number_is_kept(settings):
    row = await tuned(settings, mic_off_s=300)
    switch, number = f"{row}.querySelector('[role=switch]')", f"it.see({row}.querySelector('.stepper'))"
    place = f"((r, s) => [s.left - r.left, s.top - r.top, r.height].map(Math.round))({row}.getBoundingClientRect(), {switch}.getBoundingClientRect())"        # the page may still be gliding in
    await settings.js("($('#sheet').style.width = '400px', 1)")                             # a narrow window, in which the number stands below its name
    before = await settings.js(place)
    await settings.js(f"it.press({switch})")
    assert await settings.heard("set") == {"key": "mic_off_s", "value": 0} and not await settings.js(number)
    assert await settings.js(f"{row}.querySelector('.hint').textContent") == TH["set_quiet_never"] and await settings.js(place) == before
    settings.send("settings", values={**DEFAULTS, "mic_off_s": 0}, options={"usual": DEFAULTS})
    settings.send("closing")
    assert not await settings.js(number) and len(settings.got("set")) == 1
    await settings.js(f"it.press({switch})")
    assert await settings.heard("set", count=2) == {"key": "mic_off_s", "value": 300} and await settings.js(number)


async def test_back_to_the_usual_values(settings):
    for where, keys in (("sentence_end_s", ("sentence_end_s", "sensitivity", "start_early")), ("hand_wait_s", ("answer_wait_s", "go_on_after", "hand_wait_s"))):
        await tuned(settings, where)
        back = f"it.see(it.button({json.dumps(TH['usual'])}))"
        assert not await settings.js(back), "everything is as usual"
        await tuned(settings, where, sentence_end_s=2, sensitivity="low", start_early=False, answer_wait_s=60, go_on_after=100, hand_wait_s=3)
        before = len(settings.got("set"))
        await settings.js(f"it.press({json.dumps(TH['usual'])})")
        await settings.heard("set", count=before + 3)
        assert settings.got("set")[before:] == [{"key": k, "value": DEFAULTS[k]} for k in keys] and not await settings.js(back)
        await settings.js(f"it.key({row_of(where)}.querySelector('input'), 'ArrowUp')")
        assert await settings.js(back), "and it is there as soon as one of them is another"


# ---- who listens


STATES = ("ours", "known", "missing", "service", "good", "home", "silent", "spoiled", "key", "refused", "gone", "address", "nobody", "offers", "models", "connecting")
SPILLS = """[...document.querySelectorAll('#sheet *')].filter((e) => it.see(e) && e.textContent && !e.matches('svg *, summary small')).filter((e) => {
  const r = e.getBoundingClientRect(), around = (e.closest('.group, .ways button, .word, .wish, .fold') ?? document.querySelector('#sheet')).getBoundingClientRect();
  return r.width && (r.left < around.left - 1 || r.right > around.right + 1 || e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).display !== 'inline');
}).map((e) => e.className + ': ' + e.textContent.slice(0, 40))"""


def who_hears(p, state="ours", language="th", **more):
    p.send("speech", state="fetching" if state == "missing" else "here", share=0.4, why="", mb=665)
    p.send("hearing", **hearing(state, language, **more))


@pytest.mark.parametrize("language", ["th", "en"])
async def test_the_page_about_the_voice_in_every_state(engine, language):
    """Nothing is cut off, nothing sticks out, and what is asked for can be seen without looking for it."""
    p = await opened(engine, "settings", language)
    w = words(language)
    try:
        for state in STATES:
            p.send("settings", values={**DEFAULTS, "language": language}, options={"mics": [{"id": "m", "name": "HD Pro Webcam C920 Digital Stereo (IEC958)"}], "usual": DEFAULTS})
            who_hears(p, state, language)
            await section(p, "voice")
            said = hearing(state, language)
            opens = state in ("spoiled", "key", "refused", "gone", "address", "nobody", "offers", "models", "connecting")
            for change in (False, True) if not opens and state != "missing" else (False,):
                if change:
                    await p.js(f"it.press({json.dumps(w['hear_change'])})")
                seen = await p.js("[...document.querySelectorAll('#sheet *')].filter((e) => !e.children.length && it.see(e)).map((e) => e.textContent).join('\\n')")
                assert not await p.js(SPILLS), (state, change)
                assert (w["set_listen"] in seen) is not (opens or change), f"{state}: what one can choose has the page for itself"
                if opens or change:
                    assert said["page"]["title"] in seen
                    end = await p.js("$('.ends').lastElementChild.getBoundingClientRect().bottom + $('#page').scrollTop")
                    assert end <= 680 or said["chosen"] != "own", f"{state}: its buttons lie {end - 680} px below the edge"
                elif state == "missing":
                    assert "40%" in seen and seen.count(said["page"]["lines"][0]) == 1 and w["hear_change"] not in seen and said["page"]["title"] not in seen
                else:
                    assert said["trouble"] in seen and (w["hear_meanwhile"] in seen) is (state == "silent") and ("$0.21" in seen) is (said["chosen"] == "openrouter") and (w["hear_took"].split("{")[0] in seen) is (said["chosen"] != "own")
                if state == "good" and not change:
                    assert said["said"]["says"] in seen
                await p.js("[...document.querySelectorAll('.fold')].forEach((e) => { e.open = true; })")
                if isinstance(p, InChrome):                     # as small as Panel.SMALLEST lets them make it
                    await p.page.set_viewport_size({"width": 520, "height": 420})
                assert not await p.js(SPILLS), (state, change, "with everything unfolded, and in the smallest window")
                assert (await p.js("$('.fold > summary').offsetHeight") or 0) <= 44, "its name stays in one line"
                if isinstance(p, InChrome):
                    await p.page.set_viewport_size({"width": 900, "height": 680})
        assert not p.got("problem"), p.log
    finally:
        await p.stop()


async def test_changing_who_listens_and_changing_ones_mind(settings):
    who_hears(settings)
    await section(settings, "voice")
    assert await settings.heard("hearing") == {"do": "look"}
    change, close = json.dumps(TH["hear_change"]), json.dumps(TH["close"])
    await settings.js(f"(it.button({change}).focus(), it.press({change}))")
    assert await settings.js("document.activeElement.closest('.ways') !== null"), "the keyboard goes along"
    assert await settings.js("[...document.querySelectorAll('.ways small')].map((e) => e.textContent)[0]") == TH["ai_in_use"]
    await settings.js(f"it.press({close})")
    assert await settings.heard("hearing", count=2) == {"press": "cancel", "value": ""}
    assert await settings.js(f"document.activeElement === it.button({change}) && it.see(it.row({json.dumps(TH['set_listen'])}))")
    await settings.js(f"it.press({change})")
    await settings.js("it.press([...document.querySelectorAll('.ways button')][0])")                        # ours is in use already: that is an answer too
    assert await settings.heard("hearing", count=3) == {"press": "way", "value": "own"}
    who_hears(settings)
    await settings.until(f"it.see(it.button({change})) && !document.querySelector('.ways')")


async def test_a_key_is_tried_and_the_page_says_how_it_went(settings):
    who_hears(settings)
    await section(settings, "voice")
    await settings.js(f"it.press({json.dumps(TH['hear_change'])})")
    await settings.js("it.press([...document.querySelectorAll('.ways button')][1])")
    assert await settings.heard("hearing", count=2) == {"press": "way", "value": "openrouter"}
    who_hears(settings, "key")
    await settings.until("document.activeElement === document.querySelector('.wish input')")                  # whoever comes back with the key only has to paste it
    page = hearing("key", "th")["page"]
    await settings.js(f"it.press({json.dumps(page['main']['text'])})")
    assert await settings.heard("hearing", count=3) == {"press": "page", "value": ""}
    await settings.js("it.write(document.querySelector('.wish input'), 'sk-or-1')")
    await settings.js(f"it.press({json.dumps(page['send'])})")
    assert await settings.heard("hearing", count=4) == {"press": "key", "value": "sk-or-1"}
    who_hears(settings, "connecting")
    await settings.until("$('.loading') && !$('.wish')")
    who_hears(settings, "refused")
    await settings.until("$('.trouble') && document.querySelector('.wish input').value === 'sk-or-1'")       # they see what they have pasted, and that it was no good
    await settings.js("(it.write(document.querySelector('.wish input'), 'sk-or-2'), it.key(document.querySelector('.wish input'), 'Enter'))")
    assert await settings.heard("hearing", count=5) == {"press": "key", "value": "sk-or-2"}
    who_hears(settings, "connecting")
    who_hears(settings, "good")
    says = hearing("good", "th")["said"]["says"]
    assert await settings.until(f"$('.hint.good').textContent === {json.dumps(says)} && !$('.card') && it.see(it.row({json.dumps(TH['set_listen'])}))")


async def test_a_field_is_never_taken_away_by_news(settings):
    """While they write an address, a server is found on this computer, the one in use breaks down, and another one costs something. It was drawn anew, and
    the next letter took the place of everything that stood there."""
    who_hears(settings, "address")
    await section(settings, "voice")
    await settings.until("document.activeElement === document.querySelector('.wish input')")
    await settings.js("(it.write(document.activeElement, '192.168.1.2'), document.activeElement.setSelectionRange(3, 5), globalThis.mine = document.activeElement, 1)")
    ready = f"it.button({json.dumps(hearing('address', 'th')['page']['send'])})"
    await settings.js(f"(globalThis.button = {ready}, 1)")
    for news in ({}, {"page": {**hearing("offers", "th")["page"]}}, {"page": {**hearing("offers", "th")["page"], "trouble": "ไม่ตอบ"}}, {"trouble": "ไม่ตอบ"}, {"page": hearing("address", "th")["page"]}):
        who_hears(settings, "address", **news)
        for name in ("ai", "usage"):
            settings.send(name, **{"ai": {"chosen": "", "own": False, "ways": [], "said": None, "page": None}, "usage": {"used": 0.4}}[name])
        assert await settings.js("[document.activeElement === mine, mine.isConnected, mine.value, mine.selectionStart, mine.selectionEnd]") == [True, True, "192.168.1.2", 3, 5], news
        assert await settings.js(f"{ready} === button"), "and the button is not made anew under the mouse"
        assert await settings.js("Boolean($('.few'))") is ("offers" in news.get("page", {})) and await settings.js("Boolean($('.trouble'))") is ("trouble" in news.get("page", {}))
    await settings.js(f"it.press({ready[10:-1]})")
    assert json.loads((await settings.heard("hearing", count=2))["value"]) == {"address": "192.168.1.2", "key": "", "model": ""}


async def test_who_begins_to_write_at_once_goes_on_in_the_same_field(settings):
    """The keyboard came a moment after the page, and to the first empty field: by then that was the second one. Of an address one letter stayed."""
    who_hears(settings)
    await section(settings, "voice")
    await settings.js(f"it.press({json.dumps(TH['hear_change'])})")
    news = json.dumps({"e": "hearing", "p": hearing("address", "th")})
    await settings.js(f"(T.receive({json.dumps(news)}), globalThis.first = document.activeElement, it.write(first, '1'), 1)")
    await asyncio.sleep(0.1)
    assert await settings.js("[document.activeElement === first, first.placeholder]") == [True, hearing("address", "th")["page"]["fields"][0]["text"]]
    button = f"it.button({json.dumps(hearing('address', 'th')['page']['other']['text'])})"
    back = f"Math.round({button}.getBoundingClientRect().top - first.getBoundingClientRect().top)"           # the page itself may still be gliding into its place
    with_connect = await settings.js(back)
    await settings.js("it.write(first, '')")
    assert await settings.js(back) == with_connect, "the button beside it stays where it is when the one to connect comes"


async def test_what_was_wrong_is_written_anew_where_it_stands(settings):
    """Nobody is there at this address: the keyboard stood in the empty field for a key."""
    page = hearing("address", "th")["page"]
    for n, field in enumerate(("address", "key")):
        who_hears(settings, "address")
        await section(settings, "voice")
        await settings.js(f"it.write(document.querySelectorAll('.wish input')[{n}], '192.168.1.2')")
        who_hears(settings, "connecting")
        who_hears(settings, "address", page={**page, "trouble": "ไม่ตอบ"})
        assert await settings.until("$('.trouble') && document.activeElement.placeholder") == page["fields"][n]["text"], field
        who_hears(settings)                                     # back to the list: what was typed is forgotten
        await settings.js(f"it.press({json.dumps(TH['hear_change'])})")
    who_hears(settings, "address")
    assert await settings.until("document.activeElement.placeholder") == page["fields"][0]["text"], "a new page begins at its beginning"


async def test_a_server_on_this_computer_and_the_models_of_another_are_one_click(settings):
    who_hears(settings, "offers")
    await section(settings, "voice")
    offer = hearing("offers", "th")["page"]["offers"][0]
    await settings.js(f"it.press({json.dumps(offer['text'])})")
    assert await settings.heard("hearing", count=2) == {"press": "go", "value": offer["id"]}
    await settings.js("it.write(document.querySelector('.wish input'), '192.168.1.20:8080')")
    who_hears(settings, "connecting")
    who_hears(settings, "models")
    await settings.until("document.activeElement === document.querySelector('.few button')")
    await settings.js("it.press('qwen3-asr-1.7b')")
    assert json.loads((await settings.heard("hearing", count=3))["value"]) == {"address": "192.168.1.20:8080", "key": "", "model": "qwen3-asr-1.7b"}


@pytest.mark.parametrize("language", ["th", "en"])
async def test_what_a_field_asks_for_can_be_read_in_every_window(language):
    """The example of an address was cut off in the smallest window. 720: the usual window with GNOME's larger text."""
    cut = """((c) => [...document.querySelectorAll('.wish input')].filter((e) => { c.font = getComputedStyle(e).font; return c.measureText(e.placeholder).width > e.clientWidth; })
        .map((e) => e.placeholder))(document.createElement('canvas').getContext('2d'))"""
    async with chrome() as b:
        p = await opened(lambda: InChrome(b), "settings", language)
        p.send("settings", values={**DEFAULTS, "language": language}, options={"mics": []})
        who_hears(p, "address", language)
        await section(p, "voice")
        await p.until("document.querySelectorAll('.wish input').length === 3")
        for width in (520, 720, 900):
            await p.page.set_viewport_size({"width": width, "height": 420})
            assert not await p.js(cut), width
        await p.stop()


async def test_another_computer_does_not_get_the_model_of_the_one_before(settings):
    """The page shows the address and the model that they have used last. Only the address was changed, and the new server was asked for a model of the old one."""
    of = {"address": "http://192.168.1.20:8080/v1", "model": "gemma4:e4b"}
    page = hearing("address", "th")["page"]
    page["fields"] = [{**f, "value": of.get(f["id"], "")} for f in page["fields"]]
    who_hears(settings, "address", page=page)
    await section(settings, "voice")
    fields = "[...document.querySelectorAll('.wish input')]"
    assert await settings.js(f"{fields}.map((e) => e.value)") == [of["address"], "", of["model"]]
    await settings.js(f"it.write({fields}[0], '192.168.1.30:8000')")
    assert await settings.js(f"{fields}.map((e) => e.value)") == ["192.168.1.30:8000", "", ""]
    who_hears(settings, "connecting")
    who_hears(settings, "address", page={**page, "trouble": "ไม่ตอบ"})
    assert await settings.until(f"$('.trouble') && JSON.stringify({fields}.map((e) => e.value))") == '["192.168.1.30:8000","",""]', "and it does not come back"
    assert await settings.js(f"document.activeElement === {fields}[0]")
    await settings.js(f"(it.write({fields}[2], 'mine'), it.write({fields}[0], '192.168.1.40:8000'), 1)")
    assert await settings.js(f"{fields}[2].value") == "mine", "what they have typed themselves is theirs"


async def test_the_keyboard_goes_to_the_key_that_nobody_has_typed(settings):
    page = hearing("address", "th")["page"]
    who_hears(settings, "address")
    await section(settings, "voice")
    await settings.js("it.write(document.querySelector('.wish input'), '192.168.1.20:8080')")
    who_hears(settings, "connecting")
    who_hears(settings, "address", page={**page, "trouble": "ยังไม่ได้ใส่คีย์", "fields": [{**f, "wanted": f["id"] == "key"} for f in page["fields"]]})
    assert await settings.until("$('.trouble') && document.activeElement.type") == "password"


async def test_whoever_cannot_see_the_page_hears_how_it_went_and_what_the_numbers_count(settings):
    who_hears(settings)
    await section(settings, "voice")
    await settings.js("(globalThis.how = document.querySelector('[role=status]'), 1)")
    who_hears(settings, "good")
    assert await settings.until("how.isConnected && !how.hidden && how.textContent") == hearing("good", "th")["said"]["says"], "it was there before, or nobody would be told"
    row = f"it.row({json.dumps(TH['set_quiet'])})"
    field, named = f"{row}.querySelector('input')", "(e, by) => e.getAttribute(by).split(' ').map((id) => document.getElementById(id).textContent).join(' ')"
    for now, lasts in (("60", TH["time_1min"]), ("90", TH["time_half"].format(1))):
        assert await settings.js(f"['role', 'aria-valuenow'].map((x) => {field}.getAttribute(x))") == ["spinbutton", now]
        assert await settings.js(f"['aria-labelledby', 'aria-describedby'].map((by) => ({named})({field}, by))") == [TH["set_quiet"], f"{TH['seconds']} {TH['set_quiet_sub'].format(lasts)}"]
        await settings.js(f"(it.key({field}, 'ArrowUp'), 1)")
    who_hears(settings, "models")
    page = hearing("models", "th")["page"]
    assert await settings.until("document.querySelector('.few')?.getAttribute('aria-label')") == page["choose"]


async def test_a_model_that_is_gone_is_replaced_by_another_with_the_same_key(settings):
    who_hears(settings, "key")
    await section(settings, "voice")
    await settings.js("it.write(document.querySelector('.wish input'), 'sk-or-1')")
    who_hears(settings, "connecting")
    who_hears(settings, "gone")
    await settings.until("document.activeElement === document.querySelector('.few button')")
    assert await settings.js("document.querySelector('.trouble').textContent") == hearing("gone", "th")["page"]["trouble"]
    await settings.js("it.press('elevenlabs/scribe-v3')")
    sent = await settings.heard("hearing", count=2)
    assert sent["press"] == "model" and json.loads(sent["value"]) == {"key": "sk-or-1", "model": "elevenlabs/scribe-v3"}


async def test_the_one_in_use_has_models_a_way_to_leave_it_and_a_way_back(settings):
    who_hears(settings, "service")
    await section(settings, "voice")
    await settings.js("it.press('elevenlabs/scribe-v3')")
    assert await settings.heard("hearing", count=2) == {"do": "model", "way": "openrouter", "model": "elevenlabs/scribe-v3"}
    who_hears(settings, "service", said={"way": "openrouter", "ok": False, "says": "OpenRouter ไม่มีรุ่นนี้", "fix": "เลือกรุ่นอื่น", "code": "unknown"})
    chosen = f"it.row({json.dumps(TH['hear_model'])}).querySelector('[aria-checked=true]').textContent"
    await settings.until(f"{chosen} === 'microsoft/mai-transcribe-2.5' && document.body.textContent.includes('OpenRouter ไม่มีรุ่นนี้ · เลือกรุ่นอื่น')")       # and why the old one stays
    await settings.js(f"it.press({json.dumps(TH['hear_change'])})")
    await settings.js(f"(it.button({json.dumps(TH['ai_leave'])}).focus(), it.press({json.dumps(TH['ai_leave'])}))")
    assert len(settings.got("hearing")) == 2 and await settings.js(f"document.activeElement === it.button({json.dumps(TH['ai_leave_sure'])})"), "it asks once more, and the keyboard is still there"
    await settings.js(f"it.press({json.dumps(TH['ai_leave_sure'])})")
    assert await settings.heard("hearing", count=3) == {"do": "disconnect", "way": "openrouter"}
    for state in ("key", "service", "ours"):                        # ours takes over while they are on another page, and what the other one has cost goes with it
        who_hears(settings, state)
        assert await settings.js("document.body.textContent.includes('$0.21')") is (state == "service") and not settings.got("problem"), state


async def test_dozens_of_models_leave_room_for_the_rest(settings):
    """A server at home lists whatever it could fetch."""
    ways = hearing("home", "th")["ways"]
    ways[-1] |= {"models": [f"whisper-{n}" for n in range(40)], "model": "whisper-30"}
    who_hears(settings, "home", ways=ways)
    await section(settings, "voice")
    models = f"it.row({json.dumps(TH['hear_model'])}).querySelector('.choice')"
    seen = f"((box) => [...box.children].filter((b) => b.offsetTop >= box.offsetTop + box.scrollTop && b.offsetTop + b.offsetHeight <= box.offsetTop + box.scrollTop + box.clientHeight).map((b) => b.textContent))({models})"
    assert await settings.js(f"{models}.offsetHeight") < 260 and "whisper-30" in await settings.js(seen)
    assert await settings.js(f"{models}.querySelectorAll('i').length") == 40, "each has its dot, like every list"
    await settings.js(f"({models}.scrollTop = 0, 1)")
    who_hears(settings, "home", ways=ways)                      # any news
    assert (await settings.js(seen))[0] == "whisper-0", "they are looking for another one"


async def test_one_that_does_not_answer_says_so_and_changes_nothing_else(settings):
    who_hears(settings, "home")
    row = await tuned(settings)
    await settings.js(f"it.write({row}.querySelector('input'), '30')")
    who_hears(settings, "silent")
    trouble = hearing("silent", "th")["trouble"]
    await settings.until(f"$('.used .problem')?.textContent === {json.dumps(trouble)}")
    assert await settings.js(f"[!!$('.card'), document.activeElement === {row}.querySelector('input'), document.activeElement.value]") == [False, True, "30"]
    works = hearing("good", "th")["said"]
    for state, said in (("home", True), ("silent", False)):         # that it once worked is no news any more
        who_hears(settings, state, said=works)
        assert await settings.js(f"document.body.textContent.includes({json.dumps(works['says'])})") is said
    await settings.js(f"it.press({json.dumps(TH['ai_renew'])})")
    assert await settings.heard("hearing", count=2) == {"press": "way", "value": "other"}
    who_hears(settings, "home")
    await settings.until("!$('.used .problem')")


async def test_why_it_did_not_work_is_never_below_the_edge(settings):
    """Above it stand the one in use, its models, what it has cost, and the steps to a key. After "Connect again" they saw a page for a key, and no reason."""
    who_hears(settings, "service", trouble="?")
    await section(settings, "voice")
    who_hears(settings, "service", trouble="?", page=hearing("connecting", "th")["page"])
    who_hears(settings, "spoiled")
    seen = "[...document.querySelectorAll('.trouble, .wish input, .ends button')].filter((e) => { const r = e.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }).map((e) => e.tagName)"
    assert await settings.until("$('.trouble')") and await settings.js(seen) == ["P", "INPUT", "BUTTON", "BUTTON"], "the reason, the field, and what they can press"
    await settings.js("(document.querySelector('#page').scrollTop = 0, 1)")
    who_hears(settings, "spoiled")
    assert await settings.js("document.querySelector('#page').scrollTop") == 0, "it is news only once"
    many = {**hearing("gone", "th")["page"], "choices": [{"id": m, "text": m} for m in map(str, range(20))]}
    who_hears(settings, "service", page=hearing("connecting", "th")["page"])
    who_hears(settings, "service", page=many)
    assert "P" in await settings.js(seen), "the reason above all when there is no room for everything"


async def test_what_was_typed_for_the_ai_is_not_offered_to_whoever_listens(settings):
    """Both have a page "Another service" with the same three fields."""
    from khubin.core.first_run import Facts, First
    from khubin.core.first_words import WAYS
    page = First("th", ways=WAYS, way="other").view(Facts(), "ai")
    settings.send("ai", chosen="", own=False, ways=[], said=None, page=page)
    who_hears(settings, "address")
    await section(settings, "ai")
    await settings.until("document.querySelectorAll('.wish input').length === 3")
    await settings.js("(it.write(document.querySelectorAll('.wish input')[1], 'sk-of-the-ai'), 1)")
    await section(settings, "voice")
    await settings.until("document.querySelectorAll('.wish input').length === 3")
    assert await settings.js("[...document.querySelectorAll('.wish input')].map((e) => e.value)") == ["", "", ""]
    await section(settings, "ai")
    assert await settings.js("document.querySelectorAll('.wish input')[1].value") == "sk-of-the-ai", "and it is still there where it belongs"


async def test_the_download_can_be_put_off_while_it_moves(settings):
    """It tells how far it is several times a second. The button was made anew each time, and a click that began on the old one was lost."""
    who_hears(settings, "missing")
    await section(settings, "voice")
    await settings.js(f"(globalThis.later = it.button({json.dumps(TH['speech_later'])}), later.focus(), 1)")
    for share in (0.41, 0.42):
        settings.send("speech", state="fetching", share=share, why="", mb=665)
        await settings.until(f"document.body.textContent.includes('{share:.0%}')")
        assert await settings.js("later.isConnected && document.activeElement === later")
    await settings.js("it.press(later)")
    assert await settings.heard("speech") == {"fetch": False}


@pytest.mark.parametrize("way, promise", [("own", True), ("openrouter", False), ("other", False)])
async def test_the_last_page_promises_only_what_is_true(settings, way, promise):
    settings.send("settings", values={**DEFAULTS, "hearing": {"way": way, "of": {}}}, options={})
    who_hears(settings, {"own": "ours", "openrouter": "service", "other": "home"}[way])
    await section(settings, "about")
    said = await settings.until("document.body.textContent.includes(t('about_private')) && document.querySelector('#sheet').textContent")
    assert (TH["about_voice"] in said) is promise and (TH["about_voice_sent"].split("{")[0] in said) is not promise
    assert promise or {"openrouter": "OpenRouter", "other": "192.168.1.20:8080"}[way] in said


async def test_the_shortcut_is_recorded_by_python(settings):
    await settings.js("document.querySelector('.shortcut').click()")
    assert await settings.heard("record") == {"on": True}
    settings.send("recorded", held=["ctrl", "c"], done="", problem="hotkey_common", on=True)
    await settings.until(f"it.row({json.dumps(TH['set_hotkey'])}).querySelector('.problem').textContent === {json.dumps(TH['hotkey_common'])}")
    settings.send("recorded", held=[], done="super+k", problem="", on=False)
    assert await settings.heard("set") == {"key": "hotkey", "value": "super+k"}
    assert await settings.js("[...document.querySelectorAll('.shortcut kbd')].map((k) => k.textContent)") == ["Super", "K"]
    settings.send("refused", key="hotkey")
    await settings.until(f"it.row({json.dumps(TH['set_hotkey'])}).querySelector('.problem').textContent === {json.dumps(TH['hotkey_in_use'])}")


ON = {"on": True, "url": "https://me.ts.net:8443", "published": True, "command": "", "error": "", "devices": [], "connected": []}


async def test_the_phone_page_from_the_first_time_to_a_paired_phone(settings):
    await section(settings, "remote")
    await settings.js("document.querySelector('[role=switch]').click()")
    assert await settings.heard("remote_on") == {"on": True}
    await settings.until(f"$('.waiting') && $('.waiting').textContent === {json.dumps(TH['remote_starting'])}")
    settings.send("remote", **{**ON, "published": False, "command": "sudo tailscale serve --bg --https=8443 http://127.0.0.1:8899"})
    await settings.until("$('.copyable code')")
    await settings.js(f"it.press({json.dumps(TH['copy'])})")
    assert (await settings.heard("copy"))["text"].startswith("sudo tailscale serve")
    await settings.js(f"it.press({json.dumps(TH['remote_check'])})")                       # the core only looks again when it is switched on again
    assert await settings.heard("remote_on", count=2) == {"on": False}
    settings.send("remote", **{**ON, "on": False})
    assert await settings.heard("remote_on", count=3) == {"on": True}
    code = {"code": "ABCDEFGH", "url": "https://me.ts.net:8443/#pair=ABCDEFGH", "expires_at": round(time.time()) + 100}
    settings.send("remote", **{**ON, **code})
    await settings.until("$('.qr') && $('.code').textContent === 'ABCDEFGH'")
    assert await settings.js("$('.copyable code').textContent") == "https://me.ts.net:8443"
    settings.send("remote", **{**ON, "connected": ["x"]})                              # other news: the code is still good
    await asyncio.sleep(0.1)
    assert await settings.js("it.see($('.qr'))")
    phone = {"id": "d1", "name": "iPhone", "seen_at": round(time.time())}
    settings.send("remote", **{**ON, "devices": [phone], "connected": ["iPhone"]})     # paired: the code is used up
    await settings.until(f"!$('.qr') && document.body.textContent.includes('iPhone') && document.body.textContent.includes({json.dumps(TH['remote_now'])})")
    await settings.js(f"it.press({json.dumps(TH['remove'])})")
    assert not settings.got("revoke")
    await settings.js(f"it.press({json.dumps(TH['remove_sure'])})")
    assert await settings.heard("revoke") == {"device": "d1"}


async def test_an_old_code_disappears_and_a_new_one_can_be_had(settings):
    device = {"id": "d", "name": "Mac", "seen_at": 1}
    settings.send("remote", **{**ON, "devices": [device], "url": ON["url"] + "/#pair=ABCDEFGH", "code": "ABCDEFGH", "expires_at": time.time() + 1.4})
    await section(settings, "remote")
    await settings.until("$('.qr')")
    await settings.until(f"!$('.qr') && document.body.textContent.includes({json.dumps(TH['remote_expired'])})", 4)
    await settings.js(f"it.press({json.dumps(TH['remote_new'])})")
    await settings.heard("remote_code")


async def test_a_code_is_ready_for_somebody_without_a_device(settings):
    settings.send("remote", **{**ON, "url": ON["url"] + "/#pair=ABCDEFGH", "code": "ABCDEFGH", "expires_at": time.time() - 500})     # from long ago
    await section(settings, "remote")
    await settings.heard("remote_code")
    settings.send("usage", used=0.5, resets_at=None, warning=False)                    # other news must not repeat anything
    settings.send("remote", **{**ON, "url": ON["url"] + "/#pair=BBBBBBBB", "code": "BBBBBBBB", "expires_at": time.time() + 60})
    await settings.until("$('.code')?.textContent === 'BBBBBBBB'")
    assert len(settings.got("remote_code")) == 1


async def test_checking_again_switches_off_and_on_exactly_once(settings):
    await section(settings, "remote")
    settings.send("remote", **{**ON, "published": False, "command": "sudo x"})
    await settings.until("$('.copyable')")
    await settings.js(f"it.press({json.dumps(TH['remote_check'])})")
    settings.send("remote", **{**ON, "on": False})
    await settings.heard("remote_on", count=2)
    settings.send("usage", used=0.5, resets_at=None, warning=False)
    settings.send("settings", values=DEFAULTS, options={})
    assert await settings.until(f"$('.waiting')?.textContent === {json.dumps(TH['remote_checking'])}")
    settings.send("remote", **{**ON, "on": False, "error": "no luck"})                  # and a failure is shown, not tried for ever
    await settings.until("document.querySelector('.problem').textContent.includes('no luck') && !$('.waiting')")
    assert [p["on"] for p in settings.got("remote_on")] == [False, True]


async def test_a_phone_page_that_cannot_start_says_why(settings):
    await section(settings, "remote")
    settings.send("remote", **{**ON, "on": False, "error": "[Errno 98] address already in use"})
    await settings.until("document.querySelector('.problem').textContent.includes('Errno 98')")
    settings.send("remote", **{**ON, "published": False, "url": "http://localhost:8899"})
    await settings.until(f"document.body.textContent.includes({json.dumps(TH['remote_no_tailscale'])}) && !$('.copyable')")


async def test_the_history_can_be_unfolded_and_stays_open(settings):
    await section(settings, "history")
    await settings.heard("want_history")
    await settings.until(f"$('.nothing')?.textContent === {json.dumps(TH['history_none'])}")
    job = {"asked": EVIL, "result": "done", "text": "เสร็จ", "seconds": 5, "at": 1000.0, "steps": [{"text": "คลิก ส่ง", "ok": False, "why": "คุณบอกว่าไม่ทำ"}]}
    settings.send("history", items=[job])
    await settings.until("$('.job')")
    assert await settings.js("$('.asked').textContent") == EVIL and not await settings.js("it.see($('.more'))")
    await settings.js("$('.job').click()")
    assert await settings.js("it.see($('.more')) && $('.failed small').textContent") == "คุณบอกว่าไม่ทำ"
    settings.send("state", state="done")                                              # a request has ended meanwhile
    await settings.heard("want_history", count=2)
    settings.send("history", items=[{**job, "at": 2000.0, "steps": [], "text": ""}, job])
    await settings.until("document.querySelectorAll('.job').length === 2")
    assert await settings.js("[...document.querySelectorAll('.jobbox')].map((b) => b.classList.contains('open'))") == [False, True]


async def test_about_and_both_languages(settings):
    await section(settings, "about")
    await settings.until("document.body.textContent.includes('1.2.3') && document.body.textContent.includes('~/khubin.log')")
    settings.send("usage", used=0.5, resets_at=None, warning=False)
    await settings.until("$('.usage')?.textContent.includes('50%')")
    settings.send("words", words=words("en"), language="en")
    await settings.until("at === 'about' && document.body.textContent.includes(t('version', '1.2.3'))")
    for name in ("general", "work", "voice", "safety", "remote", "history"):
        await section(settings, name)
        text = await settings.js("$('#page').textContent + $('#nav').textContent")
        assert not [k for k in words("en") if "_" in k and k in text], name                       # no key without words


async def test_new_versions_in_the_settings(settings):
    await section(settings, "about")
    row = "[...document.querySelectorAll('section.group')].find((g) => g.textContent.includes(t('set_updates')))"
    assert await settings.js(f"{row}.hidden"), "a copy that nobody has installed"
    for told, words, button in (({"state": ""}, TH["update_title"], TH["update_look"]), ({"state": "looking"}, TH["update_looking"], ""), ({"state": "current"}, TH["update_current"], TH["update_look"]),
                                ({"state": "new", "version": "2.0", "news": {"th": "เร็วขึ้น"}}, "เร็วขึ้น", TH["update_now"]),
                                ({"state": "fetching", "version": "2.0", "share": 0.456}, TH["update_fetching"].format("2.0", "46"), ""), ({"state": "waiting", "version": "2.0"}, TH["update_waiting"], ""),
                                ({"state": "installing", "version": "2.0"}, TH["update_installing"], ""), ({"state": "failed", "why": "network"}, TH["update_network"], TH["update_look"]),
                                ({"state": "failed", "why": "damaged", "version": "2.0"}, TH["update_damaged"], TH["update_now"])):
        settings.send("update", possible=True, **told)
        await settings.until(f"!{row}.hidden && {row}.firstChild.textContent.includes({json.dumps(words)})")
        assert await settings.js(f"[...{row}.firstChild.querySelectorAll('button')].filter(it.see).map((b) => b.textContent).join()") == button, told
    await settings.js(f"it.press({row}.querySelector('button'))")
    assert await settings.heard("update") == {"do": "install"}
    await settings.js(f"it.press({row}.querySelector('[role=switch]'))")
    assert await settings.heard("set") == {"key": "updates", "value": False}


async def test_escape_closes_the_settings(settings):
    await settings.js("it.key(document.body, 'Escape')")
    await settings.heard("close")


# ================================================================ the drawings


async def test_drawings_come_and_go(glass):
    glass.send("mark", ops=[{"op": "circle", "x": 300, "y": 300, "r": 40, "label": EVIL}, {"op": "arrow", "x": 100, "y": 100, "x2": 200, "y2": 200, "label": ""},
                            {"op": "box", "x": 400, "y": 100, "w": 100, "h": 50, "label": "กล่อง"}, {"op": "draw", "path": "M10 10 L50 50", "scale": 1.3, "label": ""},
                            {"op": "text", "x": 50, "y": 500, "label": "ข้อความ"}])
    assert (await glass.heard("empty"))["on"] is False
    assert await glass.js("[document.querySelectorAll('#ink g').length, document.querySelectorAll('.note:not(#tag)').length, document.querySelectorAll('img').length]") == [4, 3, 0]
    assert len(glass.got("spots")[-1]["rects"]) == 5
    await glass.js("document.querySelector('.off-button').click()")
    await glass.until("document.querySelectorAll('#ink g').length === 3")
    glass.send("mode", moving=True, removable=False)                                     # the AI's hands are on the mouse
    await glass.until("true")
    assert glass.got("spots")[-1]["rects"] == [] and not await glass.js("it.see($('.off-button'))")
    glass.send("unmark")
    await glass.until("!$('#ink').children.length && !document.querySelectorAll('.off-button').length")
    glass.send("mode", moving=False, removable=True)
    assert (await glass.heard("empty", count=2))["on"] is True


async def test_a_small_x_can_be_pressed_by_somebody_who_tells_the_page(glass):
    """On Windows the mouse goes through this sheet everywhere, and a window of its own catches the clicks on the small x's."""
    glass.send("mark", ops=[{"op": "circle", "x": x, "y": 300, "r": 40, "label": ""} for x in (300, 600)])
    await glass.until("document.querySelectorAll('.off-button').length === 2")
    x, y = await glass.js("(() => { const r = $('.off-button').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
    glass.send("mouse", x=x, y=y)
    await glass.until("document.querySelectorAll('.off-button.hover').length === 1")
    glass.send("mouse", x=x - 100, y=y, click=True)                                       # beside it
    glass.send("mode", moving=True, removable=False)
    glass.send("mouse", x=x, y=y, click=True)                                             # while the AI is at work there is no x
    glass.send("mode", moving=False, removable=True)
    assert await glass.js("drawn.length") == 2
    glass.send("mouse", x=x, y=y, click=True)
    await glass.until("drawn.length === 1 && document.querySelectorAll('.off-button').length === 1")
    glass.send("mouse")
    assert not await glass.js("document.querySelector('.hover')")


async def test_notes_keep_out_of_each_others_way_and_on_the_screen(glass):
    glass.send("avoid", rects=[{"x": 300, "y": 0, "w": 300, "h": 60}])
    glass.send("mark", ops=[{"op": "text", "x": 5000, "y": 5000, "label": "ไกลเกินจอ " * 6}, {"op": "circle", "x": 450, "y": 20, "r": 14, "label": "ใต้แถบ"},
                            *[{"op": "circle", "x": 200, "y": 300, "r": 30, "label": f"ที่เดียวกัน {n}"} for n in range(3)]])
    await glass.until("document.querySelectorAll('.off-button').length === 5")
    boxes = await glass.js("[...document.querySelectorAll('.note:not(#tag)')].map((n) => [n.offsetLeft, n.offsetTop, n.offsetWidth, n.offsetHeight])")
    w, h = await glass.js("[innerWidth, innerHeight]")
    assert all(x >= 0 and y >= 0 and x + bw <= w and y + bh <= h for x, y, bw, bh in boxes)
    apart = lambda a, b: a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1]  # noqa: E731
    assert all(apart(a, b) for i, a in enumerate(boxes) for b in boxes[i + 1:]) and all(apart(b, (300, 0, 300, 60)) for b in boxes)


async def test_notes_on_rows_stand_beside_them_and_not_on_their_neighbours(glass):
    """Each note lay on the row below, which the person wanted to compare with it, and on the mouse pointer."""
    rows = [{"op": "box", "x": 100, "y": 200 + 18 * n, "w": 420, "h": 17, "label": label} for n, label in ((0, "ยังไม่จ่าย"), (1, "เกินกำหนด 12 วัน"), (4, "ยังไม่จ่าย"))]
    glass.send("mark", ops=rows, mouse={"x": 560, "y": 210})
    await glass.until("document.querySelectorAll('.off-button').length === 3")
    notes = await glass.js("[...document.querySelectorAll('.note:not(#tag)')].map((n) => [n.offsetLeft, n.offsetTop, n.offsetWidth, n.offsetHeight])")
    apart = lambda a, b: a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1]  # noqa: E731
    table, pointer = (100, 180, 420, 130), (558, 208, 20, 26)
    assert len(notes) == 3 and all(apart(a, b) for i, a in enumerate(notes) for b in [*notes[i + 1:], table, pointer]), notes
    edges = await glass.js("[...document.querySelectorAll('#ink g')].map((g) => { const b = g.getBBox(); return [b.y, b.y + b.height]; })")
    assert all(top >= row["y"] - 4 and bottom <= row["y"] + row["h"] + 4 for (top, bottom), row in zip(edges, rows)), edges       # the frame stays off the neighbours
    assert await glass.js("[...document.querySelectorAll('#ink .line')].map((p) => getComputedStyle(p).strokeWidth)") == ["2.5px"] * 3


async def test_the_arrowhead_follows_the_pointer_and_marks_the_click(glass):
    glass.send("mode", moving=True, removable=False)
    glass.send("pointer", x=300, y=200, kind="click", label="ส่ง")
    for x in range(100, 301, 20):
        glass.send("at", x=x, y=200)
    await glass.until("$('#marker').style.transform === 'translate(300px, 200px)'")
    await glass.until("goal === null && !document.querySelector('.ripple') && frame === 0")          # everything has come to rest
    glass.send("mode", moving=False, removable=True)
    await glass.until("!$('#marker').classList.contains('on')")
