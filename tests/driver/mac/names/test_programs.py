"""What is installed, what it is called, whose window it is and what runs in a terminal. The kernel's answers are made as real Macs gave them."""
import plistlib
import struct

import pytest

from khubin.driver.apps_names import Book
from khubin.driver.system import Window
from khubin.driver.terminals import in_front

from . import world


@pytest.fixture
def installed(mac, bundle, monkeypatch, tmp_path):
    monkeypatch.setattr(mac.apps_files, "FOLDERS", (str(tmp_path),))
    monkeypatch.setattr(mac.apps_files, "ALONE", ())
    monkeypatch.setattr(mac.apps_files, "_seen", None)
    return mac.apps_files


def table(**names):
    return {"InfoPlist.loctable": plistlib.dumps({"LocProvenance": {"th": 1}, **{lang: {"CFBundleName": n} for lang, n in names.items()}}, fmt=plistlib.FMT_BINARY)}


# ------------------------------------------------------------------ names


def test_names(installed, bundle, tmp_path):
    bundle("Calculator", "com.apple.calculator", tables=table(th="เครื่องคิดเลข"))
    old = '/* names */\n"CFBundleDisplayName" = "โน้ต \\"สั้น\\""; // end\nCFBundleName = Notes;\n'.encode("utf-16")
    bundle("Notes", "com.apple.Notes", "Utilities", {"th.lproj/InfoPlist.strings": old})
    bundle("Kalender", "de.kalender", tables={"German.lproj/InfoPlist.strings": b'"CFBundleName" = "Der \\U00fcbliche // Kalender";'})
    bundle("WhatsApp", "x.whatsapp", CFBundleDisplayName="‎WhatsApp")
    bundle("Agent", "x.agent", LSUIElement="1")
    bundle("Finder", "com.apple.finder", CFBundlePackageType="FNDR")
    bundle("NotAnApp", "x.y", CFBundlePackageType="BNDL")
    bundle("Broken", "x.broken")
    (tmp_path / "Broken.app/Contents/Info.plist").write_text("nonsense")
    world.languages[:] = ["en-TH", "de"]
    found = installed.programs()
    assert set(found) == {"com.apple.calculator", "com.apple.Notes", "de.kalender", "x.agent", "com.apple.finder", "x.whatsapp"}
    assert found["com.apple.calculator"].names == ("Calculator", "เครื่องคิดเลข"), "in the language of the person first, also when that needs no translation"
    assert found["com.apple.Notes"].names == ("Notes", 'โน้ต "สั้น"') and found["x.whatsapp"].names == ("WhatsApp",)
    assert "Der übliche // Kalender" in found["de.kalender"].names
    assert found["x.agent"].hidden and not found["com.apple.finder"].hidden
    assert installed.programs() is found, "read again only when something has changed"
    bundle("One more", "x.more")
    assert "x.more" in installed.programs()


def test_the_language_of_the_person_comes_first(installed, bundle):
    bundle("Calculator", "com.apple.calculator", tables=table(th="เครื่องคิดเลข"))
    world.languages[:] = ["th-TH", "en"]
    assert installed.programs()["com.apple.calculator"].name == "เครื่องคิดเลข"


def test_what_people_say(installed, bundle):
    web = {"CFBundleURLTypes": [{"CFBundleURLSchemes": ["http", "https"]}], "CFBundleDocumentTypes": [{"LSItemContentTypes": ["public.html"]}]}
    for name, id_, thai in (("Safari", "com.apple.Safari", ""), ("Google Chrome", "com.google.Chrome", ""), ("Finder", "com.apple.finder", ""),
                            ("Terminal", "com.apple.Terminal", "เทอร์มินัล"), ("Calculator", "com.apple.calculator", "เครื่องคิดเลข"),
                            ("System Settings", "com.apple.systempreferences", "การตั้งค่าระบบ"), ("Activity Monitor", "com.apple.ActivityMonitor", "ตัวตรวจสอบกิจกรรม"),
                            ("Preview", "com.apple.Preview", "แสดงตัวอย่าง"), ("TextEdit", "com.apple.TextEdit", ""), ("LINE", "jp.naver.line.mac", ""),
                            ("Photo Booth", "com.apple.PhotoBooth", ""), ("Numbers", "com.apple.Numbers", ""), ("Pages", "com.apple.iWork.Pages", ""),
                            ("Console", "com.apple.Console", "จอคอนโซล"), ("Disk Utility", "com.apple.DiskUtility", "ยูทิลิตี้ดิสก์")):
        bundle(name, id_, tables=table(th=thai) if thai else None)
    bundle("Some Browser", "x.browser", **web)
    bundle("iTerm", "com.googlecode.iterm2", **web)             # it can show a page in a tab
    book = Book(installed.programs())
    said = {"โครม": "com.google.Chrome", "ซาฟารี": "com.apple.Safari", "finder": "com.apple.finder", "ไฟล์": "com.apple.finder", "ไฟน์เดอร์": "com.apple.finder",
            "เครื่องคิดเลข": "com.apple.calculator", "terminal": "com.apple.Terminal", "ตั้งค่า": "com.apple.systempreferences", "task manager": "com.apple.ActivityMonitor",
            "excel": "com.apple.Numbers", "word": "com.apple.iWork.Pages", "pdf viewer": "com.apple.Preview", "notepad": "com.apple.TextEdit", "ไลน์": "jp.naver.line.mac",
            "กล้อง": "com.apple.PhotoBooth", "แสดงตัวอย่าง": "com.apple.Preview", "console": "com.apple.Console", "disk utility": "com.apple.DiskUtility",
            "com.apple.Safari": "com.apple.Safari"}
    assert {words: [p.id for p in book.sure(words)[0]][:1] for words in said} == {words: [id_] for words, id_ in said.items()}
    fitting, new, opens = book.sure("new browser")
    assert ({p.id for p in fitting}, new, opens) == ({"com.apple.Safari", "com.google.Chrome", "x.browser"}, True, "https")


# ------------------------------------------------------------------ windows and starting


def test_whose_window(mac, installed, bundle):
    world.paths[7] = bundle("Safari", "com.apple.Safari")
    world.paths[8] = bundle("Google Chrome", "com.google.Chrome").replace("/MacOS/", "/Frameworks/Helper.app/Contents/MacOS/")
    bundle("Terminal", "com.apple.Terminal")
    all_, window = installed.programs(), lambda pid, *names, app="": Window(1, "", app, pid, (0, 0, 9, 9), names)
    assert mac.programs.owners(window(7), all_) == {"com.apple.Safari"}, "by its process, when the window does not say"
    assert mac.programs.owners(window(8), all_) == {"com.google.Chrome"}, "the outermost program counts"
    assert mac.programs.owners(window(99), all_) == set() and mac.programs.owners(window(99, "com.apple.Terminal"), all_) == {"com.apple.Terminal"}
    assert mac.programs.is_browser(window(7)) and not mac.programs.is_browser(window(99, "com.apple.Terminal"))
    assert mac.programs.is_terminal(window(99, "com.apple.Terminal")) and mac.programs.is_terminal(window(99, app="iTerm"))
    assert not mac.programs.is_terminal(window(99, app="Console"))


def test_what_open_is_told(mac, installed, bundle, tmp_path):
    for name, id_ in (("Google Chrome", "com.google.Chrome"), ("Safari", "com.apple.Safari")):
        bundle(name, id_)
    chrome, safari = (installed.programs()[id_] for id_ in ("com.google.Chrome", "com.apple.Safari"))
    assert mac.programs.order(chrome, ("https://a.th/",)) == ["-a", str(tmp_path / "Google Chrome.app"), "https://a.th/"]
    assert mac.programs.order(chrome, new=True) == ["-n", "-a", str(tmp_path / "Google Chrome.app"), "--args", "--new-window"]
    assert mac.programs.order(safari, new=True) == ["-a", str(tmp_path / "Safari.app")]
    with pytest.raises(OSError):
        mac.programs.start(safari._replace(exec=f"{tmp_path}/Gone.app"))
    kept = ("HOME", "LANG", "PATH", "PYTHONPATH", "VIRTUAL_ENV", "DYLD_LIBRARY_PATH", "__CFBundleIdentifier", "KHUBIN_HOME")
    assert [k for k in kept if not mac.programs.PRIVATE.match(k)] == ["HOME", "LANG", "PATH"]


# ------------------------------------------------------------------ terminals

ONE, TWO = 0x10000000, 0x10000001


def kinfo(mac, pid, parent, group, tty, front, name, leads=False):
    t, raw = mac.terminals, bytearray(mac.terminals.SIZE)
    for at, value in ((t.AT_PID, pid), (t.AT_PARENT, parent), (t.AT_GROUP, group), (t.AT_TTY, tty), (t.AT_FRONT, front), (t.AT_FLAGS, 2 if leads else 0)):
        struct.pack_into("<i", raw, at, value)
    raw[t.AT_NAME:t.AT_NAME + len(name)] = name.encode()
    return bytes(raw)


def runs(mac, program, front, *more):
    """What is in front in the terminal of process 100, whose shell is process 102."""
    lines = [(100, 1, 100, -1, 0, program), (99, 1, 99, 0xC000000, 99, "remoted", True), *more]
    found = mac.terminals.parsed(b"".join(kinfo(mac, *x[:4], front if x[3] == ONE else x[4], *x[5:]) for x in lines))
    names = {k.pid: k.name.lstrip("-") for k in found}
    return in_front(100, mac.terminals.arranged(found, 100, program), names.get)


# Terminal puts `login` before each shell; it leads the terminal and belongs to root.
SHELL = ((101, 100, 101, ONE, 0, "login", True), (102, 101, 102, ONE, 0, "-zsh"))


def test_what_is_in_front_in_terminal(mac):
    assert runs(mac, "Terminal", 102, *SHELL) == ""
    assert runs(mac, "Terminal", 300, *SHELL, (300, 102, 300, ONE, 0, "vim")) == "vim"
    assert runs(mac, "Terminal", 300, *SHELL, (300, 102, 300, ONE, 0, "cat"), (301, 102, 300, ONE, 0, "less")) == "cat less"
    assert runs(mac, "Terminal", 300, *SHELL, (300, 102, 300, ONE, 0, "zsh")) == "zsh", "a shell in a shell is no prompt: a script may wait for an answer"
    assert runs(mac, "Terminal", 102, *SHELL, (111, 100, 111, TWO, 112, "login", True), (112, 111, 112, TWO, 112, "-bash")) is None, "two tabs"
    assert runs(mac, "Terminal", 0) is None


def test_iterm_hands_its_shells_to_a_server(mac):
    shell = (500, 1, 500, -1, 0, "iTermServer-3.6."), (102, 500, 102, ONE, 0, "-zsh", True)
    assert runs(mac, "iTerm2", 102, *shell) == ""
    assert runs(mac, "iTerm2", 300, *shell, (300, 102, 300, ONE, 0, "nano")) == "nano"


def test_the_words_of_a_process(mac):
    raw = struct.pack("<i", 3) + b"/bin/bash\0\0\0\0\0bash\0deploy.sh\0--now\0SECRET=1\0"
    assert mac.terminals.arguments(raw) == ["bash", "deploy.sh", "--now"], "and nothing of what follows: that is the environment"
    assert mac.terminals.arguments(b"") == [] and mac.terminals.started_as(b"") == "" and mac.terminals.started_as(raw) == "/bin/bash"
