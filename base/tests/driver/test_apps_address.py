"""Only web and mail addresses, and what the person sees in their own folder."""
import contextlib
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

from khubin.driver.apps import Apps, BadAddress, NoApp, checked
from khubin.driver.stop import Refused


def address_of(path) -> str:
    """As the AI may write it: with letters and spaces as they are."""
    return "file://" + "/" * (not path.as_posix().startswith("/")) + path.as_posix()


@pytest.fixture
def home(tmp_path, monkeypatch, request):
    if sys.platform != "linux":                         # there the folder for such things lies in a hidden one, and what lies there stays closed
        tmp_path = Path(tempfile.mkdtemp(prefix="khubin-test-", dir=Path.home()))
        request.addfinalizer(lambda: shutil.rmtree(tmp_path, ignore_errors=True))
    h = (tmp_path / "home").resolve()
    for folder in ("Documents", ".ssh", "Documents/.git"):
        (h / folder).mkdir(parents=True)
    for name in ("Documents/ใบเสนอราคา 1.pdf", ".ssh/id_rsa", "Documents/.git/config", "Documents/run.desktop", "Documents/x.AppImage", "Documents/page.html"):
        (h / name).write_text("x")
    (tmp_path / "home2").mkdir()
    (tmp_path / "home2/x.txt").write_text("x")
    with contextlib.suppress(OSError):                  # Windows lets not everybody do that; then there is nothing at these places
        (h / "Documents/outside").symlink_to(tmp_path / "home2")
        (h / "Documents/keys").symlink_to(h / ".ssh")
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("USERPROFILE", str(h))
    return h


@pytest.mark.parametrize("address,full", [
    ("https://example.com", "https://example.com"), ("  https://example.com/a?b=c#d  ", "https://example.com/a?b=c#d"), ("example.com", "https://example.com"),
    ("www.google.co.th/search?q=เพลง แจ๊ส", "https://www.google.co.th/search?q=%E0%B9%80%E0%B8%9E%E0%B8%A5%E0%B8%87%20%E0%B9%81%E0%B8%88%E0%B9%8A%E0%B8%AA"),
    ("https://a.b/%E0%B8%81?x=%20", "https://a.b/%E0%B8%81?x=%20"), ("localhost:3000/x", "http://localhost:3000/x"), ("192.168.1.10", "http://192.168.1.10"), ("http://[::1]:80/x", "http://[::1]:80/x"),
    ("https://ไทย.com/", "https://xn--o3cw4h.com/"), ("www.ร้านกาแฟ.ไทย/เมนู", "https://www.xn--12c1ctan9ec9hrc.xn--o3cw4h/%E0%B9%80%E0%B8%A1%E0%B8%99%E0%B8%B9"), ("mailto:a@b.co?subject=hi", "mailto:a@b.co?subject=hi"), ("HTTPS://Example.com/", "HTTPS://Example.com/"),
])
def test_opened(desk, address, full):
    assert checked(address, desk.system) == full


@pytest.mark.parametrize("address", [
    "", " ", "report", "รายงาน", "javascript:alert(1)", "JaVaScRiPt:alert(1)", "java\nscript:alert(1)", "data:text/html,<script>", "vbscript:x", "chrome://settings", "about:blank", "ftp://a.b",
    "view-source:https://a.b", "blob:https://a.b/x", "ssh://a.b", "tel:123", "steam://run/1", "x-scheme-handler:x", "-remote", "--help", "--load-extension=/x", "-https://a.b", "//a.b", "http://", "https:///x",
    "https://-x.com", "https://a b.com", "https://a.b/\nHost: x", "https://a.b/\x00", "mailto:", "mailto:-x@y", "mailto:a@b?attach=/etc/passwd", "mailto:a@b?x=1&%61ttachment=/x", "https://" + "ก" * 80 + ".com",
    "https://a.b/" + "x" * 9000, "file:///etc/passwd", "file:///", "file:/etc/passwd", "file://server/share/x", "file:///%00", "file:///proc/self/environ",
])
def test_refused(here, address, home):
    with pytest.raises(BadAddress) as e:
        Apps(here).open_url(address)
    assert isinstance(e.value, Refused) and e.value.code == "bad" and str(e.value)


def test_files_of_the_person(here, home):
    file, folder = home / "Documents/ใบเสนอราคา 1.pdf", home / "Documents"
    assert checked(address_of(file), here) == file.as_uri() and "%E0%B9%83" in file.as_uri()
    assert checked(address_of(folder).replace("file://", "file://localhost"), here) == folder.as_uri()
    assert checked(address_of(home), here) == home.as_uri()


@pytest.mark.parametrize("name", ["/../../etc/passwd", "/.ssh/id_rsa", "/Documents/.git/config", "/Documents/outside/x.txt", "/Documents/keys/id_rsa", "/nothing", "2/x.txt", "/%2e%2e/%2e%2e/etc/passwd",
                                  "/Documents/run.desktop", "/Documents/x.AppImage"])
def test_files_that_stay_closed(here, home, name):
    if sys.platform != "linux" and name.endswith((".desktop", ".AppImage")) and not here.runs_code(str(home) + name):
        pytest.skip("this is no program here")
    with pytest.raises(BadAddress):
        checked(address_of(home) + name, here)


def test_what_the_system_hides_stays_closed_too(desk, home):
    """On a Mac and on Windows the folders with keys and sign-ins have ordinary names."""
    (home / "Documents/secrets").mkdir()
    (home / "Documents/secrets/x.txt").write_text("x")
    with pytest.raises(BadAddress):
        checked(address_of(home / "Documents/secrets/x.txt"), desk.system)


def test_who_opens_what(desk, home):
    for id_, kind in (("assistant", "Utility"), ("browser", "WebBrowser"), ("other-browser", "WebBrowser"), ("mail", "Email"), ("files", "FileManager")):
        desk.install(id_, id_, categories=kind)
    page, folder, offer = home / "Documents/page.html", home / "Documents", home / "Documents/ใบเสนอราคา 1.pdf"
    desk.chosen |= {"https": "other-browser", str(page): "assistant", str(folder): "files", "mailto": "mail"}
    apps = Apps(desk.system)

    def opener(address):
        p = apps._opener(checked(address, desk.system))
        return p and p.id
    assert [opener(a) for a in ("https://a.b", "http://a.b", "a.co/x", address_of(page), address_of(folder), "mailto:a@b.c")] == ["other-browser"] * 4 + ["files", "mail"]
    desk.chosen["https"] = "assistant"                  # an assistant that has made itself the program for addresses
    assert opener("https://a.b") == opener(address_of(page)) == "browser"
    assert opener(address_of(offer)) is None
    with pytest.raises(NoApp):
        apps.open_url(address_of(offer))
