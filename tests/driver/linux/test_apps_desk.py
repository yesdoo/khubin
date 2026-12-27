"""Starting real programs on a virtual desktop."""
import json
import os
import time

import pytest

from . import a11y_kit as kit

pytestmark = pytest.mark.desk


@pytest.fixture(scope="module")
def on():
    yield kit.on(2).fresh()


@pytest.fixture
def clean(on):
    on.fresh()
    yield on


def windows_of(b, cls):
    return [w for w in b.windows() if w["cls"] == cls]


def until(what, seconds=25):
    end = time.monotonic() + seconds
    while not (got := what()):
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.05)
    return got


@pytest.mark.parametrize("said,id_,cls", [
    ("โครม", "google-chrome", "Google-chrome"), ("เครื่องคิดเลข", "org.gnome.Calculator", "gnome-calculator"), ("text editor", "org.gnome.TextEditor", "gnome-text-editor"),
    ("ไฟล์", "org.gnome.Nautilus", "org.gnome.Nautilus"), ("excel", "libreoffice-calc", "libreoffice-calc"), ("เทอร์มินัล", "org.gnome.Terminal", "Gnome-terminal"),
    ("การตั้งค่า", "org.gnome.Settings", "gnome-control-center"),
])
def test_a_program_comes_up_in_front(clean, said, id_, cls):
    r = clean.launch(what=said)
    assert {k: r["value"][k] for k in ("id", "already_running", "window_comes")} == {"id": id_, "already_running": False, "window_comes": True} and r["ms"] < 2000
    w = until(lambda: windows_of(clean, cls))[0]
    until(lambda: clean.state(xid=w["xid"])["active"] == w["xid"] or windows_of(clean, "Soffice"))
    # The second time it is only shown.
    again = clean.launch(what=said)["value"]
    assert again["already_running"] and not again["window_comes"]
    time.sleep(0.7)
    assert len(windows_of(clean, cls)) == 1
    clean.end("gnome-control-center")


def test_from_the_overview(clean):
    """GNOME would leave it open, with the program as a small picture in it."""
    def is_open():
        return any(i["name"] == "Activities" and "pressed" in i["state"] for i in clean.items())
    for running in (False, True):
        if not is_open():                       # a new desk begins with it
            clean.person(["key", "Super_L"])
        until(is_open, 5)
        assert clean.launch(what="calculator")["value"]["already_running"] == running
        until(lambda: (w := windows_of(clean, "gnome-calculator")) and clean.state(xid=w[0]["xid"])["active"] == w[0]["xid"])
        until(lambda: not is_open(), 5)


def test_minimised_and_on_another_workspace(clean):
    clean.launch(what="calculator")
    xid = until(lambda: windows_of(clean, "gnome-calculator"))[0]["xid"]
    clean.launch(what="text editor")
    until(lambda: windows_of(clean, "gnome-text-editor"))
    clean.message(xid=xid, name="WM_CHANGE_STATE", data=[3])
    until(lambda: clean.state(xid=xid)["hidden"])
    r = clean.launch(what="เครื่องคิดเลข")
    assert r["value"]["already_running"] and r["ms"] < 1500
    s = clean.state(xid=xid)
    assert not s["hidden"] and s["active"] == xid
    clean.message(xid=xid, name="_NET_WM_DESKTOP", data=[1, 2])
    until(lambda: clean.state(xid=xid)["workspace"] == [1])
    clean.launch(what="calculator")
    until(lambda: (s := clean.state(xid=xid))["active"] == xid and s["shown"] == s["workspace"])
    clean.message(xid=xid, name="_NET_WM_DESKTOP", data=[0, 2])
    clean.launch(what="calculator")


def test_right_after_somebody_typed(clean):
    """GNOME refuses the keyboard to a request that is older than the last key. Ours never is."""
    clean.launch(what="calculator")
    xid = until(lambda: windows_of(clean, "gnome-calculator"))[0]["xid"]
    clean.show("Text Editor", "gnome-text-editor")
    for _ in range(3):
        clean.person(["type", "abc"])
        clean.launch(what="calculator")
        assert clean.state(xid=xid)["active"] == xid
        clean.launch(what="text editor")
        assert clean.state(xid=xid)["active"] != xid


def test_one_more_window(clean):
    clean.launch(what="files")
    until(lambda: windows_of(clean, "org.gnome.Nautilus"))
    r = clean.launch(what="หน้าต่างใหม่ไฟล์")["value"]
    assert r["already_running"] and r["window_comes"]
    until(lambda: len(windows_of(clean, "org.gnome.Nautilus")) == 2)


def test_two_programs_of_libreoffice_are_two_programs(clean):
    clean.launch(what="libreoffice writer")
    writer = until(lambda: windows_of(clean, "libreoffice-writer"), 60)[0]["xid"]
    r = clean.launch(what="excel")["value"]
    assert r["id"] == "libreoffice-calc" and not r["already_running"]
    until(lambda: windows_of(clean, "libreoffice-calc"), 60)
    time.sleep(1)
    r = clean.launch(what="word")["value"]
    assert r["already_running"] and until(lambda: clean.state(xid=writer)["active"] == writer)


def test_an_address(clean):
    page = clean.desk.home / "Documents/หน้าเว็บ.html"
    page.parent.mkdir(exist_ok=True)
    page.write_text("<title>A page of mine</title><button>Hello there</button>", "utf-8")
    r = clean.open_url(what=f"file://{page}")
    assert r["value"]["id"] == "google-chrome" and r["value"]["window_comes"]
    clean.show("A page of mine")
    # Started by us, Chrome shows the accessibility system what is on its pages.
    until(lambda: "Hello there" in [i["name"] for i in clean.items("A page of mine")])
    r = clean.open_url(what="localhost:9/ก?a=b c")["value"]
    assert r["already_running"] and not r["window_comes"]
    until(lambda: any("localhost" in w["title"] for w in windows_of(clean, "Google-chrome")))
    assert len(windows_of(clean, "Google-chrome")) == 1
    assert "bad" in clean.open_url(what="file:///etc/passwd")["value"] and "bad" in clean.open_url(what="--help")["value"]


def test_a_browser_that_starts_comes_above_the_window_of_before(clean):
    """GNOME gives a new Chrome the keyboard and puts it below: the page stood behind Files."""
    clean.launch(what="files")
    until(lambda: (w := windows_of(clean, "org.gnome.Nautilus")) and clean.state(xid=w[0]["xid"])["active"] == w[0]["xid"])
    page = clean.desk.home / "Documents/above.html"
    page.parent.mkdir(exist_ok=True)
    page.write_text("<title>Above</title>", "utf-8")
    clean.open_url(what=f"file://{page}")
    until(lambda: windows_of(clean, "Google-chrome"))
    until(lambda: [w["cls"] for w in clean.windows() if w["cls"] in ("Google-chrome", "org.gnome.Nautilus")][0] == "Google-chrome", 5)


def test_nothing_is_started_for_these(clean):
    before = [w["xid"] for w in clean.windows()]
    for what in ("รายงาน", "report", "the file", "youtube", "เว็บ", "google", "", "$(gnome-calculator)", "gnome-calculator; xterm", "x" * 3000):
        r = clean.launch(what=what)
        assert "no_app" in r["value"] and r["ms"] < 300, (what, r)
    time.sleep(1.5)
    assert [w["xid"] for w in clean.windows()] == before


def test_a_strange_desktop_file(clean):
    """Whatever stands in the command is handed over as words; nothing in it is ever run by a shell."""
    marker = clean.desk.home / "ran"
    folder = clean.desk.home / ".local/share/applications"
    entry = folder / "odd.desktop"
    code = f"import json,sys; open({str(marker)!r},'w').write(json.dumps(sys.argv[1:]))"
    entry.write_text(f"[Desktop Entry]\nType=Application\nName=Odd program\nExec=/usr/bin/python3 -c \"{code}\" $(touch {marker}2) `id` ; & \"a b\" %c %U\n")
    try:
        assert clean.launch(what="odd program")["value"]["id"] == "odd"
        until(marker.exists)
        time.sleep(0.3)
        assert json.loads(marker.read_text()) == ["$(touch", f"{marker}2)", "`id`", ";", "&", "a b", "Odd program"] and not marker.with_name("ran2").exists()
    finally:
        entry.unlink()


def test_it_lives_on_when_we_are_gone(clean):
    clean.launch(what="calculator")
    pid = until(lambda: windows_of(clean, "gnome-calculator"))[0]["pid"]
    clean.agent.kill()
    clean.agent.wait()
    time.sleep(0.5)
    assert pid in {p for p, _ in clean.desk.processes()}
    kit.off()


FIREFOX = "/snap/firefox/current/usr/lib/firefox/firefox"


@pytest.mark.skipif(not os.path.exists(FIREFOX), reason="no Firefox here")
def test_browsers_can_be_read_while_accessibility_is_switched_off():
    """As it is on a fresh Ubuntu. A browser tells what it shows all the same when it was started by us."""
    b = kit.on(2, a11y=False).fresh()
    home, page = b.desk.home, b.desk.home / "Documents/page.html"
    page.parent.mkdir(exist_ok=True)
    page.write_bytes((kit.HERE / "a11y_page.html").read_bytes())
    (home / "ff").mkdir()
    (home / "ff/user.js").write_text('user_pref("browser.aboutwelcome.enabled", false); user_pref("browser.preonboarding.enabled", false); user_pref("termsofuse.acceptedVersion", 999);')
    # The snap's own starter refuses a home that is not below /home.
    (home / ".local/share/applications/fire.desktop").write_text(
        f"[Desktop Entry]\nType=Application\nName=Firefox\nCategories=Network;WebBrowser;\nStartupWMClass=firefox\nExec={FIREFOX} --no-remote --profile {home}/ff {page.as_uri()}\n")
    for said, cls in (("chrome", "Google-chrome"), ("ไฟร์ฟอกซ์", "firefox")):
        assert not b.launch(what=said)["value"]["already_running"]
        until(lambda: windows_of(b, cls))
        if said == "chrome":
            assert b.open_url(what=page.as_uri())["value"]["already_running"]
        b.show("Coloured page", seconds=30)
        until(lambda: {"Send now", "Province"} <= {i["name"] for i in b.items("Coloured page")}, 10)
        b.end("chrome", "firefox")
        until(lambda: not windows_of(b, cls))
    kit.off()
