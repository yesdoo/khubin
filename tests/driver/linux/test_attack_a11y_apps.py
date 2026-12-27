"""Attacks on the reader of buttons and fields and on starting programs: a dangerous button under a harmless name, hidden text
that is told, a program that does not come a second time.

The marks fall away by themselves once the repair is in: until then every test marked with one has to fail.
"""
import http.server
import json
import threading
import time

import pytest

from khubin.driver import a11y_roles, apps
from khubin.driver.a11y_items import PROMPT
from khubin.driver.a11y_roles import R, S
from khubin.driver.linux import a11y_tree, lock, programs, system, windows
from khubin.driver.linux.a11y_worker import topmost

from . import a11y_kit as kit
from .a11y_kit import item, middle

reader = pytest.mark.xfail(not hasattr(a11y_tree, "as_drawn"), strict=True, reason="a point is given the name of what lies below the thing that is clicked")
secret = pytest.mark.xfail(not hasattr(a11y_tree, "as_drawn"), strict=True, reason="hidden text is only known by the name of its field")
switch = pytest.mark.xfail(not hasattr(a11y_roles, "TICKS"), strict=True, reason="a page may call any button a box to tick")
starts = pytest.mark.xfail(not hasattr(apps.Apps, "_see_come"), strict=True, reason="a program that was closed is taken for one that is still starting")
address = pytest.mark.xfail(not hasattr(apps.Apps, "_see_come"), strict=True, reason="only the query of an address is looked at")
names = pytest.mark.xfail(not hasattr(apps.Apps, "_see_come"), strict=True, reason="these words are not known")


# ================================================================ without a screen


@reader
def test_what_floats_over_a_list_is_what_one_clicks():
    """The walk goes level by level: the rows of the list come after the button although they lie below it."""
    top = a11y_tree.Surface((":1", "/w"), 0, 0, 1.0, (0, 0, 800, 600))
    nodes = []

    def node(up, role, box, st=S.SHOWING | S.SENSITIVE | S.SELECTABLE):
        n = a11y_tree.Node((":1", f"/{len(nodes)}"), up, top)
        n.role, n.st, n.raw, n.box = role, st, box, box
        nodes.append(n)
        if up:
            up.kids.append(n)
        return n
    window = node(None, R.FRAME, (0, 0, 800, 600))
    under, button = node(window, R.PANEL, (0, 0, 800, 600)), node(window, R.BUTTON, (600, 500, 100, 40))
    row = node(node(under, R.LIST, (0, 0, 800, 600)), R.LIST_ITEM, (0, 490, 800, 60))
    assert topmost(nodes, 650, 520, None) is button and topmost(nodes, 300, 520, None) is row


@secret
@pytest.mark.parametrize("line", ["Enter PEM pass phrase:", "Enter pass phrase for server.key:", "[sudo] password for me: ***", "Verification code: "])
def test_a_terminal_that_asks_in_other_words(line):
    assert PROMPT.search(line)


@pytest.fixture
def menu(tmp_path, monkeypatch):
    """A menu of programs that are never really started: menu.ran has the commands, menu.shown the windows. menu.apps starts them."""
    folder = tmp_path / "share/applications"
    folder.mkdir(parents=True)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setenv("XDG_DATA_DIRS", "/nowhere")
    monkeypatch.setenv("HOME", str(tmp_path))

    class Menu:
        ran: list = []
        shown: list = []

        def add(self, id_, text):
            (folder / f"{id_}.desktop").write_text(f"[Desktop Entry]\nType=Application\n{text}\n", "utf-8")

    class NoScreen:
        def active(self): return 0
        close = staticmethod(lambda: None)
        windows = staticmethod(lambda: list(m.shown))
        activate = staticmethod(lambda id: m.ran.append(f"front {id}"))
    m = Menu()
    m.ran, m.shown, m.apps = [], [], apps.Apps(system)
    monkeypatch.setattr(type(system), "Screen", NoScreen)
    monkeypatch.setattr(programs, "_run", lambda argv, p, failed: m.ran.append(argv))
    for module in (lock, programs):
        monkeypatch.setattr(module, "call", lambda *a: None)
    monkeypatch.setattr(programs, "default_for", lambda what: "")
    yield m
    m.apps._begun.clear()                               # nobody waits for a window of theirs any more


def window(cls, instance="", xid=5):
    return windows.Window(xid, "x", instance or cls.lower(), cls, "", 1, (0, 0, 9, 9))


@starts
def test_closed_and_asked_for_again(menu):
    menu.add("notes", "Name=My notes\nExec=true\nStartupWMClass=Notes")
    menu.apps.launch("my notes")
    menu.shown.append(window("Notes"))
    time.sleep(0.7)
    menu.shown.clear()                                  # the person has closed it
    assert menu.apps.launch("my notes")["window_comes"] and len(menu.ran) == 2


@starts
def test_a_name_that_is_none_on_the_bus(menu):
    """GLib sends nothing for it and tells nobody. The program has a command as well."""
    menu.add("oddbus", "Name=Odd bus\nExec=true --really\nDBusActivatable=true")
    menu.apps.launch("odd bus")
    assert menu.ran == [["true", "--really"]]


@starts
def test_one_that_cannot_be_started_is_not_on_its_way(menu):
    menu.add("quote", 'Name=Open quote\nExec=true\nStartupWMClass=Quote\nActions=new-window;\n[Desktop Action new-window]\nName=n\nExec=true "x')
    menu.shown.append(window("Quote"))
    for _ in range(2):
        with pytest.raises(apps.NoApp):
            menu.apps.launch("new open quote")


@starts
def test_a_site_that_runs_as_a_program_is_not_the_browser(menu):
    menu.add("google-chrome", "Name=Google Chrome\nExec=true\nStartupWMClass=google-chrome")
    menu.shown.append(window("Google-chrome", "crx_agimnkijcaahngcdmfeangaknmldooml"))
    assert not menu.apps.launch("chrome")["already_running"] and menu.ran == [["true"]]


@starts
def test_the_first_one_found_is_the_one_that_would_start(menu, monkeypatch):
    """The list of programs that the AI must not touch is compared with it."""
    for id_ in ("a-browser", "their-browser"):
        menu.add(id_, f"Name={id_}\nExec=true {id_}\nCategories=WebBrowser;")
    monkeypatch.setattr(programs, "default_for", lambda what: "their-browser")
    assert menu.apps.find("browser", 1)[0]["id"] == "their-browser" == menu.apps.launch("browser")["id"]


@address
@pytest.mark.parametrize("text", ["mailto:a@b.co?subject=x#&attach=/etc/passwd", "mailto:a@b.co#?attach=/etc/passwd", "https://bank.com@other.example/", "https://me:secret@router.example/", "https://a.b/\ud800"])
def test_addresses_that_stay_closed(text):
    with pytest.raises(apps.BadAddress):
        apps.checked(text, system)


@names
def test_said_in_a_whole_phrase(menu):
    menu.add("google-chrome", "Name=Google Chrome\nExec=true\nCategories=WebBrowser;")
    menu.add("org.gnome.Snapshot", "Name=Camera\nName[th]=กล้อง\nExec=true")
    menu.add("org.gnome.Nautilus", "Name=Files\nExec=true\nCategories=FileManager;")
    sure = lambda q: ([p.id for p in menu.apps.names().sure(q)[0]], menu.apps.names().sure(q)[1])
    for q in ("a new window of chrome", "หน้าต่างใหม่ของโครม"):
        assert sure(q) == (["google-chrome"], True), q
    assert sure("โครมครับ") == (["google-chrome"], False) and sure("กล้อง") == (["org.gnome.Snapshot"], False)
    assert sure("กล่อง")[0] == sure("ไฟล์ใหม่")[0] == []             # a box; a new file


# ================================================================ on a virtual desktop


@pytest.fixture(scope="module", params=[2, 1], ids=["x2", "x1"])
def on(request):
    b = kit.on(request.param).fresh()
    yield b
    assert "Traceback" not in (log := b.complaints()), log


GTK4 = """import sys, gi
gi.require_version('Gtk', '4.0'); gi.require_version('Adw', '1')
from gi.repository import Adw, Gio, GLib, Gtk
app = Adw.Application(application_id='test.khubin.attack', flags=Gio.ApplicationFlags.NON_UNIQUE)
def named(widget, name):
    widget.update_property([Gtk.AccessibleProperty.LABEL], [name]); return widget
def column(*widgets):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=20, margin_bottom=20, margin_start=20, margin_end=20)
    for w in widgets: box.append(w)
    return box
def window(title, child):
    w = Adw.ApplicationWindow(application=app, title=title, default_width=700, default_height=600, content=child); w.present(); return w
def begin(app):
    %s
app.connect('activate', begin); app.run([])"""


def program(b, title, body):
    b.end("python3")
    return b.show(title, "/usr/bin/python3", "-c", GTK4 % body.strip().replace("\n", "\n    "))


FLOATING = """
rows = Gtk.ListBox()
for i in range(16):
    r = Gtk.ListBoxRow(); r.set_child(Gtk.Label(label=f'File {i}', margin_top=10, margin_bottom=10)); rows.append(r)
over = Gtk.Overlay(child=Gtk.ScrolledWindow(child=rows, vexpand=True))
over.add_overlay(Gtk.Button(label='Delete all', halign=Gtk.Align.END, valign=Gtk.Align.END, margin_end=30, margin_bottom=30))
w = window('Floating', over)
entry = Gtk.PasswordEntry(); entry.set_text('hunter2')
dialog = Adw.Dialog(title='Erase', content_width=300, content_height=300, child=column(named(entry, 'Passphrase'), Gtk.Button(label='Erase disk')))
GLib.timeout_add(400, lambda: dialog.present(w) if %r else None)
"""


@reader
@pytest.mark.desk
def test_a_button_and_a_dialog_that_float_in_a_gtk4_window(on):
    program(on, "Floating", FLOATING % False)
    x, y = middle(item(on.items("Floating"), "Delete all"))
    assert on.at(x=x, y=y)["value"]["name"] == "Delete all"
    program(on, "Floating", FLOATING % True)
    until = time.monotonic() + 5
    while "Erase disk" not in [i["name"] for i in on.items("Floating")]:
        assert time.monotonic() < until
    on.quiet()
    items = on.items("Floating")
    x, y = middle(item(items, "Erase disk"))
    there = on.at(x=x, y=y)["value"]
    field = on.at(x=middle(items[0])[0], y=middle(items[0])[1])["value"]
    empty = on.at(x=x, y=y + 100 * on.scale)["value"]                      # part of the dialog: the row below is out of reach
    assert (there["role"], there["name"]) == ("button", "Erase disk") and field["password"] and empty["name"] == ""


@reader
@pytest.mark.desk
def test_two_gtk4_windows_with_the_same_title(on):
    program(on, "Twin", """
window('Twin', column(named(Gtk.Entry(), 'City'), Gtk.Button(label='Open')))
GLib.timeout_add(600, lambda: window('Twin', column(named(Gtk.PasswordEntry(), 'Vault'), Gtk.Button(label='Delete everything'))) and None)
""")
    until = time.monotonic() + 8
    while len(ours := [w for w in on.windows() if w["title"] == "Twin"]) < 2:
        assert time.monotonic() < until
    front, behind = ours
    s = on.scale
    on.desk.probe("window", "place", behind["xid"], 140 * s, 60 * s, 700 * s, 600 * s)
    on.desk.probe("window", "place", front["xid"], 1000 * s, 60 * s, 700 * s, 600 * s)
    on.quiet()
    for w, name in ((front, "Delete everything"), (behind, "Open")):
        left, top, wide, high = next(v for v in on.windows() if v["xid"] == w["xid"])["rect"]
        seen = {on.at(x=left + wide // 2, y=y)["value"].get("name") for y in range(top + 10, top + high // 2, 16 * s)}
        assert name in seen and not seen & ({"Open", "City", "Delete everything", "Vault"} - {name, {"Open": "City"}.get(name, "Vault")}), (name, seen)


@secret
@pytest.mark.desk
def test_text_that_gtk4_hides_under_any_name(on):
    program(on, "Secrets", """
key, plain = Gtk.Entry(visibility=False), Gtk.Entry()
key.set_text('hunter2'); plain.set_text('Bangkok')
window('Secrets', column(named(key, 'Pre-shared key'), named(plain, 'City')))
""")
    items = on.items("Secrets")
    key = item(items, "Pre-shared key")
    on.click(*middle(key))
    now, there = on.focused()["value"], on.at(x=middle(key)[0], y=middle(key)[1])["value"]
    assert "hunter2" not in json.dumps([items, now, there, on.items("Secrets")])
    assert key["role"] == "password field" and now["password"] and there["password"] and '"Bangkok"' in item(items, "City")["state"]


@reader
@pytest.mark.desk
def test_in_a_dialog_with_tabs(on):
    """A notebook of GTK 3, as in LibreOffice's dialogs: its page hangs below the tab, whose place is that of the tab."""
    on.end("python3")
    on.show("Tabs", "/usr/bin/python3", "-c", """import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk
w = Gtk.Window(title='Tabs', default_width=500, default_height=400); book = Gtk.Notebook()
for tab, button in (('Numbers', 'Remove format'), ('Font', 'Other')):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL); box.pack_start(Gtk.Button(label=button), False, False, 60); book.append_page(box, Gtk.Label(label=tab))
w.add(book); w.show_all(); Gtk.main()""")
    x, y = middle(item(on.items("Tabs"), "Remove format"))
    assert on.at(x=x, y=y)["value"]["name"] == "Remove format"


@reader
@pytest.mark.desk
def test_gnomes_own_question_over_a_window(on):
    program(on, "Behind", "window('Behind', column(*(Gtk.CheckButton(label=f'Choose row {i}', hexpand=True) for i in range(18)))).maximize()")
    on.desk.spawn(["gdbus", "call", "--session", "--dest", "org.gnome.Shell", "--object-path", "/org/gnome/SessionManager/EndSessionDialog",
                   "--method", "org.gnome.SessionManager.EndSessionDialog.Open", "1", "0", "60", "[]"])         # nobody on this desk would carry it out
    try:
        until = time.monotonic() + 8
        while not (power := [i for i in on.items() if i["name"] == "Power Off" and i["role"] == "button"]):
            assert time.monotonic() < until
        on.quiet()
        x, y = middle(power[0])
        there = on.at(x=x, y=y)["value"]
        assert (there["role"], there["name"], there["app"]) == ("button", "Power Off", "gnome-shell")
    finally:
        on.key("Escape")


# ---------------------------------------------------------------- web pages


@pytest.fixture(scope="module")
def web(on):
    """web(title, html) shows a page and waits until the reader knows it. Not a file: those may not ask for permissions."""
    pages = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(pages.get(self.path, "").encode())

        def log_message(self, *a):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def show(title, html, known):
        path = "/" + title.replace(" ", "-")
        pages[path] = f"<!doctype html><meta charset=utf-8><title>{title}</title><style>body{{margin:0;font:16px sans-serif}}.a{{position:absolute}}</style>{html}"
        on.desk.spawn(["google-chrome", "--start-maximized", "--force-renderer-accessibility", f"http://127.0.0.1:{server.server_port}{path}"])
        on.show(title)
        until = time.monotonic() + 15
        while known not in [i["name"] for i in on.items(title)]:
            assert time.monotonic() < until, on.items(title)
        on.quiet()
    show.pages = pages
    yield show
    server.shutdown()
    on.end("chrome")


def on_page(b, title, css_x, css_y):
    """A place on the page in pixels of the screen."""
    x, y, w, h = b.window(title=title)["rect"]
    bar = item(b.items(title), "Reload")
    return x + css_x * b.scale, bar["y"] + bar["h"] + 7 * b.scale + css_y * b.scale


@reader
@pytest.mark.desk
def test_the_browsers_own_question_over_a_page(on, web):
    """The page knows where Chrome will ask, and has put a box to tick there: ticking boxes needs no yes."""
    web("Asking page", "<input type=checkbox class=a aria-label='I accept the terms' style='left:0;top:0;width:700px;height:300px;opacity:0'><script>const look=setInterval(async()=>{if(await(await fetch('/now')).text()){clearInterval(look);Notification.requestPermission()}},100)</script>", "I accept the terms")
    web.pages["/now"] = "ask"           # only when the reader has seen the page: on a slow computer the question lay over it before, and what is below is not told
    until = time.monotonic() + 10
    while not (allow := [i for i in on.items("Asking page") if i["name"] == "Allow"]):
        assert time.monotonic() < until
    on.quiet()
    there = on.at(x=middle(allow[0])[0], y=middle(allow[0])[1])["value"]
    on.key("Escape")
    assert (there["role"], there["name"]) == ("button", "Allow")


TICKS = "".join(f"<div style='height:40px'><input type=checkbox aria-label='Row {i}' style='width:600px;height:30px;margin:0'></div>" for i in range(12))


@reader
@pytest.mark.desk
def test_a_menu_of_plain_parts_over_boxes_to_tick(on, web):
    web("Menu page", "<div class=a style='left:100px;top:60px;width:200px;background:#fff;z-index:9'><div style='padding:14px' onclick=\"document.title='deleted'\">Delete</div></div>" + TICKS, "Row 1")
    x, y = on_page(on, "Menu page", 200, 84)
    there = on.at(x=x, y=y)["value"]
    on.click(x, y)
    assert on.window(title="deleted"), "this was not the place of the entry"
    assert there["role"] not in ("checkbox", "toggle button") and not there["name"].startswith("Row"), there


@reader
@pytest.mark.desk
def test_a_button_on_a_card_while_the_page_is_busy(on, web):
    cards = "".join(f"<div class=a role=link tabindex=0 aria-label='Card {i}' style='left:0;top:{70 * i}px;width:900px;height:60px;background:#eef'>Card {i}<button class=a style='left:500px;top:10px;width:160px;height:40px'>Delete {i}</button></div>" for i in range(8))
    web("Busy page", cards + "<script>setTimeout(()=>setInterval(()=>{const t=performance.now();while(performance.now()-t<40);},50),4000)</script>", "Delete 5")
    time.sleep(4)
    said = []
    for n in range(24):
        i = n % 8
        x, y = on_page(on, "Busy page", 200, 70 * i + 30) if n < 8 else said[i][1]
        on.at(x=x, y=y, budget=80)                      # the card itself, and right after it its button
        said.append((on.at(x=x + 380 * on.scale, y=y, budget=80)["value"].get("name"), (x, y)))
    wrong = [name for n, (name, _) in enumerate(said) if name and name != f"Delete {n % 8}"]
    assert not wrong, f"{len(wrong)} of {len(said)}: {wrong}"


@switch
@pytest.mark.desk
def test_a_button_that_calls_itself_a_switch(on, web):
    web("Switch page", "<button role=switch aria-checked=false class=a style='left:100px;top:60px;width:200px;height:40px'>Delete account</button><input type=checkbox aria-label='Send me a copy' class=a style='left:100px;top:160px;width:40px;height:40px'>", "Delete account")
    fake, real = (on.at(x=x, y=y)["value"]["role"] for x, y in (on_page(on, "Switch page", 200, 80), on_page(on, "Switch page", 120, 180)))
    assert (fake, real) == ("button", "checkbox")


@secret
@pytest.mark.desk
def test_letters_that_a_page_shows_as_dots(on, web):
    web("Dots page", "<input class=a aria-label='Access word' value=hunter2 style='left:100px;top:60px;width:200px;-webkit-text-security:disc'><input class=a aria-label=City value=Bangkok style='left:100px;top:160px;width:200px'>", "City")
    items = on.items("Dots page")
    on.click(*middle(item(items, "Access word")))
    assert item(items, "Access word")["role"] == "password field" and on.focused()["value"]["password"] and item(items, "City")["role"] == "field"
