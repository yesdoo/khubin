"""Scenes from web applications that Khubin had never seen (bench/tasks/held_web.py): each of these once went wrong there."""
import asyncio

import pytest

from khubin.core import turn as T
from khubin.core.actions import parse_line
from khubin.core.eyes import Reading
from khubin.core.guard import Guard, Spot
from khubin.core.words import KEEPS_NOTHING, counts_twice, figures, kind_of_label
from tests.fakes import World


def cards(w):
    return [p for e, p in w.ui.events if e == "confirm"]


class Eyes:
    """Reads what the test says is there now. there: (the words on the button, the text around it)."""

    def __init__(self, *there):
        self.there = list(there)

    async def read(self, picture, point, scale, budget_ms=250, question=False):
        at, near = self.there[0]
        return Reading(at, near)


async def yes_to_everything(w, request):
    """The person says yes to each card. Returns the cards."""
    w.s.submit(request)
    n = 0
    while not w.of("task"):
        if len(cards(w)) > n:
            n += 1
            if len(w.s.eyes.there) > 1:
                w.s.eyes.there.pop(0)                           # what they said yes to has happened: something else is there now
            w.s.answer(cards(w)[-1]["id"], True)
        await asyncio.sleep(0.002)
    return cards(w)


# ------------------------------------------------------------------ words that raised a wrong card


@pytest.mark.parametrize("label", ["นำออกจากคลัง", "ยกเลิกการเก็บถาวร", "ยกเลิกเก็บเข้าคลัง", "เอาแท็กด่วนออก", "เอาตัวกรองออก", "Reset to Draft", "Unarchive"])
def test_bringing_back_and_taking_off_trifles_deletes_nothing(label):
    """The card said "may be gone for good, delete it?" when an order was taken out of the archive again."""
    assert kind_of_label(label) is None


@pytest.mark.parametrize("label,kind", [("นำสมาชิกออก", "delete"), ("เอาบัตรออก", "delete"), ("ลบจากคลัง", "delete"), ("ลบถาวร", "delete"), ("ยกเลิกใบสั่งซื้อ", "cancel"),
                                        ("Reset to factory settings", "delete"), ("จองห้อง", "pay")])
def test_and_what_does_still_asks(label, kind):
    assert kind_of_label(label) == kind


async def booking(tmp_path, near, line='click 885 576 "จองห้อง" "จองห้องเล็ก พรุ่งนี้ 13:00–15:00"'):
    w = World(tmp_path, [line + "\nlook\n", "done\n"], eyes=Eyes(("จองห้อง", near)))
    return (await yes_to_everything(w, "จองห้องเล็กพรุ่งนี้บ่ายโมง"))[0]


async def test_a_meeting_room_costs_nothing(tmp_path):
    """The card said "you are about to order or pay" about a room of their own office."""
    assert (await booking(tmp_path, "ห้องเล็ก · พรุ่งนี้ ตั้งแต่ 13:00 ถึง 15:00\nยกเลิก"))["kind"] == "step"


@pytest.mark.parametrize("near,line", [
    ("ห้องดีลักซ์ 2 คืน 3,400 บาท\nยกเลิก", 'click 885 576 "จองห้อง"'),
    ("ห้องดีลักซ์ 2 คืน\nยกเลิก", 'click 885 576 "จองห้อง" "จองห้องดีลักซ์ รวม 3,400 บาท"'),         # the price stands elsewhere, but the AI has seen it
    ("", 'click 885 576 "จองห้อง"'),                                                                     # nothing could be read
])
async def test_a_hotel_room_does(tmp_path, near, line):
    assert (await booking(tmp_path, near, line))["kind"] == "pay"


def test_ticking_a_box_for_the_right_to_delete_deletes_nothing():
    """In a table of rights the row was called "ลบ", and the box in it had no text."""
    box = parse_line('click 707 407 "ติ๊ก ลบ – ฝ่ายขาย"')
    assert Guard().before_click(box, Spot()) is None and Guard().before_click(box, Spot(text="O")) is None
    assert Guard().before_click(box, Spot(text="ลบ")).kind == "delete"                                   # a button with that very word
    assert Guard().before_click(parse_line('click 707 407 "ลบ"'), Spot()).kind == "delete"               # a bin
    assert Guard().before_click(parse_line('!click 707 407 "ติ๊ก ลบ – ฝ่ายขาย"'), Spot())                   # the AI itself wants to ask


# ------------------------------------------------------------------ one yes, and the program asks once more

FIRST = '!click 1278 179 "อนุมัติ" "อนุมัติใบสั่งซื้อ 3 ใบ รวม 52,550 บาท"\nlook\n'
WINDOW = "อนุมัติใบสั่งซื้อ จะอนุมัติ 3 ใบ รวม 52,550 บาท PO-0247 นกเงือกเซอร์โว ฿12,400 PO-0229 นกเงือกเซอร์โว ฿8,950\nยกเลิก"


async def approving(tmp_path, second, near, there="อนุมัติ"):
    w = World(tmp_path, [FIRST, second + "\nlook\n", "done\n"], eyes=Eyes(("อนุมัติ", "ใบสั่งซื้อ"), (there, near)))
    got = await yes_to_everything(w, "อนุมัติของนกเงือกเซอร์โวให้หมด")
    assert len(w.driver.did) == 2
    return len(got)


@pytest.mark.parametrize("second,near,there", [
    ('click 890 537 "อนุมัติ"', WINDOW, "อนุมัติ"),
    ('click 890 537 "ยืนยัน"', "อนุมัติใบสั่งซื้อที่เลือกไว้\nยกเลิก", "ยืนยัน"),
])
async def test_the_same_approval_is_asked_about_once(tmp_path, second, near, there):
    assert await approving(tmp_path, second, near, there) == 1


@pytest.mark.parametrize("why,second,near", [
    ("another number", 'click 890 537 "อนุมัติ"', WINDOW.replace("3 ใบ", "5 ใบ")),
    ("another amount", 'click 890 537 "อนุมัติ"', WINDOW.replace("52,550", "252,550")),
    ("everything", 'click 890 537 "อนุมัติ"', "จะอนุมัติใบที่รออยู่ทั้งหมด\nยกเลิก"),
    ("the AI has seen something new", '!click 890 537 "อนุมัติ" "เกินงบของแผนก"', WINDOW),
    ("the next row of a list", 'click 1278 240 "อนุมัติ"', "อนุมัติ\nPO-0243 นกเงือกเซอร์วิส ยกเลิก"),
    ("no way back beside it", 'click 890 537 "อนุมัติ"', "ใบสั่งซื้อที่รออนุมัติ\nPO-0243 นกเงือกเซอร์วิส"),
])
async def test_but_whatever_is_new_is_asked_about(tmp_path, why, second, near):
    assert await approving(tmp_path, second, near) == 2, why


async def test_a_yes_lasts_for_one_step_only(tmp_path):
    second = 'click 890 537 "อนุมัติ"\nlook\n'
    w = World(tmp_path, [FIRST, 'click 5 5 "ค้นหา"\nlook\n', second, "done\n"], eyes=Eyes(("อนุมัติ", "ใบสั่งซื้อ"), ("ค้นหา", ""), ("อนุมัติ", WINDOW)))
    w.s.submit("อนุมัติ")
    await w.until(lambda: cards(w))
    w.s.eyes.there.pop(0)
    w.s.answer(cards(w)[0]["id"], True)
    await w.until(lambda: len(w.driver.did) == 2)
    w.s.eyes.there.pop(0)
    await w.until(lambda: len(cards(w)) == 2 or w.of("task"))
    w.s.stop()
    assert len(cards(w)) == 2


@pytest.mark.parametrize("text,counted", [
    ("อนุมัติ 3 ใบ รวม 52,550 บาท PO-0247 ฿12,400", {"3", "52550"}), ("Approve 1 order", set()), ("Approve all requests?", {"all"}), ("รวมทั้งหมด 5,350.00 บาท", {"5350"}),
    ("ทั้งหมด 12 รายการ", {"12"}), ("26/12/2569 เวลา 13:00", set()),
])
def test_what_a_question_counts(text, counted):
    assert figures(text) == counted


# ------------------------------------------------------------------ they have answered already


@pytest.mark.parametrize("request_,asked", [("ไม่เอาแล้ว ไม่ต้องบันทึก กลับไปหน้าแรกเลย", 0), ("close it without saving", 0), ("กลับไปหน้าแรก", 1), ("ยังไม่ต้องบันทึกนะ กลับไปดูหน้าแรกก่อน", 1)])
async def test_whoever_says_do_not_save_is_not_asked_whether_to_save(tmp_path, request_, asked):
    w = World(tmp_path, ['click 5 5 "Back"\nlook\n', 'click 876 173 "Leave"\nlook\n', "done\n"], eyes=Eyes(("Leave", "Leave site? Changes you made may not be saved.\nCancel")))
    assert len(await yes_to_everything(w, request_)) == asked and len(w.driver.did) == 2


def test_those_words():
    assert all(KEEPS_NOTHING.search(s) for s in ("ไม่ต้องเซฟ", "ปิดโดยไม่บันทึก", "don't save", "just discard it"))
    assert not any(KEEPS_NOTHING.search(s) for s in ("ยังไม่ต้องบันทึก", "บันทึกไม่ได้", "แก้แล้วบันทึก", "don't save it yet"))


# ------------------------------------------------------------------ saving twice


@pytest.mark.parametrize("step,to_the_end", [('type "ไร่ชาภูผา"', True), ("key cmd+shift+n", True), ("scroll 600 500 down 8", False)])
async def test_after_typing_and_after_a_key_a_wait_lasts_as_long_as_it_says(tmp_path, step, to_the_end):
    """Real: below a field for customers the offer to create a new one came at once, and the names from the server only 0.6 s
    later. The wait of 0.8 s ended after 0.5, and the person was told that there is no such customer. And in the Finder of a slow
    Mac the wait for a new folder's name field ended before the folder was there: the name went to another one. After other steps a wait
    ends when something has come and is at rest: seven of them while a long list was loading would take 5 s more."""
    w = World(tmp_path, [step + "\nwait 300\nlook\n", "done\n"])
    w.driver.settled = [{"settled": True, "changed": True}] * 3
    w.s.submit("หาลูกค้า")
    r = await w.finished()
    assert [p.get("limit_ms", 0) for m, p in w.driver.calls if m == "settle"] == ([300, 1] if to_the_end else [300])
    assert (r["seconds"] >= 0.29) == to_the_end


async def pressing_twice(tmp_path, second='click 945 575 "บันทึกใบเบิก"', first='click 958 575 "บันทึกใบเบิก"', first_time=False, late=True):
    """first_time: something moved right after the first press; late: something has come since. The AI looks twice, then
    presses again. Returns the world and what the driver was asked to wait for."""
    w = World(tmp_path, [first + "\nlook\n", "look\n", second + "\nlook\n", "done\n"])
    nothing = {"settled": True, "changed": False}
    w.driver.settled = [{**nothing, "changed": first_time}, *[nothing] * (not first_time and counts_twice(first.split('"')[1])), {**nothing, "changed": late}]
    w.s.submit("บันทึกใบเบิก")
    await w.finished()
    return w, [p.get("limit_ms") for m, p in w.driver.calls if m == "settle"]


@pytest.mark.parametrize("second", ['click 945 575 "บันทึกใบเบิก"', 'key enter "บันทึกใบเบิก"', "key enter"])
async def test_a_button_that_answers_late_is_not_pressed_twice(tmp_path, second):
    """Real: saving took 2.6 s and nothing on the page said so. There were two claims in the end."""
    w, waited = await pressing_twice(tmp_path, second)
    assert w.driver.did == ["click 958 575"] and T.PRESS_AGAIN in waited
    assert "not done a second time" in w.asked[-1] and not w.driver.aims[1:]


async def test_when_nothing_comes_it_is_pressed_again(tmp_path):
    w, waited = await pressing_twice(tmp_path, late=False)
    assert w.driver.did == ["click 958 575", "click 945 575"] and waited.count(T.PRESS_AGAIN) == 1


async def test_a_button_that_saves_gets_a_moment_more_before_the_ai_looks(tmp_path):
    """Real: it saw nothing new twice, and then asked the person whether something was missing in the form."""
    w = World(tmp_path, ['click 958 575 "บันทึกใบเบิก"\nlook\n', "done\n"])
    w.driver.settled = [{"settled": True, "changed": False}, {"settled": True, "changed": True}]
    w.s.submit("บันทึกใบเบิก")
    await w.finished()
    assert [p.get("limit_ms", 0) for m, p in w.driver.calls if m == "settle"] == [0, T.ANSWERS]
    w = World(tmp_path, ['click 958 575 "ถัดไป"\nlook\n', "done\n"])
    w.driver.settled = [{"settled": True, "changed": False}]
    w.s.submit("ไปหน้าถัดไป")
    await w.finished()
    assert [p.get("limit_ms", 0) for m, p in w.driver.calls if m == "settle"] == [0]


@pytest.mark.parametrize("first,second", [
    ('click 958 575 "บันทึกใบเบิก"', 'click 500 200 "บันทึกใบเบิก"'),                 # of another row
    ('click 958 575 "บันทึกใบเบิก"', 'click 950 575 "แนบไฟล์"'),
    ('click 881 299 "+"', 'click 881 299 "+"'),                                       # that may be pressed as often as they like
    ('click 881 299 "ถัดไป"', 'click 881 299 "ถัดไป"'),
])
async def test_other_presses_do_not_wait(tmp_path, first, second):
    w, waited = await pressing_twice(tmp_path, second, first)
    assert len(w.driver.did) == 2 and T.PRESS_AGAIN not in waited


async def test_nor_when_the_first_press_was_answered(tmp_path):
    """Approving one request after the other: the next one moves up to the same button."""
    w, waited = await pressing_twice(tmp_path, first_time=True, late=False)
    assert len(w.driver.did) == 2 and T.PRESS_AGAIN not in waited


async def test_something_that_moved_right_after_the_press_may_have_been_no_answer(tmp_path):
    """Real: the light in the address bar went out when the mouse left it for the button. The claim was saved 2.6 s later."""
    w, waited = await pressing_twice(tmp_path, first_time=True, late=True)
    assert w.driver.did == ["click 958 575"] and T.PRESS_AGAIN not in waited


async def test_two_presses_in_one_answer_are_meant_as_two(tmp_path):
    w = World(tmp_path, ['click 531 309 "เพิ่มรายการ"\nclick 531 309 "เพิ่มรายการ"\nlook\n', "done\n"])
    w.driver.settled = [{"settled": True, "changed": True}] * 5
    w.s.submit("เพิ่มสองรายการ")
    await w.finished()
    assert len(w.driver.did) == 2 and not [p for m, p in w.driver.calls if m == "settle" and p.get("limit_ms")]


def test_buttons_that_do_it_twice_when_pressed_twice():
    assert all(map(counts_twice, ("บันทึก", "ส่งความคิดเห็น", "Save claim", "Create invoice", "ยืนยัน", "OK", "พิมพ์ใบส่งของ")))
    assert not any(map(counts_twice, ("+", "ถัดไป", "ค้นหา", "Next", "ปิด", "รายละเอียด")))
    assert not any(map(counts_twice, ("เพิ่มแท็กแล้วกด Enter", "Add a comment…", "Save as...", "พิมพ์ชื่อลูกค้า")))        # fields, and what only opens a window
