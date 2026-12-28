"""Which program is meant by what people say: with a made-up set of programs, so that it does not matter what is installed."""
import os
import sys

import pytest

from khubin.driver.apps import Apps, NoApp
from khubin.driver.apps_names import plain, readings, slips

from .pretend import Desk
from .pretend_system import Program

# id: (extra lines of the desktop file)
MENU = {
    "google-chrome": ("Google Chrome", "GenericName=Web Browser\nGenericName[th]=เว็บเบราว์เซอร์\nCategories=Network;WebBrowser;\nStartupWMClass=google-chrome\n"
                      "Actions=new-window;\n", "/bin/true %U", "[Desktop Action new-window]\nName=New\nExec=/bin/true --new"),
    "firefox_firefox": ("Firefox", "GenericName=Web Browser\nCategories=Network;WebBrowser;\nKeywords=Internet;WWW;Browser;Web;Explorer;\n", "/bin/true %u", ""),
    "org.gnome.Nautilus": ("Files", "Categories=GNOME;GTK;Utility;Core;FileManager;\nKeywords=folder;manager;explore;\n", "/bin/true %U", ""),
    "org.gnome.Calculator": ("Calculator", "Categories=GNOME;GTK;Utility;Calculator;\n", "/bin/echo", ""),
    "org.gnome.TextEditor": ("Text Editor", "GenericName=Text Editor\nCategories=GNOME;Utility;TextEditor;\nKeywords=write;notepad;\n", "/bin/true %U", ""),
    "org.gnome.Terminal": ("Terminal", "Categories=System;TerminalEmulator;\nKeywords=shell;prompt;command;commandline;cmd;\n", "/bin/true", ""),
    "org.gnome.Settings": ("Settings", "Categories=GNOME;Settings;\n", "/bin/true", ""),
    "libreoffice-calc": ("LibreOffice Calc", "GenericName=Spreadsheet\nCategories=Office;Spreadsheet;\nStartupWMClass=libreoffice-calc\nKeywords=Accounting;Chart;\n", "/bin/true --calc %U", ""),
    "libreoffice_calc": ("LibreOffice 26.8 Calc", "Categories=Office;Spreadsheet;\nStartupWMClass=libreoffice-calc\n", "/bin/true %U", ""),
    "libreoffice-writer": ("LibreOffice Writer", "Categories=Office;WordProcessor;\nStartupWMClass=libreoffice-writer\n", "/bin/true --writer %U", ""),
    "libreoffice-impress": ("LibreOffice Impress", "GenericName=Presentation\nCategories=Office;Presentation;\n", "/bin/true %U", ""),
    "libreoffice-math": ("LibreOffice Math", "Categories=Office;Math;\n", "/bin/true %U", ""),
    "libreoffice-startcenter": ("LibreOffice", "GenericName=Office\nGenericName[th]=ที่ทำงาน\nCategories=Office;\n", "/bin/true %U", ""),
    "org.gnome.Totem": ("Videos", "Categories=AudioVideo;Player;Video;\nKeywords=Video;Movie;Film;\n", "/bin/true %U", ""),
    "org.gnome.eog": ("Image Viewer", "Categories=Graphics;Viewer;\n", "/bin/true %U", ""),
    "org.gnome.Evince": ("Document Viewer", "Categories=GNOME;GTK;Office;Viewer;\n", "/usr/bin/env evince %U", ""),
    "org.gnome.Snapshot": ("Camera", "Name[th]=กล้อง\nCategories=Video;Recorder;\n", "/bin/true", ""),
    "org.gnome.Calendar": ("Calendar", "Categories=Office;Calendar;\n", "/bin/true %U", ""),
    "org.gnome.DejaDup": ("Backups", "Categories=Utility;Archiving;\n", "/bin/true", ""),
    "yelp": ("Help", "Categories=Core;Documentation;\n", "/bin/true %u", ""),
    "software-properties-gtk": ("Software & Updates", "Categories=Settings;\n", "/bin/true", ""),
    "org.gnome.FileRoller": ("File Roller", "Categories=Utility;Archiving;\n", "/bin/true %U", ""),
    "thunderbird_thunderbird": ("Thunderbird Mail", "GenericName=Mail Client\nCategories=Network;Email;\n", "/bin/true %u", ""),
    "thunderbird": ("Thunderbird Mail", "NoDisplay=true\nCategories=Network;Email;\n", "/bin/true %u", ""),
    "report-viewer": ("Report Viewer", "Categories=Office;Viewer;\n", "/bin/true %f", ""),
    "iron-warden-demo": ("Iron Warden Demo", "Categories=Game;\n", "/bin/true", ""),
    "org.telegram.desktop": ("Telegram Desktop", "Categories=Network;\n", "/bin/true", ""),
    "code": ("Visual Studio Code", "Categories=Development;IDE;\n", "/bin/true %F", ""),
    "anydesk": ("AnyDesk", "Categories=Network;\n", "/bin/true %u", ""),
    "info": ("TeXInfo", "Categories=Utility;Documentation;ConsoleOnly;\nTerminal=true\n", "/bin/true", ""),
    "khubin": ("Khubin", "Categories=Utility;Accessibility;\nKeywords=voice;ai;ผู้ช่วย;\n", "/bin/true", ""),
}


def program(id_, name, more, run, _after):
    """The same without desktop files, as any system may tell it."""
    e = dict(line.split("=", 1) for line in more.splitlines())
    listed = lambda key: tuple(w for w in e.get(key, "").split(";") if w)
    word = next(w for w in run.split() if not w.endswith("/env"))
    return Program(id_, name, (name, *(e[k] for k in ("Name[th]",) if k in e)), tuple(e[k] for k in ("GenericName", "GenericName[th]") if k in e), listed("Keywords"),
                   frozenset(listed("Categories")), (e.get("StartupWMClass", ""), os.path.basename(word)), run, "NoDisplay" in e, "Terminal" in e)


@pytest.fixture(scope="module", params=["pretend", "desktop files"])
def apps(request, tmp_path_factory):
    if request.param == "pretend":
        desk = Desk()
        desk.programs = {id_: program(id_, *entry) for id_, entry in MENU.items()}
        yield Apps(desk.system)
        return
    if sys.platform != "linux":
        pytest.skip("there are none on this system")
    from khubin.driver.linux import programs, system
    d = tmp_path_factory.mktemp("share")
    (d / "applications").mkdir()
    for id_, (name, more, run, after) in MENU.items():
        (d / "applications" / f"{id_}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec={run}\n{more}{after}\n", "utf-8")
    with pytest.MonkeyPatch.context() as m:
        m.setattr(programs, "default_for", lambda what: "")         # GLib would remember these folders for the tests that follow
        (d / "bin").mkdir()
        (d / "bin/evince").touch(0o755)                             # it is called by its name alone, see MENU, and not every computer has one
        for k, v in dict(XDG_DATA_HOME=str(d / "nothing"), XDG_DATA_DIRS=str(d), HOME=str(d), PATH=f"{d}/bin:{os.environ['PATH']}").items():     # HOME: no snaps, no flatpaks
            m.setenv(k, v)
        yield Apps(system)


def best(apps, query):
    its, new, _ = apps.names().sure(query)
    return (its[0].id if its else None), new


@pytest.mark.parametrize("query,id_", [
    ("chrome", "google-chrome"), ("Chrome", "google-chrome"), ("Google Chrome", "google-chrome"), ("โครม", "google-chrome"), ("กูเกิลโครม", "google-chrome"),
    ("กูเกิ้ล โครม", "google-chrome"), ("chrome browser", "google-chrome"), ("เบราว์เซอร์โครม", "google-chrome"), ("the chrome app", "google-chrome"),
    ("โปรแกรม Chrome", "google-chrome"), ("แอปโครม", "google-chrome"), ("โครมขึ้นมา", "google-chrome"), ("google-chrome", "google-chrome"),
    ("google-chrome.desktop", "google-chrome"), ("firefox", "firefox_firefox"), ("fire fox", "firefox_firefox"), ("ไฟร์ฟอกซ์", "firefox_firefox"), ("ไฟร์ฟ็อกซ์", "firefox_firefox"),
    ("files", "org.gnome.Nautilus"), ("ไฟล์", "org.gnome.Nautilus"), ("file manager", "org.gnome.Nautilus"), ("Nautilus", "org.gnome.Nautilus"), ("ตัวจัดการไฟล์", "org.gnome.Nautilus"),
    ("เครื่องคิดเลข", "org.gnome.Calculator"), ("เครื่องคำนวณ", "org.gnome.Calculator"), ("calculator", "org.gnome.Calculator"), ("org.gnome.Calculator", "org.gnome.Calculator"),
    ("text editor", "org.gnome.TextEditor"), ("notepad", "org.gnome.TextEditor"), ("โน้ตแพด", "org.gnome.TextEditor"), ("โน๊ตแพ็ด", "org.gnome.TextEditor"),
    ("terminal", "org.gnome.Terminal"), ("เทอร์มินัล", "org.gnome.Terminal"), ("เทอมินอล", "org.gnome.Terminal"), ("command line", "org.gnome.Terminal"), ("cmd", "org.gnome.Terminal"),
    ("การตั้งค่า", "org.gnome.Settings"), ("ตั้งค่า", "org.gnome.Settings"), ("settings", "org.gnome.Settings"), ("control panel", "org.gnome.Settings"),
    ("excel", "libreoffice-calc"), ("Microsoft Excel", "libreoffice-calc"), ("เอ็กเซล", "libreoffice-calc"), ("สเปรดชีต", "libreoffice-calc"), ("ตารางคำนวณ", "libreoffice-calc"),
    ("LibreOffice Calc", "libreoffice-calc"), ("libreoffice --calc", "libreoffice-calc"), ("word", "libreoffice-writer"), ("เวิร์ด", "libreoffice-writer"), ("ms word", "libreoffice-writer"),
    ("powerpoint", "libreoffice-impress"), ("พาวเวอร์พอยท์", "libreoffice-impress"), ("libre office", "libreoffice-startcenter"), ("libreoffice math", "libreoffice-math"),
    ("evince", "org.gnome.Evince"), ("Evince", "org.gnome.Evince"),                              # so the driver calls its window, and the AI reads that
    ("camera", "org.gnome.Snapshot"), ("กล้อง", "org.gnome.Snapshot"), ("ปฏิทิน", "org.gnome.Calendar"), ("thunderbird", "thunderbird_thunderbird"),
    ("mail app", "thunderbird_thunderbird"), ("โปรแกรมเมล", "thunderbird_thunderbird"), ("video player", "org.gnome.Totem"), ("videos app", "org.gnome.Totem"), ("โปรแกรมดูรูป", "org.gnome.eog"),
    ("telegram", "org.telegram.desktop"), ("vs code", "code"), ("any desk", "anydesk"), ("เอนี่เดสก์", "anydesk"), ("แอนนี่เดส", "anydesk"), ("report viewer", "report-viewer"), ("iron warden demo", "iron-warden-demo"),
])
def test_what_people_say(apps, query, id_):
    assert best(apps, query) == (id_, False)


@pytest.mark.parametrize("query,id_", [
    ("chorme", "google-chrome"), ("crome", "google-chrome"), ("googel chrome", "google-chrome"), ("firefx", "firefox_firefox"), ("caculator", "org.gnome.Calculator"),
    ("calculater", "org.gnome.Calculator"), ("เครื่องคิดเลก", "org.gnome.Calculator"), ("termnial", "org.gnome.Terminal"), ("calender", "org.gnome.Calendar"),
    ("libreofice calc", "libreoffice-calc"), ("สเปรดชีด", "libreoffice-calc"), ("พาวเวอร์พอย", "libreoffice-impress"),
])
def test_one_slip_is_forgiven(apps, query, id_):
    assert best(apps, query)[0] == id_


@pytest.mark.parametrize("query", [
    # said about something on the screen, or a site, not a program
    "รายงาน", "report", "reports", "the report", "the file", "file", "a file", "youtube", "ยูทูบ", "เว็บ", "web", "google", "กูเกิล", "gmail", "facebook", "line", "ไลน์", "video", "videos",
    "วิดีโอ", "mail", "เมล", "อีเมล", "the mail", "music", "เพลง", "รูป", "help", "info", "document", "documents", "downloads", "desktop", "folder", "โฟลเดอร์", "backup", "write", "math", "office",
    "chart", "accounting", "explore", "movie", "voice", "update", "software", "studio", "visual", "iron", "warden", "demo", "file roller settings",
    # a name with something else around it
    "chrome downloads", "settings page", "excel file", "ไฟล์ excel", "chrome and calculator", "โครมกับไฟล์", "google docs", "google calculator",
    # not a name at all
    "", " ", "\n", "new", "ใหม่", "new window", "app", "โปรแกรม", "the", "a", "ที", "browser app store page", "-h", "--help", "$(reboot)", "`id`", "; ls", "rm -rf /", "../../etc/passwd",
    "chrome\nrm -rf /", "%U", "x" * 5000, "โครม" * 400, "chrome " * 60, "\x00", "🙂", "﻿",
    # ourselves
    "khubin", "Khubin",
])
def test_nothing_is_better_than_something_wrong(apps, query):
    assert best(apps, query)[0] is None
    with pytest.raises(NoApp) as e:
        apps.launch(query)
    assert len(e.value.suggestions) <= 5 and all(isinstance(s, str) for s in e.value.suggestions) and len(str(e.value)) < 400


@pytest.mark.parametrize("query,id_", [
    ("new chrome", "google-chrome"), ("new chrome window", "google-chrome"), ("a new chrome window", "google-chrome"), ("chrome in a new window", "google-chrome"), ("chrome ใหม่", "google-chrome"),
    ("โครมหน้าต่างใหม่", "google-chrome"), ("หน้าต่างใหม่ของโครม", "google-chrome"), ("a new window of chrome", "google-chrome"), ("another terminal", "org.gnome.Terminal"), ("เทอร์มินัลอีกอัน", "org.gnome.Terminal"), ("เทอร์มินัลใหม่", "org.gnome.Terminal"),
])
def test_one_more_window(apps, query, id_):
    assert best(apps, query) == (id_, id_ is not None)


def test_find_puts_the_likeliest_first_and_never_more_than_asked(apps):
    assert [a["id"] for a in apps.find("เครื่องคิดเลข", 1)] == ["org.gnome.Calculator"]
    assert apps.find("calc")[0] == {"name": "LibreOffice Calc", "id": "libreoffice-calc", "exec": "/bin/true --calc %U"}
    assert {"org.gnome.Nautilus"} <= {a["id"] for a in apps.find("folder")}             # a key word is good enough for a suggestion
    everything = apps.find("", 1000)
    assert len(everything) == len(MENU) - 2 and [a["name"].lower() for a in everything] == sorted(a["name"].lower() for a in everything)     # neither the hidden one nor us
    assert apps.find("chrome", 0) == [] and apps.find("รายงานประจำเดือน") == []


def test_suggestions_come_near(apps):
    with pytest.raises(NoApp) as e:
        apps.launch("video")
    assert "Videos" in e.value.suggestions
    with pytest.raises(NoApp) as e:
        apps.launch("google")
    assert e.value.suggestions[0] == "Google Chrome"


def test_plain():
    assert plain("  โน๊ตแพ็ด  ") == plain("โน้ตแพด") and plain("โปรแกรมChrome") == "โปรแกรม chrome" and plain("Notepad++") == "notepad++"
    assert plain("กำ") == plain("กํา")            # the two ways to write sara am


def test_readings_stay_few():
    assert len(readings("new " * 200 + "chrome window app browser please")) <= 60


@pytest.mark.parametrize("a,b,n", [("chrome", "chorme", 1), ("chrome", "crome", 1), ("chrome", "chrome", 0), ("abc", "xyz", None), ("chrome", "chromium", None), ("a", "abcd", None)])
def test_slips(a, b, n):
    assert slips(a, b, 1) == n and slips(b, a, 1) == n
