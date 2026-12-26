import pytest

from khubin.core.actions import parse_line
from khubin.core.guard import Ask, Focus, Guard, Refuse, Spot, harmless_command, kind_of_label, looks_like_card

pytestmark = pytest.mark.usefixtures("as_on_linux")

RISKY = {
    "send": ["Send data", "Send crash report", "ส่งข้อมูล", "ส่งข้อมูลการใช้งานให้ลูกค้า", "Send", "send", "Send message", "Send button", "Send now", "Submit", "Submit form", "ส่ง", "ส่งข้อความ", "ส่งเมล", "ส่งเลย",
             "ปุ่มส่ง", "ส่งใบเสนอราคา", "ส่งคำขอ", "ยืนยันการส่ง", "ส่งแบบฟอร์ม", "send the message", "ส่งไฟล์", "ส่งให้ลูกค้า", "Send invoice", "Send report", "ส่งรายงาน", "ส่งขออนุมัติ", "Ask to join", "Add friend", "เพิ่มเพื่อน", "Request refund"],
    "publish": ["Publish", "Post", "Share", "Go live", "Merge pull request", "Deploy", "เผยแพร่", "โพสต์", "แชร์", "Post now"],
    "delete": ["Delete", "Delete permanently", "Delete forever", "Empty Trash", "Uninstall", "Erase disk", "Remove", "Delete account", "ลบ", "ลบถาวร",
               "ลบรายการ", "ลบไฟล์", "ลบเลย", "ล้างถังขยะ", "ยืนยันการลบ", "ถอนการติดตั้ง", "ปุ่มลบ", "Delete selected", "Remove member", "ลบออก",
               "Delete this row", "ลบทั้งหมด", "Unsubscribe", "ลบชีต", "ลบที่อยู่", "ลบแชท", "ลบโพสต์", "ล้างประวัติการค้นหา", "ล้างถังรีไซเคิล", "Clear search history", "Remove card", "Unsend", "Empty folder", "Drop", "Forget This Network", "Terminate instance", "Clear storage",
               "ทำการลบ", "ทำการลบข้อมูล", "เทขยะ", "ล้างขยะ"],
    "pay": ["Pay now", "Buy now", "Place order", "Place your order", "Confirm payment", "Subscribe", "Pay ฿1,250", "Complete purchase", "ชำระเงิน",
            "สั่งซื้อ", "ซื้อเลย", "ยืนยันการสั่งซื้อ", "โอนเงิน", "จ่ายเงิน", "ยืนยันคำสั่งซื้อ", "Buy", "Book now", "จองเลย", "Confirm booking", "Send money", "ทำการสั่งซื้อ", "ทำการชำระเงิน", "ทำการจอง"],
    "account": ["Allow", "Authorize", "Grant access", "Install", "I agree", "Accept the terms and conditions", "อนุญาต", "ติดตั้ง", "Change password",
                "Create account", "Sign up", "ยอมรับเงื่อนไข", "I have read and agree to the terms", "I accept the privacy policy", "Agree and continue", "Agree & Join", "Create access key", "Invite members", "Allow notifications", "Add to Chrome"],
    "discard": ["Don't Save", "Don’t save", "Discard", "Discard changes", "Close without saving", "ไม่บันทึก", "ละทิ้ง", "Close without Saving"],
    "overwrite": ["Overwrite", "Replace file", "Replace the file in the destination", "แทนที่ไฟล์", "เขียนทับ"],
    "cancel": ["Cancel order", "Cancel subscription", "ยกเลิกคำสั่งซื้อ", "ยกเลิกการจอง", "ยกเลิกใบสั่งขาย", "Cancel my booking", "ยกเลิกเที่ยวบิน", "Cancel ride", "Cancel selected items", "ยืนยันการยกเลิก", "End membership"],
    "step": ["Stop the server", "Restart service", "หยุดเซิร์ฟเวอร์", "ยื่นคำขอ", "ยื่นแบบ", "ยืนยันการยื่นแบบ", "อนุมัติ", "ไม่อนุมัติ", "Validate", "ยืนยันการจัดส่ง", "Kill Process", "ผ่านรายการ", "ทำการอนุมัติ"],
    "power": ["Shut Down", "Power Off", "Restart computer", "Log Out", "Sign out", "ปิดเครื่อง", "รีสตาร์ท", "ออกจากระบบ", "ลงชื่อออก", "ปิดระบบ", "เริ่มเครื่องใหม่"],
}

SAFE = ["Search", "Save", "OK", "Cancel", "Next", "Close", "Open", "New message", "Compose", "Reply", "Reply all", "Forward", "Sent", "Sender", "Sent items",
        "Inbox", "Deleted Items", "Recently deleted", "Trash", "Payment history", "Payment method", "Order history", "Postal code", "Post code", "Posts",
        "Add to cart", "Checkout", "View cart", "Undo delete", "Clear search", "Remove filter", "Delete filter", "Show password", "Forgot password?",
        "Send to back", "Settings", "File", "Edit", "Copy", "Paste", "Download", "Upload", "Filter", "Sort", "Cancel search", "ยกเลิกการเลือก", "Don't send", "Send usage data", "Send anonymous usage statistics", "Share diagnostics", "ส่งข้อมูลการใช้งาน",
        "บันทึก", "ค้นหา", "ยกเลิก", "ตกลง", "ปิด", "เปิด", "ถัดไป", "ที่อยู่จัดส่ง", "การจัดส่ง", "ส่งออก", "ส่งออกเป็น PDF", "ส่งต่อ", "ผู้ส่ง", "ส่งแล้ว",
        "ใบส่งของ", "ขนส่ง", "ประวัติการสั่งซื้อ", "ช่องทางการชำระเงิน", "วันที่ส่ง", "ลบตัวกรอง", "ล้างการค้นหา", "เขียนข้อความ", "เพิ่มลงตะกร้า", "ตอบกลับ",
        "แก้ไข", "รายการสั่งซื้อ", "กล่องจดหมาย", "ถังขยะ", "เงื่อนไขการชำระเงิน", "สถานะการส่ง", "การตั้งค่า", "ดูรายละเอียด", "Payslip", "Delivery date",
        "Column B", "the first result", "Restart video", "Share of voice report", "Buy again", "Purchase orders", "To pay", "View release notes", "ติดตั้งแล้ว", "เลือกซื้อสินค้าต่อ", "Remove background", "ลบพื้นหลัง", "ยกเลิกฟรี",
        "ทำการค้นหา", "ทำการบ้าน", "ทำการส่งออก", "วันทำการ", "ปิดระบบเสียง", "ลงชื่อเข้าใช้", "เอาแท็กด่วนออก", "เอาตัวกรองออก"]


@pytest.mark.parametrize("kind,label", [(k, w) for k, ws in RISKY.items() for w in ws])
def test_risky_labels(kind, label):
    assert kind_of_label(label) == kind


@pytest.mark.parametrize("label", SAFE)
def test_safe_labels(label):
    assert kind_of_label(label) is None


def click(label):
    return parse_line(f'click 10 20 "{label}"')


def test_what_we_read_ourselves_counts_even_when_the_ai_calls_it_something_else():
    g = Guard()
    assert g.before_click(click("Next"), Spot(name="Pay now")) == Ask("pay", "Pay now")
    assert g.before_click(click("Next"), Spot(text="ลบถาวร")) == Ask("delete", "ลบถาวร")
    assert g.before_click(click("Next"), Spot(name="Next", text="Next")) is None


def test_the_ai_may_mark_a_step_itself():
    assert Guard().before_click(parse_line('!click 5 5 "Make it so"'), Spot()) == Ask("step", "Make it so")
    assert Guard().before_click(parse_line('!click 5 5 "Send"'), Spot()).kind == "send"
    assert Guard().before_key(parse_line('!key enter "make it so"'), Focus()).kind == "step"


@pytest.mark.parametrize("button,near,kind", [
    ("OK", "Are you sure you want to delete 3 files? This cannot be undone.", "delete"),
    ("Yes", "Permanently delete “report.docx”?", "delete"),
    ("ตกลง", "ต้องการลบลูกค้ารายนี้หรือไม่", "delete"),
    ("ยืนยัน", "ยอดชำระ 1,250 บาท", "pay"),
    ("Confirm", "Your card will be charged $20", "pay"),
    ("Continue", "You have unsaved changes", "discard"),
    ("Replace", "A file named “a.txt” already exists. Do you want to replace it?", "overwrite"),
    ("Replace All", "Find: colour  Replace with: color", None),
    ("ยอมรับ", "ข้อกำหนดและเงื่อนไขการใช้งาน", "account"),
    ("Accept all", "We use cookies. See our terms of use and privacy policy", None),
    ("ใช่", "ต้องการยกเลิกใบสั่งซื้อนี้หรือไม่", "cancel"),
    ("Yes", "“photo.png” already exists. Do you want to replace it?", "overwrite"),
    ("OK", "Settings saved", None),
    ("ตกลง", "บันทึกเรียบร้อย", None),
])
def test_plain_yes_depends_on_the_question(button, near, kind):
    got = Guard().before_click(click(button), Spot(text=button, near=near))
    assert (got.kind if got else None) == kind


def test_reply_sends_only_once_something_is_written():
    g = Guard()
    assert g.before_click(click("Reply"), Spot()) is None
    g.after_click(click("ช่องข้อความ"), Spot())
    g.after_type(typing("ขอบคุณครับ"))
    assert g.before_click(click("ตอบกลับ"), Spot()).kind == "send"


def test_yes_for_the_whole_request():
    g = Guard()
    g.allowed.add("delete")
    assert g.before_click(click("ลบ"), Spot()) is None
    assert g.before_click(click("ชำระเงิน"), Spot()).kind == "pay"
    g.new_request()
    assert g.before_click(click("ลบ"), Spot()).kind == "delete"


TERMS = "ข้าพเจ้าอ่านและยอมรับเงื่อนไขการสมัคร"


def test_a_box_to_tick_for_the_terms_is_named_when_the_form_is_sent():
    """Ticking it tells nobody anything yet. Two questions in a row for one form teach people to say yes without reading."""
    g, box = Guard(), Spot(name=TERMS, role="checkbox")
    tick = parse_line(f'!click 10 10 "{TERMS}"')
    assert g.before_click(tick, box) is None
    g.after_click(tick, box)
    assert g.before_click(click("ส่งใบสมัคร"), Spot()).kind == "send" and g.written() == ["☑ " + TERMS]
    g.after_click(tick, box)
    assert g.written() == []                                                    # ticked again: it is empty
    assert g.before_click(tick, Spot(name=TERMS)).kind == "account"             # nobody knows whether this is only a box
    for more in ("ยอมรับเงื่อนไขและชำระเงิน", "I agree and pay now", "Accept the terms & subscribe"):
        assert g.before_click(parse_line(f'!click 10 10 "{more}"'), Spot(role="checkbox"))


def test_the_guard_uses_the_words_of_the_accessibility_reader():
    from khubin.core import guard
    from khubin.driver.a11y_roles import USEFUL
    known = {word for word, _ in USEFUL.values()}
    assert guard.TOGGLES | guard.BUTTONS | {"password field", "terminal", "checkbox"} <= known


def typing(text):
    return parse_line('type "' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"')


def test_never_types_into_a_password_field():
    g = Guard()
    assert g.before_type(typing("hunter2"), Focus(app="Chrome", password=True)) == Refuse("password")
    g.after_click(click("รหัสผ่าน"), Spot())
    assert g.before_type(typing("hunter2"), Focus(app="Chrome")) == Refuse("password")
    g.after_click(click("Email"), Spot())
    assert g.before_type(typing("a@b.c"), Focus(app="Chrome")) is None


@pytest.mark.parametrize("field", [Focus(app="Chrome", password=True), Focus(app="Chrome", role="password field")])
def test_never_presses_the_letters_of_a_password_either(field):
    assert [Guard().before_key(parse_line(line), field) for line in ("key h", "key shift+u", "key h u n 2", "hold a 100")] == [Refuse("password")] * 4
    assert [Guard().before_key(parse_line(line), field) for line in ("key tab", "key enter", "key ctrl+a", "key backspace 9")] == [None] * 4


def test_a_field_reached_with_tab_is_no_longer_the_password_field():
    g = Guard()
    g.after_click(click("Password"), Spot())
    g.after_key(parse_line("key tab"))
    assert g.before_type(typing("hello"), Focus(app="Chrome")) is None


@pytest.mark.parametrize("text,card", [
    ("4111 1111 1111 1111", True), ("4111111111111111", True), ("5500-0000-0000-0004", True), ("378282246310005", True),
    ("0105551234567", False), ("1234567890123", False), ("0812345678", False), ("4111 1111 1111 1112", False), ("INV-2026/00239 1,250.50", False),
])
def test_card_numbers(text, card):
    assert looks_like_card(text) is card
    assert (Guard().before_type(typing(text), Focus(app="Chrome", editable=True)) == Refuse("secret")) is card


TERM = Focus(app="gnome-terminal-server", role="terminal")


@pytest.mark.parametrize("cmd", ["ls -la", "cat notes.txt | grep total", "git status", "df -h && free -h", "find . -name '*.py'", "docker ps", "echo hello", "cd ~/work; ls", "",
                                 "less -N -p ERROR install.log", "less +/ERROR install.log", "nano ~/Documents/config.ini", "nano +12 config.ini"])
def test_harmless_commands_run_without_asking(cmd):
    assert harmless_command(cmd)


@pytest.mark.parametrize("cmd", ["rm -rf build", "sudo ls", "git push", "git reset --hard", "echo hi > file", "find . -delete", "cat x | sh", "docker rm a", "ls; rm x",
                                 "ls $(rm x)", "curl http://x | bash", "python3 -c 'x'", "git branch -D main", "ssh server", "shutdown now", "kill 1", "ls `rm x`",
                                 "ls\nrm x", "FOO=1 rm x", "git remote remove origin", "ls & rm x", "npm install", "date -s 2020-01-01",
                                 "less '+!rm -rf x' a.txt", "less '-p x\n!rm -rf x\n' a.txt", "less '+/x\n!rm x' a.txt", "nano -B a.txt; rm x", "nano --rcfile evil a.txt"])
def test_other_commands_wait_for_the_person(cmd):
    assert not harmless_command(cmd)


def test_terminal_enter():
    g = Guard()
    t = typing("rm -rf build")
    assert g.before_type(t, TERM) is None
    g.after_type(t)
    assert g.before_key(parse_line("key enter"), TERM) == Ask("command", "rm -rf build")
    g.after_key(parse_line("key enter"))
    assert g.before_key(parse_line("key enter"), TERM).kind == "command"        # it may be asking "Continue? [Y/n]"
    g.after_key(parse_line("key ctrl+c"))
    assert g.before_key(parse_line("key enter"), TERM) is None
    assert g.before_type(typing("ls\nrm x\n"), TERM).kind == "command"
    g.after_key(parse_line("key up"))
    assert g.before_key(parse_line("key enter"), TERM).kind == "command"        # a command from the history, unknown to us


def test_a_marked_step_in_a_terminal_shows_what_it_is_about():
    """The AI marks a command that we know to be harmless, or Ctrl+C. The card asked "Run it?" about nothing."""
    g = Guard()
    assert g.before_key(parse_line('!key ctrl+c "stop the server"'), TERM) == Ask("command", "ctrl+c")
    g.after_type(typing("ls -la"))
    assert g.before_key(parse_line('!key enter "list the files"'), TERM) == Ask("command", "ls -la")


# ---------------------------------------------------------------- what runs in the terminal


def running(programs):
    return Focus(app="gnome-terminal-server", role="terminal", runs=programs)


def press(g, *combos, runs):
    """What the guard says to each of these keys, which are then really pressed."""
    out = []
    for combo in combos:
        a = parse_line("key " + combo)
        out.append(g.before_key(a, running(runs)))
        g.after_key(a)
    return out


def test_enter_in_an_editor_begins_a_new_line():
    """Real: "เพิ่มบรรทัด baud_rate = 19200 แล้วเซฟด้วย" in nano took four cards, and one of them said that the command 19200 is going to run."""
    g = Guard()
    line = typing("\nbaud_rate = 19200\n")
    assert g.before_type(line, running("nano")) is None
    g.after_type(line)
    assert press(g, "enter", "ctrl+o", "enter", "ctrl+x", runs="nano") == [None] * 4
    assert g.before_type(typing("y"), running("nano")) is None                  # "Save modified buffer?"
    assert g.before_type(typing("rm -rf build\n"), running("")) == Ask("command", "rm -rf build")          # the shell has the keyboard again
    assert g.before_type(typing("ls -la\n"), running("")) is None               # and nothing that stood in the editor counts there


def test_an_editor_that_is_told_to_end_may_have_ended():
    """The two steps stand in one answer, and nobody has looked at the screen in between."""
    g = Guard()
    press(g, "ctrl+x", runs="nano")
    assert g.before_type(typing("rm -rf build\n"), running("nano")) == Ask("command", "rm -rf build")
    assert g.before_type(typing("n\n"), running("nano")) is None                # "Save modified buffer?", or a command that does not exist
    g.looked()
    assert g.before_type(typing("a new line\n"), running("nano")) is None       # it is still there


@pytest.mark.parametrize("keys", [["ctrl+t"], ["ctrl+r", "ctrl+x"]])
def test_an_editor_can_run_commands_too(keys):
    g = Guard()
    press(g, *keys, runs="nano")
    assert g.before_type(typing("rm -rf build\n"), running("nano")).kind == "command"
    press(g, "ctrl+c", runs="nano")
    g.looked()
    assert g.before_type(typing("rm -rf build\n"), running("nano")) is None     # only a line in the text


def test_an_editor_may_write_over_another_file():
    g = Guard()
    g.before_type(typing("port=503"), running("nano"))
    g.after_type(typing("port=503"))
    assert press(g, "ctrl+o", "enter", "ctrl+o", runs="nano") == [None] * 3      # under the name that it has
    assert g.before_type(typing("backup.ini\n"), running("nano")) == Ask("overwrite", "backup.ini")


def test_a_pager_shows_and_looks_for_something():
    g = Guard()
    for step in ("/ERROR\n", "n", " ", "G", "50\n", "\n"):
        assert g.before_type(typing(step), running("git less")) is None, step
        g.after_type(typing(step))
    for step in ("!rm -rf build\n", "|a rm -rf build\n", "s notes.txt\n", ":e ~/.ssh/config\n"):
        assert g.before_type(typing(step), running("less")).kind == "command", step
    press(g, "q", runs="less")
    assert g.before_type(typing("rm -rf build\n"), running("less")).kind == "command"       # it has ended by now


def test_a_program_that_asks_gets_an_answer_and_not_a_command():
    """Real: a script that asks for a name and a port took four cards, each about "this command", for instance 502."""
    g = Guard()
    assert g.before_type(typing("PLC-07\n"), running("setup.sh")) == Ask("answer", "PLC-07", "setup.sh")
    g.after_type(typing("PLC-07\n"))
    assert g.before_key(parse_line("key enter"), running("setup.sh")) == Ask("answer", "↵", "setup.sh")
    g.agree(Ask("answer", "↵", "setup.sh"), all_=True)
    assert g.before_type(typing("y\n"), running("setup.sh")) is None            # "yes to all" in this request
    assert g.before_type(typing("rm -rf build\n"), running("")).kind == "command"           # which is no yes to a command
    g.new_request()
    assert g.before_type(typing("y\n"), running("setup.sh")).kind == "answer"


@pytest.mark.parametrize("programs", ["ssh", "python3", "bash", "ksh", "sudo", "sudo apt", "docker", "vim", "tmux: client tmux", None])
def test_where_a_line_may_be_a_command_it_counts_as_one(programs):
    """None: there are several terminals, and nobody can tell which of them is in front."""
    assert Guard().before_type(typing("rm -rf build\n"), running(programs)) == Ask("command", "rm -rf build")


def test_what_the_person_typed_while_something_ran_is_not_known():
    g = Guard()
    assert g.before_type(typing("ls\n"), running("")) is None
    g.after_type(typing("ls\n"))
    g.before_key(parse_line("key space"), running("less"))
    g.person_typed()
    assert g.before_key(parse_line("key enter"), running("")).kind == "command"


# ---------------------------------------------------------------- deletions that come back


@pytest.mark.parametrize("step,where,kind", [
    ('key delete "ลบข้อความ"', Focus(app="org.gnome.TextEditor", editable=True), None),
    ('key ctrl+minus "Delete the row"', Focus(app="libreoffice-calc", title="ราคา.xlsx"), None),       # real: "This may not come back", for a row in a sheet
    ('key delete "ลบไฟล์"', Focus(app="org.gnome.Nautilus"), None),                 # to the trash
    ('key ctrl+a "Delete"', Focus(app="Google-chrome", editable=True), None),       # in a field
    ('key delete "Delete the message"', Focus(app="Google-chrome", title="Gmail"), "delete"),
    ('key shift+delete "ลบไฟล์"', Focus(app="org.gnome.Nautilus"), "delete"),
    ('key enter "ลบถาวร"', Focus(app="org.gnome.Nautilus"), "delete"),              # the answer to a question
    ('key space "Delete"', Focus(app="libreoffice-calc"), "delete"),
    ('!key delete "ลบไฟล์"', Focus(app="org.gnome.Nautilus"), "step"),              # the AI itself wants a yes
])
def test_a_key_that_takes_away_what_comes_back_is_no_question(step, where, kind):
    got = Guard().before_key(parse_line(step), where)
    assert (got and got.kind) == kind


@pytest.mark.parametrize("label,app,kind", [
    ("Delete Rows", "libreoffice-calc", None), ("ลบแถว", "libreoffice-calc", None), ("Delete Slide", "libreoffice-impress", None),
    ("Remove Column", "libreoffice-writer", None), ("ลบข้อความ", "org.gnome.TextEditor", None),
    ("Delete Rows", "Google-chrome", "delete"), ("ลบแถว", "Google-chrome", "delete"),                     # a page has no Ctrl+Z
    ("Delete", "libreoffice-calc", "delete"), ("Delete Template", "libreoffice-writer", "delete"), ("Delete File", "libreoffice-calc", "delete"),
])
def test_what_an_office_program_deletes_from_a_document_comes_back(label, app, kind):
    got = Guard().before_click(click(label), Spot(name=label, role="menu item", app=app))
    assert (got and got.kind) == kind


def test_enter_in_a_chat_sends():
    g = Guard()
    chat = Focus(app="Google-chrome", title="Slack | general", editable=True)
    assert g.before_key(parse_line("key enter"), chat) is None                  # nothing typed yet
    g.after_type(typing("ถึงแล้วครับ"))
    assert g.before_key(parse_line("key enter"), chat) == Ask("send", "ถึงแล้วครับ")
    assert g.before_key(parse_line("key enter"), Focus(app="Google-chrome", title="Google Search", editable=True)) is None
    g.after_click(click("Search messages"), Spot())
    g.after_type(typing("invoice"))
    assert g.before_key(parse_line("key enter"), chat) is None


def test_a_new_line_in_a_chat_sends_too():
    assert Guard().before_type(typing("ถึงแล้ว\nรออยู่หน้าร้าน"), Focus(app="Google-chrome", title="LINE")).kind == "send"
    assert Guard().before_type(typing("a\nb"), Focus(app="gnome-text-editor", title="notes.txt")) is None


def test_a_comment_that_ends_with_enter_waits_for_a_yes_as_with_the_enter_key():
    box = Focus(app="Google-chrome", title="Somchai Tools | Facebook", name="Write a comment…", editable=True)
    assert Guard().before_type(typing("Congratulations!\n"), box) == Ask("send", "Congratulations!")
    assert Guard().before_type(typing("first\nsecond"), box) is None               # a line break in the middle: many boxes only grow then
    assert Guard().before_type(typing("Thanks!\n"), Focus(app="Google-chrome", title="Re: offer - Gmail", name="Reply", editable=True)) is None


def test_named_key_and_dangerous_keys():
    g = Guard()
    assert g.before_key(parse_line('key enter "send the message"'), Focus()).kind == "send"
    assert g.before_key(parse_line('key "enter" "send the message"'), Focus(app="Chrome", title="Support desk")).kind == "send"
    assert g.before_key(parse_line("key shift+delete"), Focus(app="org.gnome.Nautilus")).kind == "delete"
    assert g.before_key(parse_line("key shift+delete"), Focus(app="x", editable=True)) is None
    assert g.before_key(parse_line("key ctrl+s"), Focus()) is None
    assert g.before_key(parse_line("key ctrl+enter"), Focus(app="Chrome", title="Gmail")).kind == "send"


@pytest.mark.parametrize("url,ok", [("https://example.com/a?b=1", True), ("http://127.0.0.1:8080/", True), ("example.com", True), ("www.google.co.th/search?q=a", True),
                                    ("localhost:3000", True), ("192.168.1.1", True), ("คน.ไทย", True), ("www.ร้านกาแฟ.ไทย/เมนู", True), ("ร้านกาแฟ", False), ("192.168.1.1:8080/admin", True), ("mailto:a@b.co", True), ("javascript:alert(1)", False), ("file:///etc/passwd", False),
                                    ("data:text/html,x", False), ("--new-window", False), ("https://a b", False), ("", False)])
def test_addresses(url, ok):
    assert (Guard().before_url(url) is None) is ok


@pytest.mark.parametrize("label,spot,kind", [
    ("ประกาศ.txt", Spot(role="field", unread=True), None),                          # the text of that file, in an editor
    ("ส่งเมล.docx", Spot("ส่งเมล.docx", "ส่งเมล.docx", role="list item"), None),    # in Files
    ("ชำระเงิน.pdf", Spot("ชำระเงิน.pdf", role="tab"), None),
    ("ลบรายงาน.pdf", Spot(text="ลบรายงาน.pdf"), "delete"),                           # nobody knows what kind of thing that is
    ("Delete report.pdf", Spot("Delete report.pdf", role="list item"), "delete"),    # a menu that is made of a list
    ("Delete", Spot("Delete", role="button"), "delete"),
    ("ส่งข้อความถึงทีม", Spot("Message the team", role="field"), None),
    ("Pay now", Spot("Name on card", role="field"), None),
    ("Pay now", Spot("Name", "Pay now", role="field"), "pay"),                       # a field that lies unseen over a button
    ("Pay now", Spot("Name", role="field", unread=True), "pay"),
])
def test_a_click_that_only_picks_a_file_or_a_field_is_no_question(label, spot, kind):
    got = Guard().before_click(parse_line(f'click 5 5 "{label}"'), spot)
    assert (got and got.kind) == kind


@pytest.mark.parametrize("spot,on_the_card", [
    (Spot(text="ศ)"), "Delete forever"), (Spot(text="k"), "Delete forever"), (Spot(), "Delete forever"),         # an icon, in which a reader sees a letter
    (Spot(text="Delete all"), "Delete all"), (Spot("Remove", "R"), "Remove"),                                        # what is really there
])
def test_the_card_shows_what_stands_there_and_no_noise(spot, on_the_card):
    assert Guard().before_click(parse_line('!click 5 5 "Delete forever"'), spot).name == on_the_card


@pytest.mark.parametrize("text,kind", [("ชำระเงิน", "pay"), ("Delete all", "delete"), ("sudo apt install foo", None), ("Please send me the report", None)])
def test_a_triple_click_selects_a_line_but_presses_a_button(text, kind):
    got = Guard().before_click(parse_line('triple 5 5 "this line"'), Spot(text=text))
    assert (got and got.kind) == kind
