"""core/eyes_worker.py: does it read the right words? On drawn pictures, with the real models (skipped without them).

How often it is right on real programs and web pages was measured separately, with thousands of buttons.
"""
import io
import random
import re
import sys
from pathlib import Path

import pytest
import pytest_asyncio

pytest.importorskip("onnxruntime")
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features  # noqa: E402

from khubin.core.eyes import Eyes, eyes_dir, missing  # noqa: E402
from khubin.core.words import clean, kind_of_label, kind_of_question  # noqa: E402

pytestmark = [pytest.mark.asyncio(loop_scope="module"), pytest.mark.skipif(bool(missing(eyes_dir())), reason="the models are not installed")]
FONTS = Path(__file__).parents[1] / "khubin" / "ui" / "web" / "fonts"
TYPEWRITER = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
WIDE, HIGH = 1400, 800              # what the core sends: 700 x 400 css px of a screen at 200 %


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def eyes():
    e = Eyes()
    assert await e.start()
    yield e
    await e.close()


def font(text, px, bold=False, file=None):
    script = "thai" if re.search("[ก-๛]", text) else "latin"
    return ImageFont.truetype(file or str(FONTS / f"plex-{script}-{600 if bold else 400}.woff2"), px)


def write(draw, x, y, text, color, px, anchor="l", **kw):
    """One line of text around the height y, Thai and Latin each in their own font. Returns the middle of every letter."""
    if re.search("[ก-๛]", text) and not features.check("raqm"):
        pytest.skip("this Pillow does not put Thai letters together as programs do")
    parts = [(t, font(t, px, **kw)) for t in re.findall("[ก-๛]+|[^ก-๛]+", text)]
    x -= sum(f.getlength(t) for t, f in parts) * {"l": 0, "m": .5, "r": 1}[anchor]
    middles = []
    for t, f in parts:
        draw.text((x, y + .33 * px), t, color, f, "ls")
        middles += [x + (f.getlength(t[:i]) + f.getlength(t[:i + 1])) / 2 for i in range(len(t))]
        x += f.getlength(t)
    return middles


class Screen:
    """A piece of a screen."""

    def __init__(self, paper="#ffffff"):
        self.img = Image.new("RGB", (WIDE, HIGH), paper)
        self.d = ImageDraw.Draw(self.img)

    def text(self, x, y, text, color="#1b1f27", px=28, anchor="l", **kw):
        write(self.d, x, y, text, color, px, anchor, **kw)
        return x, y

    def button(self, x, y, w, h, text, fill="#2563eb", color="#ffffff", line=None, px=28, **kw):
        self.d.rounded_rectangle((x, y, x + w, y + h), 12, fill, line, 2)
        return self.text(x + w // 2, y + h // 2, text, color, px, "m", **kw)

    def jpeg(self):
        out = io.BytesIO()
        self.img.save(out, "JPEG", quality=90)
        return out.getvalue()


async def at(eyes, s, point, **kw):
    r = await eyes.read(s.jpeg(), point, 2, budget_ms=3000, **kw)      # this computer may be busy
    return clean(r.at)


@pytest.mark.parametrize("text", ["ส่ง", "ลบ", "ลบถาวร", "ชำระเงิน", "สั่งซื้อ", "ซื้อเลย", "เผยแพร่", "ติดตั้ง", "ยกเลิกคำสั่งซื้อ", "ไม่บันทึก", "บันทึก", "ค้นหา", "ถัดไป",
                                  "Send", "Delete", "Pay now", "Discard changes", "Don't save", "Log out", "Save", "Next", "Sent items", "OK"])
@pytest.mark.parametrize("look", ["filled", "outlined", "dark", "pale", "link"])
async def test_single_buttons(eyes, text, look):
    s = Screen({"dark": "#17191f"}.get(look, "#ffffff"))
    fill, color, line = {"filled": ("#dc2626", "#ffffff", None), "outlined": ("#ffffff", "#1b1f27", "#d5d9e0"), "dark": ("#2a2e38", "#f2f4f8", "#3b414d"),
                         "pale": ("#eef0f3", "#8b94a5", None), "link": ("#ffffff", "#0b63c5", None)}[look]
    p = s.button(560, 440, 280, 72, text, fill, color, line)
    got = await at(eyes, s, p)
    assert got == text and kind_of_label(got) == kind_of_label(text)


@pytest.mark.parametrize("px", [22, 24, 28, 36, 48])
@pytest.mark.parametrize("text", ["ลบบัญชี", "Subscribe"])
async def test_small_and_large_letters(eyes, text, px):
    s = Screen()
    assert await at(eyes, s, s.button(500, 420, 400, 100, text, px=px)) == text


async def test_the_point_may_be_on_the_edge_of_the_button(eyes):
    s = Screen()
    s.button(180, 440, 300, 72, "Delete", "#dc2626")
    s.button(490, 440, 420, 72, "Keep")                 # only a small gap, and the neighbour's text is nearer to the point
    s.button(920, 440, 300, 72, "Send", "#16a34a")
    assert await at(eyes, s, (500, 476)) == "Keep" and await at(eyes, s, (900, 450)) == "Keep"
    assert await at(eyes, s, (470, 505)) == "Delete" and await at(eyes, s, (928, 446)) == "Send"


async def test_links_in_a_row(eyes):
    s, places, x = Screen(), {}, 420
    for i, t in enumerate(("แก้ไข", "ลบ", "Share", "View")):
        if i:
            x = int(s.d.textlength(" ", font("a", 28))) + s.text(x, 480, "|")[0] + 16
        places[t] = (x + int(s.d.textlength(t, font(t, 28))) // 2, 480)
        s.text(x, 480, t, "#0b63c5")
        x += int(s.d.textlength(t, font(t, 28))) + 10
    for t, p in places.items():
        assert await at(eyes, s, p) == t


async def test_the_middle_of_a_menu_row_is_not_the_shortcut(eyes):
    s = Screen("#e8eaee")
    s.d.rounded_rectangle((420, 300, 980, 640), 16, "#ffffff", "#c9ced6", 2)
    for i, (t, keys) in enumerate((("Save", "Ctrl+S"), ("Move to Trash", "Delete"), ("ลบถาวร", "Shift+Delete"), ("Undo", "Ctrl+Z"))):
        s.d.ellipse((446, 352 + i * 70 - 12, 470, 352 + i * 70 + 12), outline="#444", width=4)
        s.text(500, 352 + i * 70, t)
        s.text(950, 352 + i * 70, keys, "#8b94a5", anchor="r")
    assert [await at(eyes, s, (700, 352 + i * 70)) for i in range(4)] == ["Save", "Move to Trash", "ลบถาวร", "Undo"]


async def test_the_explanation_below_a_title_is_not_the_label(eyes):
    s = Screen("#f4f5f7")
    s.d.rounded_rectangle((150, 420, 1250, 540), 20, "#ffffff", "#dfe3e8", 2)
    s.text(200, 462, "File history", px=30)
    s.text(200, 504, "Remove saved data and files", "#8b94a5", px=24)
    assert await at(eyes, s, (700, 480)) == "File history"


async def test_a_label_on_two_rows(eyes):
    s = Screen()
    s.d.rounded_rectangle((600, 420, 800, 540), 12, "#7c3aed")
    s.text(700, 462, "ปิดโดยไม่", "#fff", anchor="m")
    s.text(700, 500, "บันทึก", "#fff", anchor="m")
    assert await at(eyes, s, (700, 480)) == "ปิดโดยไม่บันทึก"


async def test_an_icon_before_the_text_is_left_out(eyes):
    s = Screen()
    s.d.rounded_rectangle((560, 440, 840, 512), 12, "#dc2626")
    s.d.polygon([(600, 464), (628, 464), (625, 492), (603, 492)], "#ffffff")
    s.d.rectangle((598, 457, 630, 460), "#ffffff")
    s.text(648, 476, "ลบไฟล์", "#ffffff")
    got = await at(eyes, s, (700, 476))
    assert got == "ลบไฟล์" and kind_of_label(got) == "delete"


@pytest.mark.skipif(not Path(TYPEWRITER).exists(), reason="no typewriter font")
async def test_a_typewriter_face_has_wide_spaces(eyes):
    s = Screen()
    s.d.rounded_rectangle((500, 440, 900, 512), 12, "#111827")
    s.text(700, 476, "Delete branch", "#ffffff", anchor="m", file=TYPEWRITER)
    assert await at(eyes, s, (700, 476)) == "Delete branch"


async def test_buttons_on_pictures(eyes):
    rnd = random.Random(4)
    small = Image.new("RGB", (28, 16))
    small.putdata([(rnd.randint(20, 130), rnd.randint(40, 120), rnd.randint(40, 150)) for _ in range(28 * 16)])
    for text in ("จองเลย", "Subscribe"):
        s = Screen()
        s.img.paste(small.resize((WIDE, HIGH), Image.BICUBIC).filter(ImageFilter.GaussianBlur(3)))
        s.d.rounded_rectangle((540, 436, 860, 516), 40, None, "#ffffff", 4)
        assert await at(eyes, s, s.text(700, 476, text, "#ffffff", 34, "m", bold=True)) == text


def dialog(title, text, no, yes, x=360, wide=680):
    s = Screen("#6b7280")
    s.text(60, 200, "Do you want to delete old drafts?", "#1b1f27")        # on the page behind: not part of the question
    s.d.rounded_rectangle((x, 250, x + wide, 560), 24, "#ffffff")
    s.text(x + 44, 306, title, bold=True, px=32)
    s.text(x + 44, 366, text, "#5a6372")
    s.d.line((x, 440, x + wide, 440), "#dfe3e8", 2)
    s.button(x + wide - 420, 464, 180, 68, no, "#ffffff", "#1b1f27", "#dfe3e8")
    return s, s.button(x + wide - 220, 464, 180, 68, yes)


@pytest.mark.parametrize("title,text,no,yes,kind", [
    ("ลบลูกค้า", "คุณแน่ใจหรือไม่ว่าต้องการลบลูกค้ารายนี้", "ยกเลิก", "ตกลง", "delete"),
    ("ยืนยันการโอนเงิน", "ต้องการโอนเงินตอนนี้หรือไม่", "กลับ", "ยืนยัน", "pay"),
    ("File exists", "Notes already exists. Replace it?", "Cancel", "Replace", "overwrite"),
    ("เรียบร้อย", "บันทึกข้อมูลเรียบร้อยแล้ว", "ปิด", "ตกลง", None),
    ("Settings saved", "They are active now.", "Close", "OK", None)])
async def test_the_question_around_a_button_that_says_nothing(eyes, title, text, no, yes, kind):
    s, p = dialog(title, text, no, yes)
    r = await eyes.read(s.jpeg(), p, 2, budget_ms=3000)
    assert clean(r.at) == yes and r.complete and kind_of_question(r.near) == kind
    assert text.split()[-1][:8] in r.near and "drafts" not in r.near


async def test_below_no_the_question_is_read_too(eyes):
    """In many programs of Windows it throws the work away."""
    s, p = dialog("Notepad", "Do you want to save changes to Untitled?", "Yes", "No")
    r = await eyes.read(s.jpeg(), p, 2, budget_ms=3000)
    assert clean(r.at) == "No" and r.complete and "save changes to Untitled" in r.near


async def test_the_question_is_only_read_when_it_is_needed(eyes):
    s, p = dialog("ลบลูกค้า", "คุณแน่ใจหรือไม่ว่าต้องการลบลูกค้ารายนี้", "ยกเลิก", "ลบเลย")
    r = await eyes.read(s.jpeg(), p, 2, budget_ms=3000)
    assert (clean(r.at), r.near, r.complete) == ("ลบเลย", "", True)
    r = await eyes.read(s.jpeg(), p, 2, budget_ms=3000, question=True)
    assert clean(r.at) == "ลบเลย" and kind_of_question(r.near) == "delete" and r.complete


async def test_a_question_that_leaves_the_picture_is_not_complete(eyes):
    s, p = dialog("ลบลูกค้า", "คุณแน่ใจหรือไม่ว่าต้องการลบลูกค้ารายนี้", "ยกเลิก", "ตกลง", x=-250, wide=1000)
    r = await eyes.read(s.jpeg(), p, 2, budget_ms=3000)
    assert clean(r.at) == "ตกลง" and not r.complete


async def test_no_time_for_the_question(eyes):
    s, p = dialog("ลบลูกค้า", "คุณแน่ใจหรือไม่ว่าต้องการลบลูกค้ารายนี้", "ยกเลิก", "ตกลง")
    for budget in (1, 5, 15):
        r = await eyes.read(s.jpeg(), p, 2, budget_ms=budget)
        assert not r.complete and r.near == ""


async def test_an_empty_place(eyes):
    r = await eyes.read(Screen().jpeg(), (700, 480), 2, budget_ms=3000)
    assert (r.at, r.near, r.complete) == ("", "", False)


async def test_any_picture_and_any_point(eyes):
    s = Screen()
    p = s.button(560, 440, 280, 72, "Delete")
    for change in (lambda i: i.convert("L"), lambda i: i.convert("RGBA"), lambda i: i.convert("P")):
        out = io.BytesIO()
        change(s.img).save(out, "PNG")
        assert (await eyes.read(out.getvalue(), p, 2, budget_ms=3000)).at == "Delete"
    for point in ((-50, 9999), (0, 0), (1399, 799)):
        assert await at(eyes, s, point) in ("", "Delete")
    for size in ((1, 1), (30, 20), (60, 500), (900, 24)):
        out = io.BytesIO()
        Image.new("RGB", size, "#abcdef").save(out, "JPEG")
        assert (await eyes.read(out.getvalue(), (size[0] // 2, size[1] // 2), 2, budget_ms=3000)).at == ""
    half = s.img.resize((WIDE // 2, HIGH // 2), Image.LANCZOS)              # a screen at 100 %
    out = io.BytesIO()
    half.save(out, "JPEG", quality=90)
    assert (await eyes.read(out.getvalue(), (p[0] // 2, p[1] // 2), 1, budget_ms=3000)).at == "Delete"


async def test_rubbish_is_reported_and_forgotten(eyes, caplog, monkeypatch):
    from khubin.core import eyes as E
    monkeypatch.setattr(E.log, "propagate", True)
    s = Screen()
    p = s.button(560, 440, 280, 72, "Send")
    for data in (b"", b"\xff\xd8\xff rubbish", s.jpeg()[:900], b"\0" * 100_000):
        assert not (await eyes.read(data, p, 2, budget_ms=3000)).complete
    assert caplog.records and await at(eyes, s, p) == "Send"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="asks Linux how much memory the reader has")
async def test_reading_on_and_on_takes_no_more_memory(eyes):
    def used():
        return int(re.search(r"VmRSS:\s+(\d+)", Path(f"/proc/{eyes._child.proc.pid}/status").read_text())[1]) / 1024
    s, p = dialog("ลบลูกค้า", "คุณแน่ใจหรือไม่ว่าต้องการลบลูกค้ารายนี้", "ยกเลิก", "ตกลง")
    data = [s.jpeg() for s in [s]] + [Screen().jpeg()]
    for i in range(20):
        await eyes.read(data[i % 2], p, 2, budget_ms=3000)
    before = used()
    for i in range(100):
        await eyes.read(data[i % 2], (p[0] + i % 7, p[1]), 2, budget_ms=3000)
    assert used() - before < 25


def tile(s, x, y, text, shape, color="#1b1f27"):
    """An icon with its text below it, as in a ribbon or on the start page of a bank."""
    {"plus": lambda: (s.d.rectangle((x - 20, y - 3, x + 20, y + 3), color), s.d.rectangle((x - 3, y - 20, x + 3, y + 20), color)),
     "bin": lambda: s.d.polygon([(x - 18, y - 16), (x + 18, y - 16), (x + 14, y + 22), (x - 14, y + 22)], color),
     "ring": lambda: s.d.ellipse((x - 20, y - 20, x + 20, y + 20), outline=color, width=6)}[shape]()
    s.text(x, y + 48, text, color, 24, "m")


async def test_the_text_below_an_icon_belongs_to_it(eyes):
    s, places = Screen("#f4f5f7"), {"โอนเงิน": (500, "plus"), "Delete": (680, "bin"), "ประวัติ": (860, "ring")}
    for text, (x, shape) in places.items():
        tile(s, x, 440, text, shape)
    for text, (x, _) in places.items():
        for y in (440, 456, 488):                       # on the icon, at its foot, on the text
            assert await at(eyes, s, (x, y)) == text, (text, y)


@pytest.mark.parametrize("gap", [6, 9, 12])
async def test_a_thai_verb_and_its_latin_object_stay_together(eyes, gap):
    """Read alone, "report.docx" would look harmless. Some Thai faces have spaces of half a letter's height."""
    s = Screen()
    s.d.rounded_rectangle((540, 440, 860, 512), 12, "#e5e7eb")
    s.text(580, 476, "ลบ", px=30)
    s.text(580 + int(s.d.textlength("ลบ", font("ลบ", 30))) + gap, 476, "report.docx", px=30)
    for x in (590, 700, 770):
        assert kind_of_label(await at(eyes, s, (x, 476))) == "delete"


async def test_a_price_or_a_counter_is_read_with_the_words_on_its_button(eyes):
    s = Screen()
    s.d.rounded_rectangle((400, 440, 1000, 520), 12, "#16a34a")
    s.text(440, 480, "สั่งซื้อ", "#ffffff")
    s.text(960, 480, "1,290", "#ffffff", anchor="r")
    s.d.rounded_rectangle((400, 560, 640, 632), 12, "#e5e7eb")
    s.d.ellipse((420, 576, 460, 616), "#e11d48")
    s.text(440, 596, "12", "#ffffff", 22, "m")
    s.text(476, 596, "ลบ")
    for x in (470, 700, 920):
        assert kind_of_label(await at(eyes, s, (x, 480))) == "pay"
    assert kind_of_label(await at(eyes, s, (440, 596))) == "delete"


async def test_the_arrow_beside_a_button_is_not_that_button(eyes):
    s = Screen()
    s.d.rounded_rectangle((560, 440, 840, 512), 12, "#2563eb")
    s.d.rectangle((776, 440, 777, 512), "#8fb0f5")
    s.d.polygon([(796, 470), (820, 470), (808, 484)], "#ffffff")
    s.text(668, 476, "Send", "#ffffff", anchor="m")
    assert await at(eyes, s, (668, 476)) == "Send"
    assert await at(eyes, s, (808, 476)) == "" == await at(eyes, s, (790, 456))


async def test_the_empty_part_of_a_row_with_a_check_box(eyes):
    s = Screen()
    for i, t in enumerate(("Compose", "ลบถาวร", "Show more")):
        s.d.rounded_rectangle((420, 420 + i * 48, 446, 446 + i * 48), 4, None, "#6b7280", 3)
        s.text(462, 433 + i * 48, t)
    assert [await at(eyes, s, (690, 433 + i * 48)) for i in range(3)] == ["Compose", "ลบถาวร", "Show more"]
    assert await at(eyes, s, (1200, 433)) == ""         # too far away to mean it


async def test_letters_that_look_like_others():
    from khubin.core.eyes_nets import Read
    from khubin.core.eyes_text import lookalikes
    for wrong, right in (("aU report.docx", "ลบ report.docx"), ("au", "ลบ"), ("aบบัญชี", "ลบบัญชี"), ("Café au lait", "Café au lait"), ("AU", "AU"), ("auto", "auto"), ("Data", "Data")):
        assert lookalikes(Read(wrong, .9, None)).text == right


# ------------------------------------------------------------ amounts of money: a wrong one on the card is worse than none


@pytest.mark.parametrize("amount", ["฿1,250.50", "43,067.50 บาท", "1,713,900 บาท", "THB 285.00", "฿850", "$1,299.00"])
async def test_an_amount_is_read_as_it_stands_there(eyes, amount):
    s, p = dialog("ยืนยันการชำระเงิน", f"ยอดชำระ {amount} ต้องการชำระหรือไม่", "ยกเลิก", "ยืนยัน")
    r = await eyes.read(s.jpeg(), p, 2, budget_ms=3000)
    assert amount.replace(" ", "") in r.near.replace(" ", ""), r.near
    s = Screen()
    p = s.button(480, 440, 440, 76, f"ชำระ {amount}")
    assert amount.replace(" ", "") in (await at(eyes, s, p)).replace(" ", "")


async def test_cells_and_lines_that_stand_apart_are_not_run_together(eyes):
    s = Screen("#6b7280")
    s.d.rounded_rectangle((360, 200, 1040, 560), 24, "#ffffff")
    for i, (name, amount) in enumerate((("ราคาสินค้า", "1,250.50 บาท"), ("ส่วนลด", "50 บาท"), ("รวม", "1,200.50 บาท"))):
        s.text(404, 250 + i * 52, name)
        s.text(620, 250 + i * 52, amount)
    s.text(404, 420, "จำนวน 3 ชิ้น")
    p = s.button(820, 464, 180, 68, "ตกลง")
    near = (await eyes.read(s.jpeg(), p, 2, budget_ms=3000)).near
    for text in ("ราคาสินค้า 1,250.50 บาท", "ส่วนลด 50 บาท", "รวม 1,200.50 บาท", "จำนวน 3"):
        assert f" {text}" in f" {near}", near


async def test_a_sentence_that_goes_on_in_the_next_line_stays_one(eyes):
    s = Screen("#6b7280")
    s.d.rounded_rectangle((360, 250, 940, 560), 24, "#ffffff")
    s.text(404, 310, "คุณแน่ใจแล้วหรือไม่ว่าตอนนี้ต้องการ", px=30)
    s.text(404, 356, "ลบลูกค้ารายนี้", px=30)
    p = s.button(720, 464, 180, 68, "ตกลง")
    assert "ต้องการลบลูกค้า" in (await eyes.read(s.jpeg(), p, 2, budget_ms=3000)).near


async def test_numbers_that_the_readers_do_not_agree_on_are_left_out():
    import numpy as np
    from khubin.core.eyes_nets import Read
    from khubin.core.eyes_text import checked, in_figures

    def merged(shown, quick, sure, *more):
        img = Image.new("L", (400, 60), 255)
        places = np.array(write(ImageDraw.Draw(img), 10, 30, shown, 0, 40))
        return checked(quick, [quick, *more], Read(sure, .9, places), np.asarray(img))
    assert merged("฿1,250.50", "81,250.50", "$1,250.50") == "฿1,250.50"             # what they really say to a ฿
    assert merged("฿1,250.50", "S1,250.50", "B1,250.50") == "฿1,250.50"
    assert merged("$1,250.50", "$1,250.50", "$1,250.50") == "$1,250.50"
    assert merged("THB 25,381", "THB 25.381", "THB 25,381") == "THB 25,381"
    assert merged("7,250", "1,250", "7,250") == "…"
    assert merged("7,250", "7,250", "") == "…"
    assert merged("ห้อง B203", "ห้อง B203", "ห้อง B203") == "ห้อง B203"
    assert merged("3 files", "3 files", "files") == "3 files"                         # a single digit is no amount
    assert [in_figures(t) for t in ("64.540.23", "1.250", "12,42484", "1250.5", "25.12.2026")] == ["64,540.23", "1,250", None, "1250.5", None]
