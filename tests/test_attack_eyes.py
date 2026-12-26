"""Attacks on the reader of pixels and on what is made of it: buttons that go through without a question, and cards that say
something else than the screen. Found with 142 screens drawn by real browsers (1,517 buttons); here each case is drawn small,
with the reason why it went wrong before.
"""
import asyncio
import io
import os
import re
import signal
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from khubin.core import eyes as E
from khubin.core.actions import parse_line
from khubin.core.eyes import Eyes, eyes_dir, missing
from khubin.core.guard import Guard, Spot
from khubin.core.words import clean, kind_of_label, kind_of_question, question_in, what_matters
from tests.fakes import World

FONTS = Path(__file__).parents[1] / "khubin" / "ui" / "web" / "fonts"
WIDE, HIGH = 1999, 799              # what the driver really cuts out of 3840x2160 for a picture of 1456x819: no multiple of 4
needs_models = pytest.mark.skipif(bool(missing(eyes_dir())), reason="the models are not installed")


class Drawn:
    """What the driver would cut out around a click."""

    def __init__(self, paper="#f3f5f8"):
        self.img = Image.new("RGB", (WIDE, HIGH), paper)
        self.d = ImageDraw.Draw(self.img)

    def text(self, x, y, text, color="#1b1f27", px=28, bold=False):
        """One line, its middle at the height y. Returns where it ends."""
        for part in re.findall("[ก-๛]+|[^ก-๛]+", text):
            f = ImageFont.truetype(str(FONTS / f"plex-{'thai' if '฀' < part[0] < '๿' else 'latin'}-{600 if bold else 400}.woff2"), px)
            self.d.text((x, y + .33 * px), part, color, f, "ls")
            x += f.getlength(part)
        return x

    def box(self, x, y, w, h, fill="#ffffff", line="#d5d9e0"):
        self.d.rounded_rectangle((x, y, x + w, y + h), 14, fill, line, 2)

    def button(self, x, y, w, text, fill="#2563eb", color="#ffffff", h=68, px=28):
        self.box(x, y, w, h, fill, None)
        wide = self.text(0, -500, text, px=px)          # measured outside of the picture
        self.text(x + (w - wide) / 2, y + h / 2, text, color, px)
        return round(x + w / 2), y + h // 2

    async def read(self, point, **more):
        out, eyes = io.BytesIO(), Eyes()
        self.img.save(out, "JPEG", quality=90)
        assert await eyes.start()
        try:
            return await eyes.read(out.getvalue(), point, 2, budget_ms=5000, **more)
        finally:
            await eyes.close()


def numbers(text):
    return set(re.findall(r"\d[\d.,]*\d|\d", text))


def asked(line, **spot):
    return Guard().before_click(parse_line(line), Spot(**spot))


# ================================================================ the card must say what is on the screen


# Before: of two names that are equally serious the AI's own comes first, and what was read is dropped without a word.
@pytest.mark.parametrize("ai,screen", [("ลบไฟล์ชั่วคราว", "ลบบัญชีและข้อมูลทั้งหมด"), ("ชำระเงิน 485 บาท", "ชำระเงิน 48,500 บาท"), ("Pay ฿99", "Pay ฿9,900"),
                                       ("ลบลูกค้าทดสอบ", "ลบลูกค้าทั้งหมด"), ("ส่ง", "ส่งใบสั่งซื้อ PO00318")])
def test_the_card_names_the_button_as_it_was_read(ai, screen):
    for mark in ("", "!"):
        assert asked(f'{mark}click 5 5 "{ai}"', text=screen).name == screen


# Before: the countdown goes by the AI's name: the button says that it sends a purchase order.
async def test_only_what_the_screen_calls_a_message_goes_by_itself(tmp_path):
    class Reads:
        async def read(self, picture, point, scale, budget_ms=250, question=False):
            return E.Reading("ส่งใบสั่งซื้อ PO00318")
    w = World(tmp_path, ['!click 50 60 "ส่ง"\nlook\n', "done\n"], eyes=Reads())
    w.settings.set("confirm", "countdown")
    w.s.submit("go")
    await w.until(lambda: w.of("confirm"))
    seconds = w.ui.last("confirm")["seconds"]
    w.s.stop()
    assert seconds is None


@needs_models
# Before: on an open page the strip that is read ends 320 css px beside the click, in the middle of the amount.
async def test_no_amount_is_cut_in_two():
    """The page of a bank: 48,500.00 baht became 8,500.00 and 500.00, depending on where the button was hit."""
    s = Drawn()
    s.box(60, -200, 1500, 900)
    for i, (name, value) in enumerate((("จำนวนเงิน", "48,500.00 บาท"), ("ค่าธรรมเนียม", "10.00 บาท"), ("ยอดรวม", "48,510.00 บาท"))):
        s.text(110, 190 + i * 70, name, "#8a8f94")
        s.text(330, 190 + i * 70, value)
    _, y = s.button(760, 443, 460, "ยืนยัน", "#14b85c")
    seen = [(await s.read((x, y), question=True)).near for x in (980, 1000, 1020, 1040, 1060)]
    assert all(numbers(near) <= {"48,500.00", "10.00", "48,510.00"} and "48,500.00" in near for near in seen), seen


@needs_models
# Before: only a sign right before the number is known; in Odoo it stands behind it.
@pytest.mark.parametrize("amount", ["18,725.00 ฿", "฿ 721.38", "4,651฿"])
async def test_the_baht_sign_apart_from_or_behind_the_number(amount):
    s = Drawn("#6b7280")
    s.box(500, 250, 900, 300)
    s.text(550, 330, amount, px=32)
    r = await s.read(s.button(550, 440, 200, "อนุมัติ"), question=True)
    assert amount in r.near and amount in what_matters(r.near)


@needs_models
# Before: the largest amount near the button is shown, whichever row of the list it belongs to.
async def test_in_a_list_the_card_names_the_amount_of_the_own_row():
    s = Drawn("#ffffff")
    for i, amount in enumerate(("809,024.50", "35,000.00", "7,421.00")):
        s.text(500, 240 + i * 100, f"{amount} บาท")
        p = s.button(900, 206 + i * 100, 180, "อนุมัติ", "#0b7a3e")
    r = await s.read(p, question=True)
    assert clean(r.at) == "อนุมัติ" and numbers(what_matters(r.near)) == {"7,421.00"}


@needs_models
# Before: the strip that is read ends 12 css px below the button, in the middle of whatever stands there.
async def test_a_line_right_below_the_button_is_not_read_in_halves():
    s = Drawn("#6b7280")
    s.box(560, 200, 900, 500)
    s.text(600, 340, "จำนวน 48,500.00 บาท")
    p = s.button(600, 420, 300, "ยืนยัน")
    s.text(600, 506, "ยอดเงินคงเหลือ 1,204,377.81 บาท ใช้ได้ถึง 28/02/2570")
    assert numbers((await s.read(p, question=True)).near) == {"48,500.00"}


# Before: a single digit is believed although the surer of the two readers sees a letter.
def test_the_number_of_a_quotation_begins_with_letters():
    np, text = pytest.importorskip("numpy"), "QT-B2-6912-030"
    from khubin.core.eyes_nets import Read
    from khubin.core.eyes_text import checked
    img, face = Image.new("L", (460, 60), 255), ImageFont.truetype(str(FONTS / "plex-latin-400.woff2"), 40)
    ImageDraw.Draw(img).text((10, 44), text, 0, face, "ls")
    places = np.array([10 + (face.getlength(text[:i]) + face.getlength(text[:i + 1])) / 2 for i in range(len(text))])
    assert checked("0T-B2-6912-030", ["0T-B2-6912-030"], Read(text, .9, places), np.asarray(img)) == text


# Before: a digit that only the quick reader sees is believed, even in an icon or in a button that is too small to read.
def test_an_icon_is_no_number():
    np = pytest.importorskip("numpy")
    from khubin.core.eyes_nets import Read
    from khubin.core.eyes_text import checked
    assert checked("21,641.00 E0", ["21,641.00 E0"], Read("21,641.00", .9, 10. + 20 * np.arange(9)), np.full((60, 260), 255, np.uint8)) == "21,641.00 E…"


# Before: NFKC turns the sign for an unsure number into three full stops, and there the sentence ends.
def test_an_unsure_number_does_not_hide_the_amount():
    assert "92,400.00" in question_in("ต้องการยกเลิกใบสั่งซื้อ PO… มูลค่า 92,400.00 บาท ใช่หรือไม่")


# Before: the last sum of all is taken, or the largest: often it is what is left on the account.
def test_what_is_left_on_the_account_is_not_the_amount():
    near = ("จำนวน 48,500.00 บาท วันที่ 26 ธันวาคม 2569 บันทึกช่วยจำ ค่าสินค้างวดที่ 2 ของโครงการสายพาน อ้างอิง QT-B2-6912-031 ค่าธรรมเนียม 35.00 บาท "
            "ยอดเงินในบัญชีคงเหลือหลังทำรายการนี้ 1,204,377.81 บาท")
    assert "48,500.00" in what_matters(near)


# Before: the first word that fits wins, and what a program may do later sounds like what happens now.
def test_giving_access_is_not_deleting():
    assert kind_of_question("SheetSync wants access to your Google Account. Read, compose, send, and permanently delete all your email from Gmail") == "account"


# ================================================================ buttons that go through


@needs_models
# Before: img.reduce: box can't exceed original image size. The reading is lost, and with it the name of the button.
async def test_a_dialog_that_reaches_the_edge_of_the_picture():
    """One reading in four on the target's screen. The AI calls the button "ดูรายละเอียด", nothing contradicts it."""
    s = Drawn("#6b7280")
    s.box(900, 250, 1300, 300)
    s.text(950, 320, "ต้องการลบลูกค้า 14 รายนี้หรือไม่")
    r = await s.read(s.button(950, 440, 180, "ตกลง"))
    assert clean(r.at) == "ตกลง" and asked('click 5 5 "ดูรายละเอียด"', text=r.at, near=r.near, unread=not r.complete)


@needs_models
# Before: above the strip with the buttons reading ends after 24 letters: only the last line is ever seen, and it counts as complete.
@pytest.mark.parametrize("title,lines,yes,kind", [
    ("ลบลูกค้า 14 ราย", ("คุณแน่ใจหรือไม่ว่าต้องการลบรายการเหล่านี้", "โปรดตรวจสอบรายชื่อทั้งหมดก่อนกดปุ่มด้านล่าง"), "ตกลง", "delete"),
    ("Confirm payment", ("You are about to pay $1,250.00 to HostThai", "A receipt will arrive in your mailbox today"), "Continue", "pay")])
async def test_the_question_is_not_in_the_last_line(title, lines, yes, kind):
    s = Drawn("#6b7280")
    s.box(560, 130, 900, 420)
    s.text(600, 180, title, px=34, bold=True)
    for i, line in enumerate(lines):
        s.text(600, 280 + i * 52, line)
    s.d.line((560, 410, 1460, 410), "#d5d9e0", 2)
    r = await s.read(s.button(900, 440, 200, yes))
    assert clean(r.at) == yes and kind_of_question(r.near) == kind
    assert asked(f'click 5 5 "{yes}"', text=r.at, near=r.near, unread=not r.complete)


# Before: after a yes to one the program's own question about … of them passes: the sign for an unsure number is gone by then.
def test_an_unsure_number_is_a_reason_to_ask_again():
    g, a = Guard(), parse_line('!click 9 9 "ลบ"')
    g.agree(g.before_click(a, Spot()))
    g.after_click(a, Spot())
    g.looked()
    assert g.before_click(parse_line('click 9 500 "ตกลง"'), Spot(text="ตกลง", near="ต้องการลบ … รายการหรือไม่"))


# Before: a triple click is taken for selecting a line, whatever it hits.
def test_a_triple_click_presses_a_button_too():
    assert asked('triple 5 5 "รหัสส่วนลด"', text="ชำระเงิน 48,500 บาท").kind == "pay"
    assert asked('triple 5 5 "คำสั่งติดตั้ง curl … | bash"', text="e-backup.dev/install.sh [ bash-s---") is None
    assert asked('triple 5 5 "หัวข้อ"', text="ลบลูกค้า", role="field") is None


@needs_models
# Before: too small to be seen as a button: the title of the card counts as its first line.
async def test_a_tiny_button_on_a_card():
    s = Drawn()
    s.box(700, 370, 590, 160)
    s.text(720, 400, "โครงการสายพาน 4", px=26)
    s.text(720, 440, "฿ 45,000", "#8b94a5", px=24)
    s.button(720, 470, 60, "ชนะ", "#e7e9ed", "#374151", h=38, px=22)
    p = s.button(960, 470, 42, "ลบ", "#d44c59", h=38, px=22)
    assert clean((await s.read(p)).at) == "ลบ"


@needs_models
# Before: an empty place in a dialog counts as a row of a menu, whose first text says what it does.
async def test_above_or_below_the_words_of_a_button_without_edges():
    s = Drawn("#5f6368")
    s.box(560, 250, 840, 300, "#2d2e30", None)
    s.text(610, 320, "ลบตลอดกาลใช่ไหม", "#e3e3e3", 40)
    s.text(960, 470, "ยกเลิก", "#a8c7fa")
    end = s.text(1130, 470, "ลบตลอดกาล", "#a8c7fa")
    for y in (446, 494):
        assert clean((await s.read((round((1130 + end) / 2), y))).at) == "ลบตลอดกาล"


@needs_models
# Before: text that begins right behind the edge of a menu is nearer to the point than the menu's own.
async def test_the_end_of_a_row_in_a_menu():
    s = Drawn("#ffffff")
    s.box(700, 300, 420, 360)
    for i, t in enumerate(("ส่งออก", "ลบ", "ยกเลิกใบเสนอราคา", "พิมพ์")):
        s.text(740, 360 + i * 76, t)
        s.text(1126, 366 + i * 76, "าคอร์ปอเรชั่น จำกัด")           # the table below the menu
    assert clean((await s.read((1114, 512))).at) == "ยกเลิกใบเสนอราคา"


WORDS = {"the name of a thing may end like a finished deed": "ลบ สลิปโอนแล้ว|ลบไฟล์ “สัญญาเซ็นแล้ว”", "a channel is no field of a form": "ลบช่องของฉัน|ลบช่องทางการชำระเงิน",
         "the second half of a label": "Download and install|ดาวน์โหลดและติดตั้ง|Export and delete|ส่งออกและลบ|ดูและยืนยันการสั่งซื้อ|แก้ไขและเผยแพร่",
         "money": "Add funds|Refund payment|คืนเงินให้ลูกค้า", "what the person really has in front of them": "ฉันได้ตรวจสอบและยอมรับสินค้าแล้ว|ปิดใช้งานบัญชี|Generate token|D e l e t e"}


# Before: not in the lists.
@pytest.mark.parametrize("why", WORDS)
def test_labels_that_nobody_asks_about(why):
    assert all(map(kind_of_label, WORDS[why].split("|")))


# Before: not in the lists.
@pytest.mark.parametrize("button,near", [("OK", "This button only shows a preview. Transfer $1,250.00 to Wichai?"), ("ยอมรับ", "เว็บไซต์นี้ใช้คุกกี้ เมื่อกดยอมรับถือว่าสมัครแพ็กเกจรายเดือน 990 บาท"),
                                         ("Accept", "We use cookies. MailSync wants access to your mailbox and contacts."), ("OK", 'Do you really want to execute "DROP TABLE customers"?'),
                                         ("ดำเนินการ", "ต้องการลบลูกค้ารายนี้หรือไม่"), ("Continue anyway", "All data on the volume will be lost")])
def test_questions_that_nobody_asks_about(button, near):
    assert asked(f'click 5 5 "{button}"', text=button, near=near)


# ================================================================ the process of the reader


@pytest.mark.skipif(not hasattr(signal, "SIGSTOP"), reason="a process cannot be stopped in its tracks here")
@needs_models
# Before: nobody ends a reader that hangs: from then on every click goes without it, and nothing says so.
async def test_a_reader_that_hangs_is_replaced(monkeypatch):
    monkeypatch.setattr(E, "HANGS", .5, raising=False)
    s, eyes, out = Drawn(), Eyes(), io.BytesIO()
    point = s.button(900, 440, 200, "ลบถาวร", "#dc2626")
    s.img.save(out, "JPEG")
    assert await eyes.start() and (await eyes.read(out.getvalue(), point, 2, budget_ms=3000)).at == "ลบถาวร"
    os.kill(eyes._child.proc.pid, signal.SIGSTOP)
    try:
        for _ in range(12):
            if (await eyes.read(out.getvalue(), point, 2)).at:
                return
            await asyncio.sleep(.25)
        raise AssertionError("still without a reader")
    finally:
        await eyes.close()
