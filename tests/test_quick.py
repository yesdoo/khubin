import pytest

from khubin.core.quick import match, word_for

pytestmark = pytest.mark.usefixtures("as_on_linux")


@pytest.mark.parametrize("text,word", [
    ("หยุด", "stop"), ("หยุดครับ", "stop"), ("หยุดก่อน!", "stop"), ("Stop.", "stop"), ("พอแล้วครับ", "stop"), ("stop it please", "stop"),
    ("ใช่", "yes"), ("ส่งเลยครับ", "yes"), ("ได้เลย", "yes"), ("OK", "yes"), ("Go ahead and send it.", "yes"), ("โอเค", "yes"), ("ทำเลย", "yes"), ("ได้ครับ", "yes"),
    ("ไม่", "no"), ("ไม่ต้องครับ", "no"), ("ยกเลิก", "no"), ("Don't send it", "no"), ("อย่าเพิ่งส่งนะ", "no"),
    ("เดี๋ยวก่อน", "pause"), ("wait", "pause"), ("ทำต่อ", "resume"), ("ทำต่อเลย", "resume"), ("continue", "resume"), ("ต่อเลยครับ", "resume"),
    ("ลบวงออก", "clear"),
])
def test_single_words(text, word):
    assert word_for(text) == word


@pytest.mark.parametrize("text", ["หยุดเพลง", "ส่งเมลหาอนันต์", "ไม่ต้องใส่ลายเซ็น", "stop the music", "yes but change the title first", "ไม่ใช่อันนั้น เอาอันข้างล่าง",
                                  "ยกเลิกคำสั่งซื้อ", "ใช่ แต่แก้หัวข้อก่อน", "", "continue reading the article"])
def test_longer_sentences_go_to_the_ai(text):
    assert word_for(text) is None


@pytest.mark.parametrize("text,app,raw", [
    ("เลื่อนลง", "", "scroll down 8"), ("เลื่อนลงหน่อยครับ", "", "scroll down 8"), ("Scroll down", "Google-chrome", "scroll down 8"), ("เลื่อนลงอีกนิด", "", "scroll down 3"),
    ("ปิดแท็บนี้", "Google-chrome", "key ctrl+w"), ("ย้อนกลับ", "Google-chrome", "key alt+left"), ("go back", "org.gnome.Nautilus", "key alt+left"),
    ("บันทึก", "gnome-text-editor", "key ctrl+s"), ("เปิด Chrome", "", 'open "chrome"'), ("ช่วยเปิดโครมหน่อย", "", 'open "โครม"'), ("open files", "", 'open "files"'),
    ("เปิดโปรแกรม LibreOffice Calc", "", 'open "libreoffice calc"'), ("undo", "libreoffice-writer", "key ctrl+z"),
])
def test_quick_commands(text, app, raw):
    q = match(text, app)
    assert q and [a.raw for a in q.actions] == [raw]


@pytest.mark.parametrize("text,app", [
    ("เลื่อนลงไปหาราคา", "Google-chrome"), ("ปิดแท็บนี้", "gnome-text-editor"), ("copy", "gnome-terminal-server"), ("ย้อนกลับ", "libreoffice-writer"),
    ("copy", "com.mitchellh.ghostty"), ("คัดลอก", "Terminator"), ("copy", "foot"), ("copy", "warp"), ("undo", "guake"), ("save", "lxterminal"),       # there Ctrl+C ends what runs
    ("เปิด Chrome แล้วไปที่ Gmail", ""), ("เปิดไฟล์รายงาน", ""), ("open the report", ""), ("open the first mail", ""), ("เปิดเว็บ pantip", ""), ("open the settings page", ""), ("เปิด youtube.com", ""), ("open a new tab in chrome", ""),
    ("บันทึก", "Google-chrome"), ("scroll down until you see the price", ""), ("save", ""), ("copy", ""),
])
def test_everything_else_goes_to_the_ai(text, app):
    assert match(text, app) is None


def test_only_program_names_may_turn_out_not_to_fit():
    assert match("เปิดนู่นนี่").maybe
    assert not match("เลื่อนลง").maybe


def test_actions_are_fresh_copies():
    a, b = match("เลื่อนลง").actions[0], match("เลื่อนลง").actions[0]
    a.n = 99
    assert b.n == 8
