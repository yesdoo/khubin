import pytest
from khubin.core.actions import BadLine, LineReader, parse_line


def one(line):
    a = parse_line(line)
    assert a is not None, line
    return a


@pytest.mark.parametrize("line,verb,xy,label", [
    ('click 512 304 "Search box"', "click", (512, 304), "Search box"),
    ("click 512, 304", "click", (512, 304), ""),
    ("click (512, 304)", "click", (512, 304), ""),
    ('- click 10 20 "ส่ง"', "click", (10, 20), "ส่ง"),
    ('1. click 10 20 "OK"', "click", (10, 20), "OK"),
    ("`click 10 20`", "click", (10, 20), ""),
    ('double_click 1 2 "file"', "double", (1, 2), "file"),
    ('right 5 6 "row 3"', "right", (5, 6), "row 3"),
    ('click 10.6 20.4 "x"', "click", (11, 20), "x"), ("click 10 20 Delete everything", "click", (10, 20), "Delete everything"),
])
def test_pointing(line, verb, xy, label):
    a = one(line)
    assert (a.verb, (a.x, a.y), a.label) == (verb, xy, label)


def test_a_line_can_be_marked_as_serious():
    a = one('!click 5 6 "Approve"')
    assert a.serious and (a.x, a.y, a.label) == (5, 6, "Approve")
    assert one('! key enter "send"').serious and not one("key enter").serious


def test_click_with_modifier():
    assert one('click 5 6 ctrl "second file"').mods == ["ctrl"]
    assert one('click 5 6 ctrl+shift').mods == ["ctrl", "shift"] and one('click 5 6 ctrl+shift').label == ""


@pytest.mark.parametrize("line,text", [
    (r'type "hello"', "hello"),
    (r'type "a \"quoted\" word"', 'a "quoted" word'),
    (r'type "line 1\nline 2"', "line 1\nline 2"),
    (r'type "C:\\temp"', "C:\\temp"),
    ('type "สวัสดีครับ 123"', "สวัสดีครับ 123"),
    ('type "click 5 5"', "click 5 5"),
    ('type ""', ""),
    ('type "never closed', "never closed"),
    ('type "=SUM(B2:B9)"', "=SUM(B2:B9)"),
])
def test_type(line, text):
    assert one(line).text == text


@pytest.mark.parametrize("line,text,n", [
    ("key enter", "enter", 1), ("key ctrl+l", "ctrl+l", 1), ("key Ctrl+Shift+T", "ctrl+shift+t", 1),
    ('key "ctrl+a"', "ctrl+a", 1), ("key down 3", "down", 3), ("key tab x2", "tab", 2), ("key 5", "5", 1),
    ("press escape", "escape", 1), ("key alt+f4", "alt+f4", 1), ("key ctrl + c", "ctrl+c", 1), ("key +", "+", 1),
    ("key ctrl++", "ctrl++", 1), ('key enter "send the message"', "enter", 1), ("key ctrl shift t", "ctrl+shift+t", 1),
    ("key F5", "f5", 1), ("key backspace 99", "backspace", 50), ('key "down" 3', "down", 3), ('key "ctrl+a" x2', "ctrl+a", 2), ('key "alt 4"', "alt 4", 1), ('key "+"', "+", 1),
])
def test_key(line, text, n):
    a = one(line)
    assert (a.verb, a.text, a.n) == ("key", text, n)


def test_key_may_carry_a_name():
    assert one('key enter "ส่งข้อความ"').label == "ส่งข้อความ"
    assert one('hold space 700 "jump"').n == 700
    a = one('!key "enter" "Confirm" "ยืนยัน QT-031"')           # the guard judges the name: without it nobody was asked before a message went out
    assert (a.text, a.label, a.note) == ("enter", "Confirm", "ยืนยัน QT-031")
    assert one('hold "space" 700').n == 700


def test_scroll_and_drag():
    a = one("scroll 960 540 down 8")
    assert (a.x, a.y, a.direction, a.n) == (960, 540, "down", 8)
    assert one("scroll 1 1 up").n == 5
    a = one('drag 1 2 300 400 "slider"')
    assert (a.x, a.y, a.x2, a.y2) == (1, 2, 300, 400)


def test_wait():
    assert (one("wait 500").n, one("wait 2").n, one("wait").text, one("wait settle").text) == (500, 2000, "settle", "settle")


def test_talking_and_drawing():
    assert one('say "เสร็จแล้ว"').text == "เสร็จแล้ว"
    assert one("done เปิดให้แล้ว").text == "เปิดให้แล้ว"
    assert one("done").text == ""
    assert one('circle 50 60 20 "กดตรงนี้"').n == 20
    assert one('draw "M10 10 L200 200"').text == "M10 10 L200 200"
    assert one('style background #101820 text "#ffffff"').text == "background=#101820 text=#ffffff"
    assert one('guide 40 50 25 "กดปุ่มนี้"').ends_reply
    oval = one('guide 40 50 70 16 "กดปุ่มนี้"')
    assert (oval.n, oval.y2, one("circle 5 5 30").y2) == (70, 16, 30)


@pytest.mark.parametrize("line", ["", "   ", "# note", "I will click the button now.", "Click the button", "clicked it",
                                  "The box is open", "```", "wait_for_it", "Done!"])
def test_remarks_are_not_actions(line):
    assert parse_line(line) is None


@pytest.mark.parametrize("line", [
    "done with the first field, now the second", "done, now the second field", "done filling in the form", "open the settings menu first", "open Settings and look at it",
    "focus on the left panel", "focus is on the wrong field", "say hello to the user", "ask the person which one", "fail to load the page", "url bar shows another page",
    "look at the dialog that has opened", "look for the button", "move on to the next field", "right now the page is loading", "right, the dialog is open", "double check the total",
    "double-check it", "middle of the page", "hold on, it is still loading", "key point: the button is grey", "text in the field is wrong", "box is ticked", "clear the field first",
    "mute the tab"])
def test_a_sentence_that_begins_like_an_action_is_none(line):
    assert parse_line(line) is None


@pytest.mark.parametrize("line,text", [
    ("done opened YouTube", "opened YouTube"), ("done: the file is saved", "the file is saved"), ("done The file is saved.", "The file is saved."), ("done เปิด Chrome ให้แล้ว ครับ", "เปิด Chrome ให้แล้ว ครับ"),
    ("done google เปิดแล้ว ดูได้เลย", "google เปิดแล้ว ดูได้เลย"), ("done all set", "all set"), ("done he abierto YouTube", "he abierto YouTube"), ("ask which file is it?", "which file is it?"),
    ("open google chrome", "google chrome"), ("open Google Chrome", "Google Chrome"), ("open Call of Duty", "Call of Duty"), ("open visual studio code", "visual studio code"),
    ("focus The plan for May - Writer", "The plan for May - Writer"), ("open โปรแกรม คิดเลข", "โปรแกรม คิดเลข"), ("url example.com/a b", "example.com/a b"), ("say hello", "hello"),
    ('done "with the first field, now the second"', "with the first field, now the second"), ("fail: it is not there", "it is not there")])
def test_quotes_that_were_forgotten(line, text):
    assert one(line).text == text


def test_a_look_and_a_wait_with_a_reason_are_still_what_they_say():
    assert one("look to see the result").verb == one("look again").verb == "look" and one("wait for the page to load").verb == "wait" and one("clear").verb == "clear"


@pytest.mark.parametrize("line", ["click 3 times on the 2 icons", "double 1 of the 5 rows", "scroll 2 pages down, 3 times", "right click the file"])
def test_numbers_in_a_sentence_are_no_place(line):
    with pytest.raises(BadLine):
        parse_line(line)


@pytest.mark.parametrize("line", ["click x 450 y 120", 'click on "Save" at 450 120', 'click "Save" 450 120', "click ctrl 450 120", "click 450 , 120", "text at 450 120 \"a\""])
def test_a_place_may_stand_anywhere(line):
    assert (one(line).x, one(line).y) == (450, 120)


def test_a_sentence_does_not_end_a_text_that_is_typed():
    assert feed('type "Dear Anan,\ndone with the report\nsee you"\nkey enter\n') == ['type "Dear Anan,\ndone with the report\nsee you"', "key enter"]


@pytest.mark.parametrize("line", ["click", "click 5", "click the button", "type hello", "scroll 5 5", "drag 1 2 3",
                                  "key", 'draw "javascript:alert(1)"', "style purple-ish", "open", 'ask ""'])
def test_broken_actions_raise(line):
    with pytest.raises(BadLine):
        parse_line(line)


def feed(*pieces, end=True):
    r = LineReader()
    out = [x for p in pieces for x in r.feed(p)]
    return out + (list(r.finish()) if end else [])


def test_reader_yields_a_line_only_when_complete():
    assert feed("click 1", "0 20\nkey en", end=False) == ["click 10 20"]
    assert feed("click 1", "0 20\nkey en", "ter") == ["click 10 20", "key enter"]


def test_reader_joins_real_newlines_inside_type():
    got = feed('type "first line\nsecond line"\nkey enter\n')
    assert got == ['type "first line\nsecond line"', "key enter"]
    assert parse_line(got[0]).text == "first line\nsecond line"


def test_forgotten_quote_does_not_swallow_the_next_action():
    assert feed('type "hello\nkey enter\nclick 5 6\n') == ['type "hello', "key enter", "click 5 6"]


def test_reader_handles_every_split_point():
    text = 'click 10 20 "ส่ง"\ntype "a \\"b\\" ค"\nkey enter\n'
    want = text.strip().split("\n")
    for i in range(len(text)):
        assert feed(text[:i], text[i:]) == want
