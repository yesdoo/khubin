"""What a system says about itself and its person: for reports, and for the very first page."""
import re
import subprocess
import sys
from types import SimpleNamespace

import pytest

from khubin import host
from khubin.host import linux, mac, win


def test_this_computer_has_a_name():
    assert re.fullmatch(r".*\w.*, \w+", host.machine()) and host.language() in ("th", "en")


@pytest.mark.parametrize("build, name", [(19045, "Windows 10, build 19045"), (26200, "Windows 11, build 26200")])
def test_windows_is_called_as_people_call_it(monkeypatch, build, name):
    monkeypatch.setattr(sys, "getwindowsversion", lambda: SimpleNamespace(build=build), raising=False)
    assert win.machine().startswith(name + ", ")


@pytest.mark.parametrize("env, language", [({"LANG": "th_TH.UTF-8"}, "th"), ({"LANG": "th_TH.UTF-8", "LC_ALL": "en_US.UTF-8"}, "en"), ({"LANG": "th_TH.UTF-8", "LC_ALL": ""}, "th"), ({}, "en")])
def test_the_language_of_a_linux_desktop(monkeypatch, env, language):
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert linux.language() == language


# What `defaults read -g AppleLanguages` prints: a list in Apple's old way of writing.
@pytest.mark.parametrize("said, language", [('(\n    "th-TH",\n    "en-TH"\n)\n', "th"), ('(\n    "en-GB",\n    "th-TH"\n)\n', "en"), ("(\n    th\n)\n", "th"), ("", "en")])
def test_the_language_of_a_mac(monkeypatch, said, language):
    monkeypatch.setattr(subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=said))
    assert mac.language() == language


@pytest.mark.parametrize("said, version", [("27.3\n", (27, 3)), ("15.8.3\n", (15, 8)), ("28\n", (28, 0)), ("", (0, 0))])
def test_the_version_of_a_mac(monkeypatch, said, version):
    monkeypatch.setattr(subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=said))
    assert mac.version() == version and mac.machine().startswith(f"macOS {version[0]}.{version[1]}, ")


def test_a_mac_that_does_not_answer_speaks_english(monkeypatch):
    def late(*_, **__):
        raise subprocess.TimeoutExpired("defaults", 5)
    monkeypatch.setattr(subprocess, "run", late)
    assert mac.language() == "en"


@pytest.mark.parametrize("number, language", [(0x041E, "th"), (0x0409, "en"), (0x0809, "en"), (0x0411, "en")])
def test_the_language_of_windows(monkeypatch, number, language):
    monkeypatch.setattr(win.ctypes, "windll", SimpleNamespace(kernel32=SimpleNamespace(GetUserDefaultUILanguage=lambda: number)), raising=False)
    assert win.language() == language
