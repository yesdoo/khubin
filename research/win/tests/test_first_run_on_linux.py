"""first_run.py against the fakes: does every experiment get through to its end? What it finds here means nothing. A slip in it would otherwise
only show on a machine of GitHub, at the price of a whole run."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import types

import pytest

from fake_windows import Automation, Control
import first_run
import programs_win
import terminals_win
import windows_win
from uia import T

PAGE = [Control(T.DOCUMENT, "Page", (0, 0, 1000, 800), [Control(T.LINK, "A link", (10, 60, 90, 20)), Control(T.MENU_ITEM, "Copy", (10, 90, 90, 20))], framework="Chrome")]
WINDOW = Control(T.WINDOW, "", (0, 0, 1000, 800), [Control(T.BUTTON, "OK", (10, 10, 90, 20)), *PAGE])


class Everything:
    """A library whose functions answer 1 and forget what they were asked."""

    def __getattr__(self, name):
        f = types.SimpleNamespace(name=name)
        return type("F", (), {"__call__": lambda s, *a: 0 if name == "FindWindowExW" else 1, "restype": None, "argtypes": None})() if f else None


@pytest.fixture
def fake(monkeypatch, tmp_path):
    open_, count, ids = [0x50, 0x51], iter(range(0x100, 0x900)), {}
    Automation(WINDOW, WINDOW.kids[0])

    def come(before=(), seconds=20):
        open_.insert(0, next(count))
        return open_[0]

    class Process:
        pid = 1

        def __init__(self, argv, env=None, **more):
            if env:
                open(env["PROBE_LOG"], "w").write("begins with false\n")

        poll = kill = lambda self: None

    def window(h):
        return windows_win.Window(h, "Test", "Notepad", "Notepad", ids.get(h, ""), 1, r"C:\Windows\notepad.exe", (0, 0, 1000, 800))

    entries = {p.id: p for p in [programs_win.entry("Microsoft.WindowsNotepad_x!App", "Notepad", "", "", ""), programs_win.entry("Microsoft.WindowsCalculator_x!App", "เครื่องคิดเลข", "", "", "")]}
    answers = {"clients": lambda: list(open_), "stack": lambda: [*open_, 0x10], "class_of": lambda h: "Notepad", "title_of": lambda h: "Test", "visible_rect": lambda h: (0, 0, 1000, 800),
               "is_shown": lambda h: True, "describe": window, "windows": lambda: [window(h) for h in open_], "activate": lambda *a: True, "popups": lambda *a: [], "above": lambda *a: [],
               "owner_of": lambda h: 0, "process_of": lambda h: 1, "active": lambda: open_[0], "hangs": lambda h: False, "cloaked": lambda h: False, "top_at": lambda *a: open_[0],
               "let_next_come_forward": lambda *a: None}
    for name, f in answers.items():
        monkeypatch.setattr(windows_win, name, f)
    for module in ("first_run", "uia_worker", "uia_tree", "windows_win"):
        monkeypatch.setattr(sys.modules[module], "user32", Everything())
    monkeypatch.setattr(first_run, "kernel32", Everything())
    monkeypatch.setattr(first_run.C, "WinDLL", lambda *a, **k: Everything(), raising=False)
    monkeypatch.setattr(sys, "getwindowsversion", lambda: types.SimpleNamespace(major=10, minor=0, build=26200, product_type=1), raising=False)
    monkeypatch.setattr(first_run, "comes", come)
    monkeypatch.setattr(first_run, "time", types.SimpleNamespace(sleep=lambda s: None, monotonic=time.monotonic, perf_counter=time.perf_counter))
    monkeypatch.setattr(first_run, "RESULT", tmp_path / "result.json")
    monkeypatch.setattr(first_run, "out", {})
    monkeypatch.setattr(subprocess, "Popen", Process)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(programs_win, "programs", lambda fresh=False: entries)
    monkeypatch.setattr(programs_win, "_read", lambda: entries)
    monkeypatch.setattr(programs_win, "start", lambda p, new=False: ids.update({come(): p.id}))
    monkeypatch.setattr(programs_win, "default_for", lambda t: "")
    monkeypatch.setattr(programs_win, "path_of", lambda pid: r"C:\Windows\System32\cmd.exe")
    monkeypatch.setattr(terminals_win, "shells_of", lambda h: [1])
    monkeypatch.setattr(terminals_win, "in_front", lambda h, line: "")
    monkeypatch.setattr(first_run.toast_win, "register", lambda name, icon: open(icon, "rb").read()[:4] == b"\x89PNG" or 1 / 0)
    monkeypatch.setattr(first_run.toast_win, "show", lambda title, text: True)
    monkeypatch.setattr(first_run.login_win, "switch", lambda on, program="": None)
    monkeypatch.setattr(first_run.login_win, "is_on", lambda: True)
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    chrome = tmp_path / r"Google\Chrome\Application\chrome.exe"
    chrome.write_text("")                           # one file with backslashes in its name, as Linux sees it


NAMES = ("machine", "windows", "programs", "default_programs", "start_and_keyboard", "asked_by_name", "bring_forward", "which_view", "classic_and_explorer", "menus", "terminals",
         "browsers", "a_program_that_hangs", "store_names_in_other_languages", "notification", "login", "electron")


def test_every_experiment_gets_through(fake, capsys):
    for name in NAMES:
        first_run.experiment(getattr(first_run, name))
        assert "failed" not in first_run.out[name], (name, first_run.out[name])
    written = json.loads(first_run.RESULT.read_text("utf-8"))
    assert list(written) == list(NAMES) and "FAILED" not in capsys.readouterr().out
    assert {e["role"] for e in written["classic_and_explorer"]["Notepad"]["list"]} == {"button", "link", "menu item"}
    assert "small" in "".join(written["browsers"]) or os.sep != "\\"
