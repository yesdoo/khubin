"""Messages between a page and Python, a page that breaks down, and what a page may load."""
import pytest

from khubin.ui import page as pages
from khubin.ui.page import FORGIVEN, POLICY, TYPES, WEB, Page, address, policy, served

from .pretend import View


@pytest.fixture
def heard() -> list:
    return []


@pytest.fixture
def page(kit, heard) -> Page:
    return Page(kit, View, "bar", lambda name, p: heard.append((name, p)), lambda: heard.append("lost"), exact=True)


def test_what_is_said_while_it_loads_comes_when_it_is_ready_in_the_same_order(page, heard):
    page.send("one", n=1)
    page.send("two", text="ไทย “quoted” </script>")
    assert page.view.loads == 1 and page.view.told == []
    page.view.says("ready")
    page.send("three")
    assert page.view.told == [("one", {"n": 1}), ("two", {"text": "ไทย “quoted” </script>"}), ("three", {})]
    assert heard == [("ready", {})]


def test_what_it_says_arrives(page, heard):
    page.view.says("submit", text="สวัสดี")
    assert heard == [("submit", {"text": "สวัสดี"})]


def test_a_problem_is_for_the_log_and_nonsense_is_no_message(page, heard, capfd):
    page.view.says("problem", text="x is not defined")
    for text in ("", "nonsense", "[1]", '{"p": {}}', "5"):
        page.view._heard(text)
    assert heard == [] and "x is not defined" in (log := capfd.readouterr().err) and log.count("nobody understands") == 5


def test_a_page_that_dies_is_loaded_again_and_told_everything(page, heard, capfd):
    page.view.says("ready")
    heard.clear()
    page.view.dies("crashed")
    assert page.view.loads == 2 and heard == ["lost"] and "ended (crashed), attempt 1" in capfd.readouterr().err
    page.send("state", state="idle")
    assert page.view.told == []                                                         # it waits again
    page.view.says("ready")
    assert page.view.told == [("state", {"state": "idle"})]


def test_a_page_that_does_not_stay_alive_ends_us(page, kit, monkeypatch):
    left = []
    monkeypatch.setattr(pages.os, "_exit", left.append)
    for _ in range(3):
        page.view.dies()
    assert not left
    kit.turn(FORGIVEN)                                                                  # a good minute: all is forgiven
    for _ in range(3):
        page.view.dies()
    assert not left
    page.view.dies()
    assert left == [1]                                                                  # the core starts a fresh ui


def test_only_our_own_files_can_be_had(capfd):
    for f in WEB.rglob("*"):
        name = f.relative_to(WEB).as_posix()
        if f.is_file():
            file = served("/" + name)
            assert (file is None) == (f.suffix not in TYPES), name
            assert file is None or (file.data == f.read_bytes() and file.type == TYPES[f.suffix])
    capfd.readouterr()
    for path in ("/../page.py", "/%2e%2e/page.py", "//etc/passwd", "/", "", "/fonts", "/fonts/../bar.html", "/BAR.HTML", "/bar.html\0"):
        assert served(path) is None, path
    assert "which is not there" in capfd.readouterr().err


def test_a_page_has_one_address_and_one_source():
    assert address("bar") == "khubin://ui/bar.html" and served("/bar.html").data.startswith(b"<!DOCTYPE html>")
    assert POLICY == policy() and POLICY.count("khubin:") == 3
    assert policy("https://ui.example").count("https://ui.example") == 3 and "khubin" not in policy("https://ui.example")
