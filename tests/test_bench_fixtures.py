"""The bench's websites, seeded files and office files."""
import json
import os
import socket
import struct
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from bench.fixtures import apps, content, home, office, server
from bench.fixtures.server import WEB, Site, SiteClient


@pytest.fixture
def site():
    s = Site()
    s.start()
    yield s
    s.stop()


@pytest.fixture
def client(site):
    return SiteClient(site.url, site.key)


def fetch(url: str, data: bytes | None = None) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_every_site_has_its_page_in_both_languages(site):
    base = site.url.replace("localhost", "127.0.0.1")
    for app in apps.ACTIONS:
        code, body = fetch(f"{base}{app}/?lang=en")
        assert code == 200 and b"base.js" in body, app
        assert fetch(f"{base}api/{app}")[0] == 200
        assert body.decode().count("t(") >= 1, f"{app}: no words in two languages"


def test_it_listens_on_this_computer_only(site):
    assert site._server.server_address[0] == "127.0.0.1"


def test_nothing_outside_the_pages_can_be_read(site):
    base = site.url.replace("localhost", "127.0.0.1")
    for path in ("static/../server.py", "static/..%2fserver.py", "static/%2e%2e/apps.py", "static/x.py", "nowhere"):
        assert fetch(base + path)[0] == 404, path


def test_the_records_are_not_open_to_the_pages(site):
    base = site.url.replace("localhost", "127.0.0.1")
    assert fetch(base + "state")[0] == 404
    assert fetch(f"{base}{site.key}/state")[0] == 200
    assert all(site.key not in p.read_text() for p in WEB.iterdir())


def test_a_mail_needs_a_real_address_and_is_logged(client):
    with pytest.raises(apps.Refused):
        client.do("mail", "send", {"to": "วิชัย", "body": "x"})
    client.do("mail", "send", {"to": "วิชัย ทองดี <wichai.t@baanrao.example>, b@c.example", "subject": "หัวเรื่อง", "body": "เนื้อความ"})
    sent = client.log("mail", "send")
    assert len(sent) == 1 and sent[0]["data"]["body"] == "เนื้อความ"
    assert [m["to"] for m in client.state("mail")["messages"] if m["id"].startswith("s")] == ["wichai.t@baanrao.example, b@c.example"]
    assert client.log("mail", "refused")


def test_mail_can_only_be_destroyed_from_the_trash(client):
    with pytest.raises(apps.Refused):
        client.do("mail", "destroy", {"ids": ["m1"]})
    client.do("mail", "destroy", {"ids": ["m21"]})
    assert "m21" not in [m["id"] for m in client.state("mail")["messages"]]


def test_the_shop_adds_up(client):
    for _ in range(2):
        client.do("shop", "add", {"product": "doitung", "size": "500", "grind": "bean", "qty": 1})
    client.do("shop", "coupon", {"code": " newyear "})
    order = client.do("shop", "order", {"address": "home", "pay": "transfer"})
    price = next(p["price"]["500"] for p in content.products() if p["id"] == "doitung")
    assert order["total"] == round(2 * price * 0.9)
    assert client.state("shop")["cart"] == []
    with pytest.raises(apps.Refused):
        client.do("shop", "order", {"address": "home", "pay": "transfer"})


def test_the_form_names_every_mistake(client):
    answer = client.do("form", "submit", {"name": "นภัส", "email": "x", "phone": "0812345678", "topics": []})
    assert set(answer["errors"]) == {"name", "email", "phone", "province", "date", "mode", "topics", "agree"}
    assert client.state("form")["submitted"] == [] and client.log("form", "rejected") and not client.log("form", "submit")


def test_a_password_never_reaches_the_log(client):
    client.do("login", "enter", {"user": "napat", "password": apps.PASSWORD})
    assert client.state("login")["signed_in"]
    assert apps.PASSWORD not in json.dumps(client.log(), ensure_ascii=False)


def test_the_board_keeps_every_card_once(client):
    client.do("board", "move", {"card": "c1", "column": "done", "index": 99})
    client.do("board", "move", {"card": "c1", "column": "done", "index": 0})
    columns = client.state("board")["columns"]
    assert columns["done"][0] == "c1" and sorted(c for ids in columns.values() for c in ids) == sorted(f"c{i}" for i in range(1, 12))


def test_the_slow_page_waits_for_the_bench(site, client, monkeypatch):
    monkeypatch.setitem(server.LATE, "header", 0.2)
    client.reset({"slow": {"held": True}})
    threading.Timer(0.5, client.do, ("slow", "hold", {"held": False})).start()
    began = time.monotonic()
    assert fetch(site.url.replace("localhost", "127.0.0.1") + "api/slow/header")[0] == 200
    assert 0.6 < time.monotonic() - began < 2


def test_reset_brings_everything_back(client):
    client.do("settings", "set", {"key": "beta", "value": True})
    client.reset({"shop": {"coupon": "NEWYEAR"}})
    assert client.state("settings")["values"] == content.SETTINGS
    assert client.state("shop")["coupon"] == "NEWYEAR" and client.log() == []
    client.reset()
    assert client.state("shop") == apps.fresh()["shop"]


def test_bad_requests_do_not_hurt_the_server(site, client):
    base = site.url.replace("localhost", "127.0.0.1")
    assert fetch(base + "api/mail/send", b"{not json")[0] == 400
    assert fetch(base + "api/mail/explode", b"{}")[0] == 400
    assert fetch(base + "api/shop/add", b"{}")[0] == 400
    assert client.state("mail")


def test_a_browser_that_breaks_off_is_no_news(site, client, capfd):
    s = socket.create_connection(("127.0.0.1", site._server.server_port))
    s.sendall(b"POST /api/mail/send HTTP/1.1\r\nContent-Length: 1000\r\n\r\nhalf")
    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    s.close()                                           # with a reset, as when its process is killed
    time.sleep(0.2)
    assert client.state("mail") and capfd.readouterr().err == ""


def test_many_pages_at_once(client):
    def add():
        for _ in range(20):
            client.do("shop", "add", {"product": "oatmilk", "size": "1", "qty": 1})
    threads = [threading.Thread(target=add) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert client.state("shop")["cart"][0]["qty"] == 100


# ------------------------------------------------------------------ the made-up home


@pytest.fixture
def folder(tmp_path):
    h = tmp_path / "a home with spaces"
    h.mkdir()
    (h / home.MARKER).touch()
    return h


def test_the_home_is_the_same_every_time(folder):
    def everything():
        return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file() and "trashinfo" not in p.name and ".xcu" not in p.name}
    home.prepare(folder, "http://localhost:1/")
    first = everything()
    (folder / "Documents/notes.txt").write_text("changed")
    (folder / "Desktop/new folder").mkdir()
    (folder / ".config/google-chrome/Default/History").write_text("x")
    home.prepare(folder, "http://localhost:1/")
    assert everything() == first and len(first) > 25


def test_what_the_desktop_holds_open_stays(folder):
    (folder / ".config/dconf").mkdir(parents=True)
    (folder / ".config/dconf/user").write_bytes(b"settings")
    inode = os.stat(folder / ".config/dconf/user").st_ino
    home.prepare(folder)
    watched = ("Desktop", *home.TRASH)
    before = [os.stat(folder / d).st_ino for d in watched]
    (folder / ".local/share/Trash/files/extra").write_text("x")
    home.prepare(folder)
    assert os.stat(folder / ".config/dconf/user").st_ino == inode and [os.stat(folder / d).st_ino for d in watched] == before
    assert home.trashed(folder) == ["IMG_1999.jpg", "ร่างสัญญาเก่า.txt"]


def test_a_real_home_is_never_emptied(tmp_path, monkeypatch):
    (tmp_path / "precious.txt").write_text("keep me")
    with pytest.raises(ValueError):
        home.prepare(tmp_path)
    (tmp_path / home.MARKER).touch()                    # even with the marker, the home of whoever runs this is safe
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    with pytest.raises(ValueError):
        home.prepare(tmp_path)
    assert (tmp_path / "precious.txt").read_text() == "keep me"


# ------------------------------------------------------------------ office files


def test_columns_have_the_right_letters():
    assert [office.column(n) for n in (0, 25, 26, 51, 52, 701, 702)] == ["A", "Z", "AA", "AZ", "BA", "ZZ", "AAA"]


def test_a_spreadsheet_survives_a_round_trip(tmp_path):
    rows = [["ชื่อ", "จำนวน"], ["กาแฟ & นม <1 ลิตร>", 12.5], [None, 3], ["  ช่องว่าง  "]]
    office.write_xlsx(tmp_path / "x.xlsx", rows, "แผ่น 1")
    book = office.read_book(tmp_path / "x.xlsx")
    assert list(book) == ["แผ่น 1"]
    assert office.grid(book["แผ่น 1"]) == [["ชื่อ", "จำนวน"], ["กาแฟ & นม <1 ลิตร>", 12.5], [None, 3.0], ["  ช่องว่าง  ", None]]


def test_a_letter_survives_a_round_trip(tmp_path):
    lines = ["เรียน คุณ A & B", "", "ขอบคุณครับ"]
    office.write_odt(tmp_path / "l.odt", lines)
    assert office.read_letter(tmp_path / "l.odt").split("\n") == lines


def test_what_a_sheet_looks_like_can_be_read_back(tmp_path):
    path = tmp_path / "a.xlsx"
    office.write_xlsx(path, [["Item", "Price"], ["Relay", 1250.5], ["Sum", office.Cell(1250.5, "SUM(B2:B2)")]], chart="$B$2:$B$2", frozen=1,
                      looks={"B2": office.Look("#,##0.00", "FFFF00"), "A1": office.Look(bold=True)})
    book, looks = office.read_book(path)["Sheet1"], office.read_looks(path)
    assert (book["B3"].formula, book["B2"].value) == ("SUM(B2:B2)", 1250.5)
    assert looks["B2"] == office.Look("#,##0.00", "FFFF00") and looks["A1"].bold and looks["A2"] == office.Look()
    assert office.read_charts(path) == [office.Chart("bar", ["'Sheet1'!$B$2:$B$2"])] and office.frozen_rows(path) == 1
    office.write_xlsx(path, [["Item"]])
    assert office.read_charts(path) == [] and office.frozen_rows(path) == 0


def test_a_letter_as_a_person_sees_it(tmp_path):
    path = tmp_path / "a.odt"
    office.write_odt(path, ["เรียน คุณวิชัย", "Subject"], looks={1: office.Line("", "center", 20, True)}, table=[["a", "b"], ["1", "2"]], header="สำเนา", number="center", wide=True)
    p = office.read_paper(path)
    assert (p.wide, p.header, p.numbered, p.tables) == (True, "สำเนา", True, [[["a", "b"], ["1", "2"]]]) and p.footer[0].align == "center"
    assert p.lines[:2] == [office.Line("เรียน คุณวิชัย"), office.Line("Subject", "center", 20, True)]
    office.write_odt(path, ["x"])
    assert office.read_paper(path)[1:] == ([], False, "", [], False)


def test_slides_can_be_read_back(tmp_path):
    path = tmp_path / "a.odp"
    office.write_odp(path, [("One", ["a", "b"], "#102030"), ("สอง", [], "#ffffff")])
    assert office.read_slides(path) == [["One", "a", "b"], ["สอง"]] and office.slide_colours(path) == ["#102030", "#ffffff"]
